"""The dog's hearing and voice. Both run on this computer.

Hearing: microphone sound -> split into sentences by loudness -> Whisper (speech to text)
Voice:   text -> Piper (text to speech) -> sent to the dog's speaker
"""
import io
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave

import numpy as np

import config
from link import play_on_computer

RATE = 16000
BLOCK = 1600                                  # 0.1 s of audio
MODELS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models")


class Segmenter:
    """Cuts a stream of audio blocks into utterances using loudness.

    Feed it 0.1 s blocks (float32, -1..1). It returns a finished utterance
    (one numpy array) when the speaker goes quiet, otherwise None.
    """

    def __init__(self, threshold=0.0):
        self.threshold = threshold
        self.auto = threshold <= 0
        self.noise = []
        self.reset()

    def reset(self):
        self.buf, self.pre = [], []
        self.quiet = self.loud = self.voiced = 0
        self.active = False

    def feed(self, block):
        level = float(np.sqrt(np.mean(block * block)))
        if self.auto and len(self.noise) < 10:
            self.noise.append(level)            # first second: measure the room
            if len(self.noise) == 10:
                self.threshold = max(0.012, 3.0 * float(np.median(self.noise)))
            return None
        loud = level > self.threshold
        if not self.active:
            self.pre = (self.pre + [block])[-3:]
            self.loud = self.loud + 1 if loud else 0
            if self.loud >= 2:
                self.active, self.buf, self.quiet, self.voiced = True, list(self.pre), 0, 2
            return None
        self.buf.append(block)
        self.quiet = 0 if loud else self.quiet + 1
        self.voiced += 1 if loud else 0
        too_long = len(self.buf) * BLOCK / RATE >= config.MAX_UTTERANCE_SECONDS
        if self.quiet * BLOCK / RATE >= config.SILENCE_SECONDS or too_long:
            audio, voiced = np.concatenate(self.buf), self.voiced
            self.reset()
            return audio if voiced >= 3 else None      # under 0.3 s of sound is a click, not speech
        return None


def extract_command(text):
    """Returns the command if the sentence contains a wake word, else None."""
    clean = re.sub(r"[^a-z0-9' ]+", " ", text.lower())
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return None
    if not config.WAKE_WORDS:
        return text.strip()
    for word in config.WAKE_WORDS:
        m = re.search(r"\b" + re.escape(word.lower()) + r"\b", clean)
        if m:
            rest = clean[m.end():].strip()
            before = clean[:m.start()].strip()
            if before in ("hey", "ok", "okay", "hi", "yo", "hello"):
                before = ""
            command = (before + " " + rest).strip()
            return command or "hello"
    return None


def dog_blocks(dog):
    """Microphone audio sent by the dog, as 0.1 s float blocks. Yields None while nothing arrives."""
    while True:
        try:
            chunk = dog.audio.get(timeout=0.5)
        except queue.Empty:
            yield None
            continue
        if len(chunk) == BLOCK * 2:
            yield np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0


def computer_blocks(device=None):
    """This computer's microphone, as 0.1 s float blocks."""
    import sounddevice as sd
    err = None
    for rate, step in ((RATE, 1), (48000, 3)):          # some microphones only do 48 kHz
        try:
            stream = sd.InputStream(samplerate=rate, channels=1, dtype="float32",
                                    blocksize=BLOCK * step, device=device)
            stream.start()
            break
        except Exception as e:
            err = e
    else:
        raise RuntimeError(f"Could not open this computer's microphone: {err}")
    count, peak = 0, 0.0
    while True:
        data, _ = stream.read(BLOCK * step)
        block = data[:, 0]
        if step > 1:
            block = block.reshape(-1, step).mean(axis=1)
        if count < 30:                                   # first 3 seconds: is anything coming in at all?
            count, peak = count + 1, max(peak, float(np.abs(block).max()))
            if count == 30 and peak < 1e-4:
                print("[ears] the microphone is completely silent. On a Mac, allow Terminal under "
                      "System Settings > Privacy & Security > Microphone, then start again.")
        yield block.astype(np.float32)


class Ears:
    """Listens in the background. Calls on_heard(text) for every sentence it hears."""

    def __init__(self, on_heard, blocks, where=""):
        from faster_whisper import WhisperModel
        self.on_heard = on_heard
        self.blocks = blocks
        self.paused = False
        self.running = True
        print(f"[ears] loading Whisper {config.WHISPER_MODEL} (the first run downloads it, about 150 MB)...")
        self.model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
        self.segmenter = Segmenter(config.MIC_THRESHOLD)
        print(f"[ears] listening on {where}. Stay quiet for one second while I measure the room...")
        threading.Thread(target=self._loop, daemon=True).start()

    def transcribe(self, audio):
        segments, _ = self.model.transcribe(audio, language="en", beam_size=1,
                                            condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments).strip()

    def _loop(self):
        try:
            for block in self.blocks:
                if not self.running:
                    return
                if block is None:
                    continue
                if self.paused:
                    self.segmenter.reset()
                    continue
                audio = self.segmenter.feed(block)
                if audio is None:
                    continue
                try:
                    text = self.transcribe(audio)
                except Exception as e:
                    print(f"[ears] {e}")
                    continue
                if text:
                    self.on_heard(text)
        except Exception as e:
            print(f"[ears] {e}\n[ears] voice input is off; type requests instead.")


class Mouth:
    """Turns text into speech and plays it on the dog (or on this computer)."""

    def __init__(self, dog):
        self.dog = dog
        self.voice = None
        self.lock = threading.Lock()
        self.ears = None                       # set by main so the dog does not hear itself
        path = os.path.join(MODELS_DIR, config.PIPER_VOICE + ".onnx")
        try:
            try:
                from piper_tts import PiperVoice
            except ImportError:
                from piper import PiperVoice
            self.voice = PiperVoice.load(path)
        except Exception as e:
            print(f"[mouth] Piper voice not loaded ({e}); using the system voice instead")

    def synthesize(self, text):
        """Returns WAV bytes, or None."""
        if self.voice is not None:
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav:
                self.voice.synthesize_wav(text, wav)
            return buf.getvalue()
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            if shutil.which("say"):                                    # macOS
                subprocess.run(["say", "-o", path, "--data-format=LEI16@22050", text], check=False)
            elif shutil.which("espeak-ng"):
                subprocess.run(["espeak-ng", "-w", path, text], check=False)
            data = open(path, "rb").read()
            return data if len(data) > 100 else None
        finally:
            os.remove(path)

    def say(self, text):
        text = text.strip()
        if not text:
            return
        print(f"[{config.DOG_NAME}] {text}")
        with self.lock:
            try:
                wav = self.synthesize(text)
                if not wav:
                    return
                if self.ears:
                    self.ears.paused = True
                on_dog = config.SPEAKER == "dog" and not self.dog.simulated and self.dog.connected.is_set()
                if on_dog:
                    self.dog.play_wav(wav)
                else:
                    play_on_computer(wav)
                time.sleep(0.4)                # let the echo die before listening again
            except Exception as e:
                print(f"[mouth] {e}")
            finally:
                if self.ears:
                    self.ears.paused = False
