"""Check one part at a time:  ./check.sh <part>

  claude   your API key works and Claude answers
  speak    text-to-speech through this computer's speakers
  mic      this computer's microphone + speech-to-text (talk for 4 seconds)
  camera   this computer's camera + person detection
  dog      the link to the real dog: sensors, a photo, a tail wag and a spoken hello
"""
import os
import sys
import time

import config
from main import load_env, api_key_problem, read_token


def check_claude():
    load_env()
    problem = api_key_problem()
    if problem:
        return print("FAIL:", problem)
    import anthropic
    try:
        r = anthropic.Anthropic().messages.create(model=config.MODEL, max_tokens=20,
                                                  messages=[{"role": "user", "content": "Reply with the single word: ready"}])
        print(f"OK: {config.MODEL} answered: {r.content[0].text.strip()}")
    except Exception as e:
        print(f"FAIL: {type(e).__name__}: {e}")
        if "Authentication" in type(e).__name__:
            print("The key in .env is wrong or was deleted. Make a new one at platform.claude.com.")
        elif "NotFound" in type(e).__name__:
            print(f'The model name "{config.MODEL}" was not accepted; change MODEL in brain/config.py.')


def check_speak():
    from link import SimDog
    from voice import Mouth
    Mouth(SimDog(camera=False)).say(f"Hello, I am {config.DOG_NAME}. If you can hear this, my voice works.")
    print("OK if you heard it. No sound: check the Mac's volume and output device.")


def check_mic():
    import numpy as np
    from voice import computer_blocks, Ears
    print("Say something for 4 seconds...")
    blocks, src = [], computer_blocks()
    for _ in range(40):
        blocks.append(next(src))
    audio = np.concatenate(blocks)
    level = float(np.sqrt(np.mean(audio * audio)))
    print(f"loudness {level:.4f}" + ("  <- nearly silent: allow Terminal under System Settings > Privacy & Security > Microphone"
                                    if level < 0.002 else ""))
    ears = Ears.__new__(Ears)
    from faster_whisper import WhisperModel
    ears.model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
    print("heard:", repr(ears.transcribe(audio)))


def check_camera():
    from link import SimDog
    from vision import PersonDetector
    dog = SimDog()
    end = time.monotonic() + 8
    while dog.jpeg() is None and time.monotonic() < end:
        time.sleep(0.2)
    jpeg = dog.jpeg()
    if jpeg is None:
        return print("FAIL: no picture from the camera.")
    open("camera_test.jpg", "wb").write(jpeg)
    person = PersonDetector().find_jpeg(jpeg)
    print("OK: picture saved as camera_test.jpg;", f"person found: {person}" if person else
          "no person found (sit so your head and shoulders are in view and try again)")
    dog.close()


def check_dog():
    from link import DogLink
    from voice import Mouth
    dog = DogLink(config.DOG_HOST, read_token())
    if not dog.wait_connected(10):
        print(f"FAIL: no answer from {config.DOG_HOST}. Is the dog on, on the same Wi-Fi, and running dog_body.py?")
        return dog.close()
    time.sleep(1.5)
    print("sensors:", {k: v for k, v in dog.status.items() if k != "evt"})
    jpeg = dog.jpeg(max_age=5)
    if jpeg:
        open("dog_view.jpg", "wb").write(jpeg)
        print("camera OK: saved what the dog sees as dog_view.jpg")
    else:
        print("camera: no pictures arriving")
    dog.send({"cmd": "trick", "name": "wag tail"})
    print("tail: it should be wagging now")
    Mouth(dog).say("Hello. My link to the computer works.")
    print("speaker: you should have heard the dog speak")
    dog.close()


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    checks = {"claude": check_claude, "speak": check_speak, "mic": check_mic, "camera": check_camera, "dog": check_dog}
    if part not in checks:
        sys.exit(__doc__)
    checks[part]()
    os._exit(0)
