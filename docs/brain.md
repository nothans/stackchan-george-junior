# Brain

The brain is one Python file, [brain/stackchan_brain.py](../brain/stackchan_brain.py), run on a Raspberry Pi by systemd as the `stackchan-brain` service.
The robot connects to it on port 8737 and streams its microphone; the brain listens, picks a reaction, and sends back the face, head moves, lights, and speech.
It keeps the moods too: bored, asleep, and the love meter.

`uv` runs it with its packages pinned in the file's header (numpy, Piper, soxr, Vosk), so nothing is installed into the Pi's own Python.

## Deploy

From a computer with SSH key access to the Pi:

```bash
bash brain/deploy.sh                        # to pi@raspberrypi.local
PI=me@my-pi.local bash brain/deploy.sh      # to another Pi
```

It copies the brain and its settings to `~/stackchan/` on the Pi, downloads the Piper voice (about 80 MB) and the Vosk model (about 40 MB) the first time, installs the service for the SSH user, and restarts it.
The Pi needs [uv](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`), and `unzip` for the Vosk model.

On the first start, the brain renders every fixed line into `~/stackchan/cache`, about two seconds each on a Pi 3 B+.
Then it renders the 720 clock times and 101 battery levels one at a time, 20 seconds apart, only while nobody is playing, so the Pi stays cool.
A live answer (the weather, the day, or a time whose line is not cached yet) is rendered on the spot, and the robot looks up while the Pi works on it.

Watch it:

```bash
ssh pi@raspberrypi.local journalctl -fu stackchan-brain -o cat
```

## Settings

[brain/brain.toml](../brain/brain.toml) holds the defaults.
Put your own values in `brain/brain.local.toml` under the same section names; it is read on top, `deploy.sh` copies it, and `.gitignore` keeps it out of git.

```toml
[deploy]
ssh = "me@my-pi.local"            # where deploy.sh copies the brain

[names]
robot = "Sparky"
kid = "Ada"
gift_from = "Grandma"
meet_kid = "Nice to meet you, Ada!"
where_am_i = "I'm in the kitchen!"
robot_heard = ["sparky", "hey sparky"]
kid_heard = ["my name is ada", "i'm ada", "ada"]

[weather]
latitude = 35.68
longitude = 139.69
units = "celsius"
```

- `[names]` fills in the lines: `"Hi {kid}!"` becomes "Hi Ada!".
- `robot_heard` and `kid_heard` are what it listens for.
  Vosk's small model only knows the words in its vocabulary, so a name it does not know can never match.
  Check on the Pi: `uv run --script ~/stackchan/stackchan_brain.py --check`.
- `[weather]` is a city-level location for Open-Meteo (no account or key).
  Without it, the robot says "I can't see outside right now."
- `[listen]` sets the port and the Vosk model folder.
- `[cable82]` connects JARVIS to a [CABLE 82](https://github.com/nothans/cable-82) TV channel; leave `url` empty to leave JARVIS out.

Names are read when the service starts (`sudo systemctl restart stackchan-brain`); the weather location is read on every question.

## Voices

[brain/voice.toml](../brain/voice.toml) has three voices:

- `cute`, for almost everything: Piper speaker 660, George's pick, at its natural pitch.
- `robot`, for announcements like "Power surge. Systems online.": speaker 20, flat, with ring modulation (a 55 Hz metallic buzz) and bit crushing to 7 bits.
- `jarvis`, only with a TV set up: espeak-ng with CABLE 82's JARVIS settings.

Change a number and restart the service, and every line is rendered again in the new voice.
Try a voice before deploying it:

```bash
uv run --script brain/stackchan_brain.py --wav test.wav --voice robot "Systems online."
```

To hear several Piper speakers, use [tools/voice_audition.py](../tools/voice_audition.py) on a PC.

## Listening

Vosk listens to the robot's microphone with a grammar: the list of phrases in `WORDS`, and nothing else.
That keeps it fast on a Pi 3 B+, and it can only ever return words the brain knows what to do with.

- The microphone is ignored from the robot's `speech_start` until half a second after `speech_done`, so it never hears itself.
- Vosk ends a phrase at every short pause, so the brain joins everything it heard in the last 2.5 seconds before matching.
- A question beats a sticker word ("can you dance, boring" is a dance), and otherwise the longest phrase wins.
- A phrase inside a longer one that also matched does not count on its own: "george" in "hey george junior" is the robot's name, not the kid's.
- A repeat of what it is already doing is ignored, so asking twice does not restart the answer.

## Reactions

| Said | Reaction |
|---|---|
| angry, mad, grumpy | Angry eyebrows, red lights, a head shake: "Grrr! I'm so mad!" |
| steaming, kettle | Steam, orange lights: "Hmph! I'm steaming!" |
| bored, boring, sleepy | Droopy eyes, a sweat drop: "So... boring..." |
| happy, smile, sparkles | Sparkles and a big smile: "Yay! I'm so happy!" |
| sideways, shy | A sideways look: "Who, me?" |
| in love, love | Hearts, pink lights: "Aww, I love you!" |
| laughing, ha ha, funny | "HA HA!" in wobbling letters: "Ha ha ha ha!" |
| excited, yay, wow | Wide eyes: "Woo hoo!" |
| hello, hi | "Hi George!" |
| it's alive | The Frankenstein routine: dark, lightning, "Power surge. Systems online.", a jolt, looking around, "It's alive!" |
| cheer lights | The current CheerLights color on its lights and as string lights on screen |
| dance, dance party | A dance, or an 8-second chiptune made on the Pi with rainbow lights |
| good morning, good night, wake up | Greetings ("Silly, it's nighttime!" if you get it wrong), falling asleep, a slow wake-up |
| what's your name, how are you, how old are you, who made you, what do you like, favorite color, are you my friend, where are you from, where do you live, where are you, what are you | Answers in its voice; "how are you" depends on its last mood |
| what time is it, what day is it, what's the weather, how's your battery | Live answers; the weather comes from Open-Meteo, the battery from the robot's own reports |

Each reaction goes back to a neutral face 4 seconds after it ends.

## Moods

- **Bored** after 30 seconds with nothing to do: "Hmmm...".
- **Asleep** after 60 seconds: a yawn, eyes close, lights out, Z z z.
- **Awake** again at any sound more than five times the room's quiet level (and at least 0.02 RMS) for 60 ms, or a pet.
  The room level is a running average of the quiet room.
- **Petting**: a swipe on the head pads purrs and says "That feels nice!"; a tap is a "Boop!".
  A tap waits half a second, because the pads report a press before every swipe.
- **The love meter**: every pet, laugh, "I love you", greeting, and friendly question fills a fifth of a rainbow meter on screen.
  At full, it says "I'm full of love!" and starts the Love Party: a 3-2-1 countdown and a 12-second, 140 BPM song made on the Pi (kick, snare, hi-hats, a bassline, and a square-wave lead), with big head sweeps and the two light strips in opposite rainbow colors.
  Getting bored drains a fifth; sleep empties it.
- **Battery**: reports arrive every 30 seconds.
  At 20% or below it asks to be charged, and a real plug-in gets a thank-you.

## Tests

```bash
uv run --script brain/test_brain.py
```

They run anywhere, with no robot, Pi, Vosk, or Piper, against [test_settings.toml](../brain/test_settings.toml).
They include every phrase George Junior heard on its first evening, each with the reaction it should start, and checks that every fixed line is rendered ahead and every generated sound is loud enough without clipping.

## Changing what it does

- New words: add them to `WORDS` under a reaction.
- A new reaction: write an `async def` that takes the robot, add it to `REACTIONS`, and add its fixed lines to `PHRASES` so they are rendered ahead.
  A test fails if a fixed line is missing from `PHRASES`.
- More variety: `VARIANTS` maps a line to a few it picks from.
