"""The dog's sight: person detection and the follow reflex.

This is the fast loop. It runs on this computer several times a second, on the
pictures the dog sends, and never waits for Claude.
"""
import os
import threading
import time

import numpy as np

import config

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "efficientdet_lite0.tflite")


class PersonDetector:
    """Finds the biggest person in a picture with EfficientDet-Lite0 (MediaPipe)."""

    def __init__(self):
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision
        if not os.path.exists(MODEL_PATH):
            raise RuntimeError(f"Detection model missing: {MODEL_PATH}")
        self.mp = mp
        options = vision.ObjectDetectorOptions(
            base_options=mp_python.BaseOptions(model_asset_path=MODEL_PATH),
            category_allowlist=["person"],
            score_threshold=config.DETECT_SCORE,
            max_results=3)
        self.detector = vision.ObjectDetector.create_from_options(options)

    def find(self, rgb):
        """Returns None, or a dict with x (-1 left .. +1 right), size (0..1 of picture height), score."""
        h, w = rgb.shape[:2]
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        result = self.detector.detect(image)
        best, score = None, 0.0
        for det in result.detections:
            box = det.bounding_box
            if best is None or box.width * box.height > best.width * best.height:
                best = box
                score = det.categories[0].score if det.categories else 0.0
        if best is None:
            return None
        cx = best.origin_x + best.width / 2.0
        return {"x": (cx - w / 2.0) / (w / 2.0),
                "size": min(1.0, best.height / float(h)),
                "score": float(score)}

    def find_jpeg(self, jpeg):
        import cv2
        bgr = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            return None
        return self.find(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def decide(person, distance):
    """The follow rule. Returns 'turn_left', 'turn_right', 'forward' or None (stand still)."""
    if person is None:
        return None
    if person["x"] < -config.CENTER_DEADBAND:
        return "turn_left"
    if person["x"] > config.CENTER_DEADBAND:
        return "turn_right"
    if distance is not None and 0 < distance < config.FOLLOW_DISTANCE_CM:
        return None                                   # close enough
    if person["size"] >= config.TARGET_SIZE:
        return None
    return "forward"


class Follower:
    """Background loop: look at the newest picture, find the person, tell the dog which way to step."""

    RATE = 5                                          # decisions per second

    def __init__(self, dog, detector=None, on_lost=None):
        self.dog = dog
        self.detector = detector or PersonDetector()
        self.on_lost = on_lost
        self.mode = "idle"                            # "idle" or "follow"
        self.person = None
        self.last_seen = 0.0
        self.last_side = 1
        self.last_dir = None
        self.told_lost = False
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def set_mode(self, mode):
        was, self.mode = self.mode, mode
        if mode == "follow":
            self.last_seen = time.monotonic()         # give it the full search time before saying "lost"
            self.told_lost = False
            self.dog.send({"cmd": "head", "yaw": 0, "pitch": config.FOLLOW_HEAD_PITCH})
        elif was == "follow":
            self.dog.send({"cmd": "gait", "dir": None})
            self.dog.send({"cmd": "head", "yaw": 0, "pitch": 0})

    def status(self):
        seen = self.person is not None
        return {"mode": self.mode, "person_visible": seen,
                "person_position": None if not seen else
                ("left" if self.person["x"] < -0.3 else "right" if self.person["x"] > 0.3 else "center")}

    def step(self, now=None):
        """One look-and-decide cycle. Returns the direction sent (for tests)."""
        now = time.monotonic() if now is None else now
        jpeg = self.dog.jpeg()
        person = None
        if jpeg is not None:
            person = self.detector.find_jpeg(jpeg)
        self.person = person
        if person:
            self.last_seen = now
            self.last_side = 1 if person["x"] >= 0 else -1
            self.told_lost = False
        if self.mode != "follow":
            return None
        lost_for = now - self.last_seen
        if person:
            direction = decide(person, self.dog.status.get("distance"))
        elif lost_for < 0.6:
            direction = self.last_dir                 # a blink in detection: keep doing what we were doing
        elif lost_for < config.SEARCH_SECONDS:
            direction = "turn_right" if self.last_side > 0 else "turn_left"
        else:
            direction = None
            if not self.told_lost:
                self.told_lost = True
                if self.on_lost:
                    self.on_lost()
        self.last_dir = direction
        self.dog.send({"cmd": "gait", "dir": direction})
        return direction

    def _loop(self):
        while self.running:
            t0 = time.monotonic()
            try:
                self.step()
            except Exception as e:
                print(f"[vision] {e}")
                time.sleep(0.5)
            time.sleep(max(0.0, 1.0 / self.RATE - (time.monotonic() - t0)))

    def close(self):
        self.running = False
        time.sleep(0.3)
        try:
            self.detector.detector.close()
        except Exception:
            pass
