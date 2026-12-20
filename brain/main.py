"""Claude robot dog - the brain. Runs on your computer.

  ./run.sh            talk to the real dog over Wi-Fi
  ./test_on_mac.sh    no dog needed: this computer's camera, mic and speakers stand in

Options:
  --sim         no dog: moves are printed instead of made
  --text        keyboard only (no microphone)
  --mute        print replies instead of speaking them
  --host NAME   the dog's address (default: DOG_HOST in config.py)
"""
import argparse
import os
import queue
import re
import sys
import threading
import time

import config
from brain import Brain, image_block
from link import DogLink, SimDog

HERE = os.path.dirname(os.path.abspath(__file__))
STOP_WORDS = ("stop", "halt", "freeze", "stop it", "stop moving", "stop now", "stop stop", "stay")
MOVES = ("follow_me", "walk", "turn", "trick")
HEAD = {"ahead": (0, 0), "left": (45, 0), "right": (-45, 0), "up": (0, 25), "down": (0, -25)}


def load_env():
    path = os.path.join(HERE, "..", ".env")
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def api_key_problem():
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key or "paste" in key.lower() or key.endswith("..."):
        return ("No Claude API key yet. Open the file named .env in the claude-dog folder "
                "(run: open -e .env) and paste your key from platform.claude.com after ANTHROPIC_API_KEY=")
    return None


class Pup:
    """Everything Claude is allowed to do with the dog, as one object."""

    def __init__(self, dog, follower=None):
        self.dog = dog
        self.follower = follower
        self.halted = False            # set when the owner says stop; blocks movement until the next request

    def status_line(self):
        if not self.dog.connected.is_set():
            return "the dog is NOT connected right now, so nothing you ask it to do will happen"
        s = self.dog.status
        parts = [f"posture={s.get('posture', '?')}"]
        d = s.get("distance")
        if d and d > 0:
            parts.append(f"distance straight ahead={d:.0f} cm")
        if s.get("blocked"):
            parts.append("blocked: something is too close ahead to walk forward")
        b = s.get("battery")
        if b:
            parts.append(f"battery={b:.1f} V (full is about 8.4, low is under about 7)")
        if self.follower:
            f = self.follower.status()
            seen = f"yes, {f['person_position']}" if f["person_visible"] else "no"
            parts.append(f"mode={f['mode']}; person in view: {seen}")
        else:
            parts.append("person detection is off")
        if self.dog.simulated:
            parts.append("TEST MODE: no real dog is connected; you see through the computer's camera "
                         "and your moves are only printed")
        return "; ".join(parts)

    def lights(self, state):
        look = {"idle": ("breath", "cyan", 0.5), "think": ("listen", "yellow", 1),
                "speak": ("speak", "pink", 1), "follow": ("breath", "green", 1)}[state]
        self.dog.send({"cmd": "lights", "style": look[0], "color": look[1], "bps": look[2]})

    def rest_lights(self):
        following = self.follower and self.follower.mode == "follow"
        self.lights("follow" if following else "idle")

    def stop_all(self):
        if self.follower:
            self.follower.set_mode("idle")
        self.dog.send({"cmd": "stop"})

    def _stop_following(self):
        if self.follower and self.follower.mode == "follow":
            self.follower.set_mode("idle")
            return " (Follow mode was switched off for this.)"
        return ""

    def _wait_idle(self, timeout):
        if self.dog.simulated:
            return
        time.sleep(0.7)                                  # status arrives four times a second
        end = time.monotonic() + timeout
        while time.monotonic() < end and self.dog.status.get("busy"):
            time.sleep(0.1)

    def _walk(self, gait, steps, most):
        steps = max(1, min(most, int(steps or 1)))
        note = self._stop_following()
        self.dog.send({"cmd": "walk", "dir": gait, "steps": steps})
        self._wait_idle(steps * 3 + 4)
        if self.dog.status.get("blocked"):
            d = self.dog.status.get("distance") or 0
            return f"Stopped early: something is {d:.0f} cm ahead.{note}"
        return f"Done: {gait.replace('_', ' ')}, {steps} step(s).{note}"

    def run_tool(self, name, args):
        if self.halted and name in MOVES:
            return "Cancelled: the owner said stop."
        if not self.dog.connected.is_set():
            return "The dog is not connected, so that did not happen."
        try:
            if name == "follow_me":
                if not self.follower:
                    return "Person detection is not working, so following is not possible."
                if self.dog.jpeg(max_age=3) is None:
                    return "The camera is not sending pictures, so following is not possible."
                self.follower.set_mode("follow")
                seen = self.follower.status()["person_visible"]
                return "Follow mode is on." + ("" if seen else " No person in view yet; turning to look.")
            if name == "stop":
                self.stop_all()
                return "Stopped."
            if name == "walk":
                gait = "backward" if args.get("direction") == "backward" else "forward"
                return self._walk(gait, args.get("steps"), 10)
            if name == "turn":
                gait = "turn_left" if args.get("direction") == "left" else "turn_right"
                return self._walk(gait, args.get("steps"), 8)
            if name == "trick":
                trick = str(args.get("name", "")).lower().replace("_", " ")
                if trick not in self.dog.tricks:
                    return f"Unknown trick. Choose one of: {', '.join(self.dog.tricks)}"
                note = self._stop_following()
                self.dog.send({"cmd": "trick", "name": trick})
                return f"Doing: {trick}.{note}"
            if name == "look":
                yaw, pitch = HEAD.get(args.get("direction", "ahead"), (0, 0))
                self.dog.send({"cmd": "head", "yaw": yaw, "pitch": pitch})
                time.sleep(0.2 if self.dog.simulated else 1.0)
                photo = self.dog.jpeg()
                following = self.follower and self.follower.mode == "follow"
                self.dog.send({"cmd": "head", "yaw": 0,
                               "pitch": config.FOLLOW_HEAD_PITCH if following else 0})
                return [image_block(photo)] if photo else "The camera is not sending pictures."
            return f"Unknown tool: {name}"
        except Exception as e:
            return f"That action failed: {e}"


def read_token():
    path = os.path.join(HERE, "..", "dog", "token.txt")
    if not os.path.exists(path):
        sys.exit("dog/token.txt is missing. Run ./setup_mac.sh first.")
    return open(path).read().strip()


def main():
    ap = argparse.ArgumentParser(description="Claude robot dog brain")
    ap.add_argument("--sim", action="store_true")
    ap.add_argument("--text", action="store_true")
    ap.add_argument("--mute", action="store_true")
    ap.add_argument("--host", default=None)
    args = ap.parse_args()

    load_env()
    problem = api_key_problem()
    if problem:
        sys.exit(problem)

    if args.sim:
        print("TEST MODE: no dog needed. This computer's camera, microphone and speakers stand in.\n")
        dog = SimDog()
    else:
        host = args.host or config.DOG_HOST
        dog = DogLink(host, read_token())
        print(f"Looking for the dog at {host} ...")
        if not dog.wait_connected(8):
            print("The dog is not answering yet. Is it switched on, on the same Wi-Fi, and running "
                  "dog_body.py? I'll keep trying; you can already type requests.")

    follower = None
    say = lambda text: print(f"[{config.DOG_NAME}] {text.strip()}")     # noqa: E731
    try:
        from vision import Follower
        follower = Follower(dog, on_lost=lambda: threading.Thread(
            target=lambda: say("I can't see you any more. Step in front of me."), daemon=True).start())
    except Exception as e:
        print(f"[main] person detection is off, so no following: {e}")
    pup = Pup(dog, follower)
    brain = Brain(pup)

    def greet_dog():
        dog.send({"cmd": "volume", "value": config.VOLUME})
        pup.rest_lights()
    if not dog.simulated:
        dog.on_connect = greet_dog
        if dog.connected.is_set():
            greet_dog()

    mouth = None
    if not args.mute:
        from voice import Mouth
        mouth = Mouth(dog)
        speak = mouth.say

        def say(text):                                   # noqa: F811
            pup.lights("speak")
            speak(text)
            pup.rest_lights()

    requests = queue.Queue()

    def stop_now():
        pup.halted = True                                # also cancels the rest of a request in progress
        pup.stop_all()                                   # no trip to the cloud
        pup.rest_lights()
        print("[main] stopped")

    def on_typed(text):
        if text.lower().strip(" .!") in STOP_WORDS:
            stop_now()
        else:
            requests.put(text)

    def on_heard(text):
        from voice import extract_command
        bare = re.sub(r"[^a-z ]+", "", text.lower()).strip()
        command = extract_command(text)
        if bare in STOP_WORDS or (command and command in STOP_WORDS):
            print(f'[ears] heard: "{text}"')
            stop_now()
        elif command:
            print(f'[ears] heard: "{text}"')
            requests.put(command)
        elif config.VERBOSE:
            print(f'[ears] ignored (no wake word): "{text}"')

    if not args.text:
        try:
            from voice import Ears, dog_blocks, computer_blocks
            use_dog = (not dog.simulated) and (config.MIC == "dog" or (config.MIC == "auto" and dog.has_mic))
            if use_dog:
                ears = Ears(on_heard, dog_blocks(dog), "the dog's microphone")
            else:
                if not dog.simulated and config.MIC == "auto":
                    print("[main] the dog has no working microphone (or is not connected yet), "
                          "so I'm listening on this computer's microphone instead.")
                ears = Ears(on_heard, computer_blocks(), "this computer's microphone")
            if mouth:
                mouth.ears = ears
        except Exception as e:
            print(f"[main] voice input is off: {e}")

    def keyboard():
        for line in sys.stdin:
            line = line.strip()
            if line:
                requests.put(None) if line in ("quit", "exit") else on_typed(line)
    threading.Thread(target=keyboard, daemon=True).start()

    def touch_watch():
        last, when = "N", 0.0
        while True:
            time.sleep(0.2)
            touch = dog.status.get("touch") or "N"
            idle = not dog.status.get("busy") and not (follower and follower.mode == "follow")
            if touch != "N" and last == "N" and idle and time.monotonic() - when > 5:
                when = time.monotonic()
                dog.send({"cmd": "trick", "name": "wag tail"})
            last = touch
    if config.TOUCH_REACTS and not dog.simulated:
        threading.Thread(target=touch_watch, daemon=True).start()

    wake = f'say "{config.WAKE_WORDS[0].capitalize()}, ..." out loud' if config.WAKE_WORDS else "just speak"
    print(f"\nReady. Type a request and press Enter, or {wake}.")
    print('Try: "follow me", "sit", "shake hands", "what can you see?". Say or type "stop" any time. '
          "Type quit to exit.\n")
    try:
        while True:
            text = requests.get()
            if text is None:
                break
            print(f"[you] {text}")
            pup.halted = False
            pup.lights("think")
            photo = dog.jpeg(max_age=3) if config.SEND_PHOTO else None
            brain.handle(text, photo, say=say)
            pup.rest_lights()
    except KeyboardInterrupt:
        pass
    finally:
        print("\nShutting down.")
        pup.stop_all()
        time.sleep(0.2)
        if follower:
            follower.close()
        dog.close()
        sys.stdout.flush()
        os._exit(0)                                      # skip library shutdown noise


if __name__ == "__main__":
    main()
