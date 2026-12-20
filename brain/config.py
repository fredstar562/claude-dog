"""Every setting you are likely to change, in one place."""

# ---- The dog ---------------------------------------------------------------
DOG_NAME = "Buddy"
DOG_HOST = "pidog.local"          # the hostname you set in Raspberry Pi Imager, plus .local (or the Pi's IP address)

# ---- Claude (runs in Anthropic's cloud; needs internet and an API key) -----
MODEL = "claude-haiku-5-5"        # fast and cheap. "claude-sonnet-5-5" is smarter but slower.
MAX_TOKENS = 500
SEND_PHOTO = True                 # attach what the dog sees to every request

# ---- Voice -----------------------------------------------------------------
# The dog only acts on speech that contains one of these words.
# The extra spellings are how speech-to-text sometimes hears the name.
# Set to [] to act on everything it hears (not recommended).
WAKE_WORDS = ["buddy", "buddie", "body", "bud"]
MIC = "auto"                      # "auto" = the dog's microphone if it has one, else this computer's. Or "dog" / "computer".
SPEAKER = "dog"                   # "dog" or "computer"
VOLUME = 100                      # dog speaker volume, 0..100
WHISPER_MODEL = "base.en"         # speech-to-text. "small.en" is more accurate and still quick on a Mac.
PIPER_VOICE = "en_US-lessac-medium"
MIC_THRESHOLD = 0.0               # 0 = measure the room at start-up. Raise (e.g. 0.03) if servo noise triggers it.
SILENCE_SECONDS = 0.8             # this much quiet ends a sentence
MAX_UTTERANCE_SECONDS = 10

# ---- Following -------------------------------------------------------------
DETECT_SCORE = 0.35               # lower = spots you more easily, but more false alarms
CENTER_DEADBAND = 0.30            # how far off-centre you can be before it turns. Raise if it wobbles left-right.
FOLLOW_DISTANCE_CM = 60           # stop walking when the ultrasonic sensor sees you this close
TARGET_SIZE = 0.90                # also stop when you fill this much of the picture height
FOLLOW_HEAD_PITCH = 20            # head tilt up while following, degrees (the dog is low; it needs to look up at you)
SEARCH_SECONDS = 8                # after losing you, turn toward where you went for this long, then wait
TOUCH_REACTS = True               # wag the tail when you pat its head

VERBOSE = False
