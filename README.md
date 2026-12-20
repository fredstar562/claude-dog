# Claude robot dog

Claude as the mind of a SunFounder PiDog. The dog is the body; your Mac does the heavy work.

```
 PiDog (Raspberry Pi 4)                 Your Mac                          Cloud
 camera, microphone, sensors  --Wi-Fi-->  speech-to-text (Whisper)
                                          person detection (follow me)
                                          your words + photo  ---------->  Claude decides
 legs, head, lights, speaker  <--Wi-Fi--  moves + speech (Piper)  <------  actions + reply
```

- `dog/` runs on the Pi inside the dog. It streams what the dog sees and hears and carries out moves.
- `brain/` runs on your Mac. It listens, watches, talks to Claude and tells the dog what to do.

## What you need

- **To try it with no dog:** a Mac and a Claude API key. Nothing else.
- **For the real dog:** a SunFounder PiDog kit, a Raspberry Pi 4, a microSD card, and the same API key.

## Want the dashboard from the video?

The dashboard running on the screens behind the dog is Founder OS, a separate free repo:
**https://github.com/Bennettxai/FounderOS**

The dog does not need it, and it does not need the dog.

## Get the code

```
git clone https://github.com/fredstar562/claude-dog.git
cd claude-dog
```

## Tonight, with no dog: test the brain on your Mac

Your Mac's camera, microphone and speakers stand in for the dog. Moves are printed instead of made.

1. Get a Claude API key: platform.claude.com > API keys > Create key. Keep it out of chats and screenshots.
2. In Terminal:

   ```
   bash setup_mac.sh
   ```

   It installs everything into this folder (a few minutes) and opens a file called `.env`.
   Replace `paste-your-key-here` with your key, save, close.
3. Start it:

   ```
   ./test_on_mac.sh
   ```

   macOS asks to let Terminal use the camera and microphone. Allow both, then start it again.

Now type `sit and shake hands`, or say "Buddy, what can you see?" out loud. Try `follow me` and move
left and right in front of the camera: it prints `turn left` and `turn right` (from the dog's point of
view, facing you), and `forward` when you step back. Say or type `stop` at any time. `quit` exits.

## When you have a microSD card: bring up the real dog

1. **Flash the card** with Raspberry Pi Imager on your Mac: Raspberry Pi OS (64-bit). In the settings
   screen set hostname `pidog`, a username and password, your Wi-Fi, and turn on SSH.
   Put the card in the Pi and switch the dog on. Give it two minutes.
2. **Copy the dog's program over** (asks for the Pi password you just set):

   ```
   ./send_to_dog.sh yourname@pidog.local
   ```

3. **Install SunFounder's software** on the dog:

   ```
   ssh yourname@pidog.local
   bash ~/claude-dog/install_sunfounder.sh
   cd ~/robot-hat && sudo bash i2samp.sh        # answer y three times; the Pi restarts
   ```

4. **Calibrate the legs** (SunFounder's tool, with the ruler from the kit). Skipping this makes it walk badly.

   ```
   ssh yourname@pidog.local
   cd ~/pidog/examples && sudo python3 0_calibration.py
   sudo python3 1_wake_up.py                    # SunFounder's demo: a quick check that it moves
   ```

5. **Start the body** on the dog and leave it running:

   ```
   ~/claude-dog/start.sh
   ```

6. **Start the brain** on your Mac:

   ```
   ./check.sh dog        # one-off: sensors, a photo, a tail wag, a spoken hello
   ./run.sh
   ```

Put the dog on the floor, not a table.

## Talking to it

Start with its name: "Buddy, follow me", "Buddy, sit", "Buddy, shake hands", "Buddy, what's in front of you?"
"Stop" works with or without the name. Anything typed into the brain's window works without the name.

Claude can use: follow me, stop, walk, turn, look (head + photo), and the dog's built-in moves:
sit, stand, lie, bark, bark harder, pant, wag tail, shake head, stretch, doze off, push up, howling,
twist body, scratch, handshake, high five, lick hand, nod, think, recall, fluster, surprise,
feet shake, relax neck, waiting.

Lights: cyan = listening, yellow = thinking, pink = speaking, green = following, white = no brain connected.

## Settings

Everything is in `brain/config.py`: the dog's name and wake words, which microphone and speaker to use,
the Claude model, follow distance, and how far off-centre you can be before it turns.

## Checks

```
./check.sh claude     # API key works
./check.sh speak      # voice through the Mac
./check.sh mic        # Mac microphone + speech-to-text
./check.sh camera     # Mac camera + person detection
./check.sh dog        # the real dog over Wi-Fi
```

## If something is off

- **"No Claude API key yet"**: run `open -e .env` and paste the key.
- **Camera or mic silent on the Mac**: System Settings > Privacy & Security > Camera / Microphone > allow Terminal.
- **"not connected to the dog"**: is `start.sh` running on the dog? Same Wi-Fi? Try the Pi's IP address
  instead of `pidog.local` in `brain/config.py`.
- **"the dog refused the connection"**: run `./send_to_dog.sh` again and restart `start.sh`.
- **No sound from the dog**: `start.sh` uses sudo (needed for the speaker), and `i2samp.sh` must have been run once.
- **Dog has no microphone**: the brain says so and listens on the Mac's microphone instead. A USB mic in the Pi fixes it.
- **It ignores you**: set `VERBOSE = True` in `brain/config.py` to see what it heard. Add the misheard
  spelling of the name to `WAKE_WORDS`.
- **Follow wobbles left and right**: raise `CENTER_DEADBAND`. **Stops too far from you**: lower `FOLLOW_DISTANCE_CM`.
- **Picture upside down**: start the body with `~/claude-dog/start.sh --flip`.

## Safety built into the dog

- A walk order lasts 1.2 seconds. If the brain or the Wi-Fi goes quiet, the dog finishes its step and stops.
- It will not walk forward when the ultrasonic sensor sees something closer than 15 cm.
- If the brain disconnects, it stops and sits.
- The link needs the password in `dog/token.txt`, made on your Mac by setup. It only protects against
  other devices on your Wi-Fi sending commands by accident; keep the dog on a network you trust.

## Honest limits

- The dog walks slowly: the library's own gait numbers work out to under 10 cm a second. Follow me means
  it trails you around a room, not down the street.
- Following uses one low camera. It needs to see a good part of you, in decent light, a metre or two away.
- Spoken "stop" has to be heard over the servos. Typing `stop` on the Mac always works.
- Each request to Claude takes a second or two. Following does not wait for Claude.
- This code was tested against SunFounder's real library on simulated hardware, not on a physical dog yet.
  Expect to tune the numbers in `brain/config.py` the first evening.
