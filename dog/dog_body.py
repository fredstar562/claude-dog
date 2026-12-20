#!/usr/bin/env python3
"""The dog's body. Runs on the Raspberry Pi inside the PiDog:

    sudo python3 dog_body.py

It does no thinking. It sends the camera picture, the microphone sound and the
sensor readings to the brain on your computer, and carries out what comes back:
walk, turn, tricks, head moves, lights, and speech through the dog's speaker.

Three safety reflexes stay on the dog and never wait for the brain:
  - walking stops after the step it is on (under two seconds) if the brain goes quiet or the Wi-Fi drops
  - it will not walk forward into something the ultrasonic sensor sees close ahead
  - if the brain disconnects, it stops and sits

It needs only what SunFounder's own install puts on the Pi (pidog, robot-hat,
picamera2). Nothing else is installed.
"""
import argparse
import hmac
import io
import os
import queue
import re
import socket
import subprocess
import tempfile
import threading
import time

import wire

HERE = os.path.dirname(os.path.abspath(__file__))

GAITS = ("forward", "backward", "turn_left", "turn_right")
WALK_SPEED = 98          # the speed SunFounder's own code uses for walking
GAIT_HOLD = 1.2          # seconds a "keep walking" order stays valid without a new one
STOP_CM = 15             # never walk forward when something is closer than this
LINK_TIMEOUT = 6         # seconds of silence before the link counts as lost
VIDEO_FPS = 10


def log(*parts):
    print("[dog]", *parts, flush=True)


# --------------------------------------------------------------------------- legs
class Motion:
    """Owns the legs. One worker runs tricks and walking so they never overlap."""

    def __init__(self, dog):
        from pidog.action_flow import ActionFlow, Posetures
        self.dog = dog
        self.flow = ActionFlow(dog)
        self.P = Posetures
        self.tricks = sorted(k for k in self.flow.OPERATIONS if k not in
                             ("forward", "backward", "turn left", "turn right", "stop"))
        self.jobs = queue.Queue()
        self.gait = None
        self.gait_until = 0.0
        self.halt = threading.Event()
        self.busy = False
        self.blocked = False
        self.walking = False
        self.head = [0, 0]                       # yaw, pitch the brain last asked for
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    # ---- called from the network thread
    def set_gait(self, direction):
        self.gait = direction if direction in GAITS else None
        self.gait_until = time.monotonic() + GAIT_HOLD

    def add(self, *job):
        if self.jobs.qsize() < 20:
            self.jobs.put(job)

    def set_head(self, yaw, pitch):
        self.head = [max(-80, min(80, float(yaw))), max(-30, min(30, float(pitch)))]
        self._apply_head()

    def stop(self):
        """Drop everything queued and stop the servos where they are."""
        self.halt.set()
        self.gait = None
        self._drain()
        end = time.monotonic() + 3
        self.dog.body_stop()
        while self.busy and time.monotonic() < end:
            self.dog.body_stop()                 # a trick in several parts keeps adding moves; keep clearing
            time.sleep(0.05)
        self._drain()
        self.halt.clear()

    def posture(self):
        return {self.P.STAND: "stand", self.P.SIT: "sit", self.P.LIE: "lie"}.get(self.flow.posture, "?")

    # ---- worker
    def _drain(self):
        try:
            while True:
                self.jobs.get_nowait()
        except queue.Empty:
            pass

    def _apply_head(self):
        try:
            self.dog.head_move([[self.head[0], 0, self.head[1]]], pitch_comp=self.flow.head_pitch_init,
                               immediately=True, speed=80)
        except Exception as e:
            log("head:", e)

    def _stand(self):
        if self.flow.posture != self.P.STAND:
            self.flow.change_poseture(self.P.STAND)
            self._apply_head()

    def _too_close(self):
        d = self.dog.read_distance()
        return 0 < d < STOP_CM

    def _step(self, gait, steps):
        self._stand()
        for _ in range(steps):
            if self.halt.is_set():
                return
            if gait == "forward" and self._too_close():
                self.blocked = True
                return
            self.blocked = False
            self.walking = True
            self.dog.do_action(gait, step_count=1, speed=WALK_SPEED)
            self.dog.wait_legs_done()

    def _settle(self):
        """After walking, put the feet back into a square stand."""
        if self.walking and not self.halt.is_set():
            self.dog.do_action("stand", speed=65)
            self.dog.wait_legs_done()
        self.walking = False

    def _do(self, job):
        kind = job[0]
        if kind == "trick" and job[1] in self.flow.OPERATIONS:
            self._settle()
            self.flow.last_actions = None        # always let the library set the right posture first
            self.flow.run(job[1])
            if not self.halt.is_set():
                self._apply_head()
        elif kind == "walk" and job[1] in GAITS:
            self._step(job[1], max(1, min(12, int(job[2]))))
            self._settle()

    def _loop(self):
        while self.running:
            try:
                job = self.jobs.get(timeout=0.05)
            except queue.Empty:
                job = None
            try:
                if job is not None:
                    self.busy = True
                    self._do(job)
                    continue
                gait = self.gait if time.monotonic() < self.gait_until else None
                if gait and not self.halt.is_set():
                    self.busy = True
                    self._step(gait, 1)
                elif self.walking:
                    self.busy = True
                    self._settle()
                elif self.blocked and not self._too_close():
                    self.blocked = False         # the obstacle has gone
            except Exception as e:
                log("motion error:", e)
                time.sleep(0.2)
            finally:
                self.busy = False


# --------------------------------------------------------------------------- camera
class Camera:
    """Keeps the newest camera frame ready as JPEG bytes."""

    def __init__(self, flip=False):
        self.frame = None
        self.stamp = 0.0
        self.ok = False
        self.picam = None
        try:
            from picamera2 import Picamera2
            from picamera2.encoders import JpegEncoder
            from picamera2.outputs import FileOutput
            outer = self

            class Sink(io.BufferedIOBase):
                def write(self, buf):
                    outer.frame = bytes(buf)
                    outer.stamp = time.monotonic()
                    return len(buf)

            self.picam = Picamera2()
            kwargs = {"main": {"size": (640, 480)}}
            if flip:
                from libcamera import Transform
                kwargs["transform"] = Transform(hflip=1, vflip=1)
            try:
                cfg = self.picam.create_video_configuration(controls={"FrameRate": 15}, **kwargs)
            except Exception:
                cfg = self.picam.create_video_configuration(**kwargs)
            self.picam.configure(cfg)
            self.picam.start_recording(JpegEncoder(), FileOutput(Sink()))
            self.ok = True
            log("camera started")
        except Exception as e:
            log(f"camera not available ({e}). Check the ribbon cable; the dog still works without sight.")

    def close(self):
        try:
            if self.picam is not None:
                self.picam.stop_recording()
        except Exception:
            pass


# --------------------------------------------------------------------------- microphone
def find_usb_mic():
    """Returns an ALSA device name for the first USB microphone, or None."""
    try:
        out = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return None
    cards = re.findall(r"^card (\d+): (.*?), device (\d+): (.*)$", out, flags=re.M)
    for card, name, dev, rest in cards:
        if "usb" in (name + rest).lower():
            return f"plughw:{card},{dev}"
    return f"plughw:{cards[0][0]},{cards[0][2]}" if cards else None


class Microphone:
    """Reads the USB microphone with arecord and hands 0.1 s chunks to on_audio."""

    def __init__(self, on_audio, device=None):
        self.on_audio = on_audio
        self.device = device or find_usb_mic()
        self.ok = False
        self.proc = None
        if not self.device:
            log("no microphone found. Plug the USB microphone into the Pi; until then talk to your computer's mic.")
            return
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        cmd = ["arecord", "-q", "-D", self.device, "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "raw"]
        while True:
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                first = True
                while True:
                    chunk = self.proc.stdout.read(3200)
                    if len(chunk) < 3200:
                        break
                    if first:
                        log(f"microphone started ({self.device})")
                        first, self.ok = False, True
                    self.on_audio(chunk)
            except Exception as e:
                log("microphone:", e)
            self.ok = False
            time.sleep(3)


# --------------------------------------------------------------------------- the server
class Server:
    def __init__(self, dog, token, flip=False, mic_device=None, port=wire.PORT):
        self.dog = dog
        self.token = token
        self.port = port
        self.motion = Motion(dog)
        self.camera = Camera(flip)
        self.conn = None
        self.send_lock = threading.Lock()
        self.volume = 100
        self.speech = queue.Queue()
        self.mic = Microphone(self._on_audio, mic_device)
        threading.Thread(target=self._speech_loop, daemon=True).start()
        threading.Thread(target=self._video_loop, daemon=True).start()
        threading.Thread(target=self._status_loop, daemon=True).start()

    # ---- sending
    def send(self, kind, payload):
        conn = self.conn
        if conn is None:
            return
        try:
            with self.send_lock:
                conn.sendall(wire.pack(kind, payload))
        except OSError:
            self._drop(conn)

    def _drop(self, conn):
        if self.conn is conn:
            self.conn = None
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            conn.close()
        except OSError:
            pass

    def _on_audio(self, chunk):
        self.send("A", chunk)

    def _video_loop(self):
        sent = 0.0
        while True:
            time.sleep(1.0 / VIDEO_FPS)
            if self.conn is not None and self.camera.frame is not None and self.camera.stamp != sent:
                sent = self.camera.stamp
                self.send("V", self.camera.frame)

    def status(self):
        dog, m = self.dog, self.motion
        out = {"evt": "status", "posture": m.posture(), "busy": m.busy or not m.jobs.empty(),
               "blocked": m.blocked, "mic": self.mic.ok, "camera": self.camera.ok}
        for key, read in (("distance", dog.read_distance), ("battery", dog.get_battery_voltage),
                          ("touch", dog.dual_touch.read)):
            try:
                out[key] = read()
            except Exception:
                out[key] = None
        return out

    def _status_loop(self):
        while True:
            time.sleep(0.25)
            if self.conn is not None:
                try:
                    self.send("J", self.status())
                except Exception as e:
                    log("status:", e)

    # ---- speech
    def _speech_loop(self):
        while True:
            ident, wav = self.speech.get()
            path = None
            try:
                fd, path = tempfile.mkstemp(suffix=".wav")
                with os.fdopen(fd, "wb") as f:
                    f.write(wav)
                self.dog.speak_block(path, self.volume)
            except Exception as e:
                log("speaker:", e)
            finally:
                if path and os.path.exists(path):
                    os.remove(path)
                self.send("J", {"evt": "said", "id": ident})

    # ---- commands from the brain
    def handle(self, msg):
        cmd = msg.get("cmd")
        m = self.motion
        if cmd == "ping":
            return
        if cmd == "gait":
            m.set_gait(msg.get("dir"))
        elif cmd == "walk":
            m.add("walk", msg.get("dir"), msg.get("steps", 1))
        elif cmd == "trick":
            m.add("trick", msg.get("name"))
        elif cmd == "stop":
            m.stop()
        elif cmd == "head":
            m.set_head(msg.get("yaw", 0), msg.get("pitch", 0))
        elif cmd == "lights":
            try:
                if msg.get("off"):
                    self.dog.rgb_strip.close()
                else:
                    self.dog.rgb_strip.set_mode(msg.get("style", "breath"), msg.get("color", "cyan"),
                                                float(msg.get("bps", 1)))
            except Exception as e:
                log("lights:", e)
        elif cmd == "volume":
            self.volume = max(0, min(100, int(msg.get("value", 100))))

    def serve_one(self, conn, addr):
        conn.settimeout(LINK_TIMEOUT)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        accepted = False
        try:
            kind, msg = wire.read_message(conn)
            good = (kind == "J" and msg.get("cmd") == "hello" and
                    hmac.compare_digest(str(msg.get("token", "")), self.token))
            if not good:
                log(f"refused a connection from {addr[0]} (wrong token)")
                conn.sendall(wire.pack("J", {"evt": "refused"}))
                return
            log(f"brain connected from {addr[0]}")
            accepted = True
            self.conn = conn
            self.send("J", {"evt": "hello", "tricks": self.motion.tricks, "mic": self.mic.ok,
                            "camera": self.camera.ok, "mic_device": self.mic.device})
            while self.conn is conn:
                kind, msg = wire.read_message(conn)
                if kind == "J":
                    self.handle(msg)
                elif kind == "W":
                    self.speech.put((int.from_bytes(msg[:4], "big"), msg[4:]))   # 4-byte id, then the WAV
        except (OSError, ConnectionError, ValueError) as e:
            log(f"link lost ({e})")
        finally:
            self._drop(conn)
            if accepted:                         # the brain is gone: stop where we are and sit down
                self.motion.stop()
                self.motion.add("trick", "sit")
                try:
                    self.dog.rgb_strip.set_mode("breath", "white", 0.5)
                except Exception:
                    pass

    def run(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", self.port))
        srv.listen(1)
        log(f"ready. Waiting for the brain on port {self.port}. Press Ctrl+C to quit.")
        try:
            self.dog.rgb_strip.set_mode("breath", "white", 0.5)
        except Exception:
            pass
        while True:
            conn, addr = srv.accept()
            self.serve_one(conn, addr)


def read_token():
    path = os.path.join(HERE, "token.txt")
    if not os.path.exists(path):
        raise SystemExit("token.txt is missing next to dog_body.py. Run send_to_dog.sh on your computer again.")
    token = open(path).read().strip()
    if len(token) < 16:
        raise SystemExit("token.txt looks wrong. Run setup_mac.sh and send_to_dog.sh on your computer again.")
    return token


def main():
    ap = argparse.ArgumentParser(description="PiDog body server")
    ap.add_argument("--flip", action="store_true", help="turn the camera picture upside down")
    ap.add_argument("--mic", default=None, help="ALSA microphone device, for example plughw:2,0")
    args = ap.parse_args()
    token = read_token()
    if os.geteuid() != 0:
        log("not running with sudo: the speaker will probably stay silent. Use: sudo python3 dog_body.py")

    from pidog import Pidog
    dog = Pidog()
    server = Server(dog, token, flip=args.flip, mic_device=args.mic)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        log("shutting down")
        server.motion.running = False
        server.motion.stop()
        server.camera.close()
        dog.close()


if __name__ == "__main__":
    main()
