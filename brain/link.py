"""The connection to the dog, plus a stand-in dog for testing on this computer.

Both classes offer the same things to the rest of the brain:
  jpeg()            newest camera picture as JPEG bytes (or None)
  audio             queue of microphone chunks from the dog (None = use this computer's mic)
  status            newest sensor readings (dict)
  send(command)     send one command (dict)
  play_wav(bytes)   play speech and wait until it has finished
"""
import os
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import wave
import io

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dog"))
import wire  # noqa: E402

DEFAULT_TRICKS = ["bark", "bark harder", "doze off", "feet shake", "fluster", "handshake", "high five",
                  "howling", "lick hand", "lie", "nod", "pant", "push up", "recall", "relax neck",
                  "scratch", "shake head", "sit", "stand", "stretch", "surprise", "think", "twist body",
                  "wag tail", "waiting"]


def wav_seconds(wav):
    try:
        with wave.open(io.BytesIO(wav)) as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return 3.0


def play_on_computer(wav):
    """Play a WAV through this computer's speakers and wait for it to finish."""
    player = next((p for p in ("afplay", "pw-play", "paplay", "aplay") if shutil.which(p)), None)
    if not player:
        time.sleep(min(2.0, wav_seconds(wav)))
        return
    fd, path = tempfile.mkstemp(suffix=".wav")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(wav)
        subprocess.run([player, path], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        os.remove(path)


class DogLink:
    """Talks to dog_body.py on the Pi over Wi-Fi. Reconnects by itself."""

    simulated = False

    def __init__(self, host, token, port=wire.PORT):
        self.host, self.port, self.token = host, port, token
        self.sock = None
        self.lock = threading.Lock()
        self.connected = threading.Event()
        self.refused = False
        self.frame = None
        self.frame_time = 0.0
        self.audio = queue.Queue(maxsize=300)
        self.status = {}
        self.tricks = list(DEFAULT_TRICKS)
        self.hello = {}
        self.said = {}
        self.next_id = 1
        self.running = True
        self.on_connect = None
        threading.Thread(target=self._run, daemon=True).start()
        threading.Thread(target=self._ping, daemon=True).start()

    # ---- what the brain uses
    @property
    def has_mic(self):
        return bool(self.hello.get("mic") or self.status.get("mic"))

    def jpeg(self, max_age=1.5):
        if self.frame is not None and time.monotonic() - self.frame_time <= max_age:
            return self.frame
        return None

    def send(self, msg):
        self._send("J", msg)

    def play_wav(self, wav):
        if not self.connected.is_set():
            return False
        ident, self.next_id = self.next_id, self.next_id + 1
        done = self.said[ident] = threading.Event()
        self._send("W", ident.to_bytes(4, "big") + wav)
        ok = done.wait(wav_seconds(wav) + 6)
        self.said.pop(ident, None)
        return ok

    def wait_connected(self, timeout):
        return self.connected.wait(timeout)

    def close(self):
        self.running = False
        self._close()

    # ---- plumbing
    def _send(self, kind, payload):
        sock = self.sock
        if sock is None or not self.connected.is_set():
            return
        try:
            with self.lock:
                sock.sendall(wire.pack(kind, payload))
        except OSError:
            self._close()

    def _close(self):
        self.connected.clear()
        sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _ping(self):
        while self.running:
            time.sleep(1.0)
            self._send("J", {"cmd": "ping"})

    def _run(self):
        told = False
        while self.running:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=5)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.settimeout(6)
                sock.sendall(wire.pack("J", {"cmd": "hello", "token": self.token}))
                kind, msg = wire.read_message(sock)
                if kind != "J" or msg.get("evt") != "hello":
                    self.refused = True
                    print("[link] the dog refused the connection: its token.txt does not match this computer's. "
                          "Run ./send_to_dog.sh again, then restart dog_body.py on the dog.")
                    sock.close()
                    time.sleep(10)
                    continue
                self.refused = False
                self.hello = msg
                self.tricks = msg.get("tricks") or self.tricks
                self.sock = sock
                self.connected.set()
                told = False
                print(f"[link] connected to the dog at {self.host}"
                      f" (camera: {'yes' if msg.get('camera') else 'NO'}, microphone: {'yes' if msg.get('mic') else 'NO'})")
                if self.on_connect:
                    self.on_connect()
                while self.running:
                    kind, payload = wire.read_message(sock)
                    if kind == "V":
                        self.frame, self.frame_time = payload, time.monotonic()
                    elif kind == "A":
                        try:
                            self.audio.put_nowait(payload)
                        except queue.Full:
                            pass
                    elif kind == "J":
                        if payload.get("evt") == "status":
                            self.status = payload
                        elif payload.get("evt") == "said":
                            for event in ([self.said.get(payload.get("id"))] if payload.get("id") else
                                          list(self.said.values())):
                                if event:
                                    event.set()
            except (OSError, ConnectionError, ValueError) as e:
                if self.running and not told:
                    print(f"[link] not connected to the dog at {self.host} ({e}). Retrying every few seconds...")
                    told = True
            self._close()
            for event in list(self.said.values()):
                event.set()
            if self.running:
                time.sleep(3)


class SimDog:
    """A stand-in dog: this computer's camera and speakers, and moves are printed instead of made."""

    simulated = True
    refused = False
    audio = None                       # None tells the ears to use this computer's microphone
    has_mic = False

    def __init__(self, camera=True):
        self.status = {"posture": "lie", "busy": False, "blocked": False, "distance": -1,
                       "battery": None, "touch": "N", "mic": False, "camera": False}
        self.tricks = list(DEFAULT_TRICKS)
        self.connected = threading.Event()
        self.connected.set()
        self.frame = None
        self.frame_time = 0.0
        self.log = []                  # every command, for tests
        self._last_gait = ("", 0.0)
        self.running = True
        self.cap = None
        if camera:
            self._open_camera()

    def _open_camera(self):
        # Opened here, on the main thread: macOS only shows its camera permission prompt from there.
        try:
            import cv2
            self.cap = cv2.VideoCapture(0)
            if not self.cap.isOpened():
                raise RuntimeError("could not open it")
        except Exception as e:
            self.cap = None
            print(f"[sim] this computer's camera is not available ({e}). On a Mac, allow Terminal under "
                  "System Settings > Privacy & Security > Camera, then start again.")
            return
        print("[sim] using this computer's camera as the dog's eyes")
        self.status["camera"] = True
        threading.Thread(target=self._camera, daemon=True).start()

    def _camera(self):
        import cv2
        while self.running:
            ok, bgr = self.cap.read()
            if not ok:
                time.sleep(0.2)
                continue
            h, w = bgr.shape[:2]
            if w > 800:
                bgr = cv2.resize(bgr, (640, int(h * 640 / w)))
            ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if ok:
                self.frame, self.frame_time = buf.tobytes(), time.monotonic()
            time.sleep(0.08)

    def jpeg(self, max_age=1.5):
        if self.frame is not None and time.monotonic() - self.frame_time <= max_age:
            return self.frame
        return None

    def send(self, msg):
        self.log.append(dict(msg))
        cmd = msg.get("cmd")
        if cmd == "gait":
            d = msg.get("dir") or "stand still"
            last, when = self._last_gait
            if d != last or time.monotonic() - when > 3:
                self._last_gait = (d, time.monotonic())
                print(f"[sim dog] following: {d.replace('_', ' ')}")
            if msg.get("dir"):
                self.status["posture"] = "stand"
        elif cmd == "walk":
            self.status["posture"] = "stand"
            print(f"[sim dog] walks {msg.get('dir', '').replace('_', ' ')}, {msg.get('steps', 1)} step(s)")
        elif cmd == "trick":
            name = msg.get("name")
            if name in ("sit", "stand", "lie"):
                self.status["posture"] = name
            print(f"[sim dog] does: {name}")
        elif cmd == "stop":
            print("[sim dog] STOPS")
        elif cmd == "head":
            print(f"[sim dog] head to yaw {msg.get('yaw', 0)}, pitch {msg.get('pitch', 0)}")

    def play_wav(self, wav):
        play_on_computer(wav)
        return True

    def wait_connected(self, timeout):
        return True

    def close(self):
        self.running = False
        time.sleep(0.15)
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
