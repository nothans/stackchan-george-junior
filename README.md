# StackChan George Junior

A StackChan robot that talks only to a Raspberry Pi in the house: our own firmware on the robot, and a Python "brain" on the Pi that listens, picks a reaction, and speaks.
My son George (9) and I built it in one evening, and he named it George Junior.

<a href="https://www.youtube.com/shorts/lymVMIvleRU"><img src="docs/images/video-thumbnail.jpg" alt="George Junior, a StackChan robot smiling, with sparkles and a heart on its screen" width="270"></a>

Watch it: [the 2:29 video](https://www.youtube.com/shorts/lymVMIvleRU).
The story: [Building a StackChan Robot With My Son](https://nothans.com/stackchan-robot-george-junior/).

## What it does

Leave it alone for a minute and it falls asleep; make a noise and it wakes up.
From the brain's log on the first evening:

```text
21:38:09 idle: falling asleep
21:38:09 say (cute): Yawn...
21:38:23 noise woke it (level 0.216, room 0.010)
21:38:25 say (cute): Yawn...
```

- Answers kid questions out loud: its name, how it feels, the time, the day, the weather, its battery.
- Makes a face for each of the nine stickers in the kit when you say the sticker's name ("angry!", "ha ha!").
- Gets bored after 30 seconds, falls asleep after a minute, and wakes up to a noise or a pet.
- Purrs when you pet the touch pads on its head; a tap is a "Boop!".
- Fills an on-screen love meter with every pet, laugh, and "I love you"; at full it throws a Love Party with a song made on the Pi.
- Glows the current [CheerLights](https://cheerlights.com) color when you say "CheerLights".

Most of these were George's ideas, built the same evening while he played with it.

## How it works

![The robot sends its microphone to the Raspberry Pi; the Pi sends back the face, head moves, lights, and speech](docs/images/how-it-works.png)

The robot runs M5Stack's open-source StackChan firmware with [our patch](firmware/) on top.
It boots straight into its face, starts no cloud services and no AI agent, and opens one Wi-Fi connection to the Pi.

The Pi runs [the brain](brain/), one Python file run by systemd:

- [Vosk](https://alphacephei.com/vosk/) turns the robot's microphone into words, from a fixed list of phrases.
- The brain picks a reaction and sends back the face, the head move, the light color, and the speech.
- [Piper](https://github.com/rhasspy/piper) speaks, and every line it knows ahead of time is rendered once and cached.

Only two requests leave the house: the CheerLights color and the weather.

## What you need

- An M5Stack StackChan kit (SKU K151, ESP32-S3 CoreS3 head with two servos, touch pads, and 12 RGB lights).
- A Raspberry Pi on the same Wi-Fi. Ours is a Pi 3 B+; it works, with the limits in [lessons](docs/lessons.md).
- A computer with Docker (to build the firmware), Python with [uv](https://docs.astral.sh/uv/), and Bluetooth (for Wi-Fi setup).

## Quick start

1. Back up the robot's flash, then build and flash our firmware: [firmware](docs/firmware.md).
2. Deploy the brain to your Pi and put your settings in `brain/brain.local.toml`: [brain](docs/brain.md).
3. Give the robot your Wi-Fi over Bluetooth: `uv run tools/setup_wifi.py`.

The whole path, step by step: [build your own](docs/build-your-own.md).

## Docs

- [Build your own](docs/build-your-own.md): from the box to a robot talking to your Pi.
- [How we built it](docs/how-we-built-it.md): the evening in order, and why each piece is the way it is.
- [Building it with Claude Code](docs/claude-code.md): how an AI coding agent wrote the code and watched the Pi's logs while George played.
- [Firmware](docs/firmware.md): what the patch changes, building, flashing, and the link to the Pi.
- [Brain](docs/brain.md): reactions, words, moods, voices, and settings.
- [Lessons](docs/lessons.md): what surprised us, from servo calibration to a robot hearing itself.
- [Ways to program StackChan](docs/programming-paths.md): the five paths we compared before picking this one.
- [The first evening's log](docs/first-evening-log.txt): 70 minutes of what the brain heard and said.

## In this repo

- `firmware/`: the patch script, our source files, and the Docker build script.
- `brain/`: `stackchan_brain.py`, its tests, settings, voices, the systemd unit, and `deploy.sh`.
- `tools/`: Wi-Fi setup and voice auditions, plus the Bluetooth tools we used before the Pi took over.

## Credits

StackChan began as a community project by Shinya Ishikawa ([stack-chan/stack-chan](https://github.com/stack-chan/stack-chan)), and M5Stack sells it as an official kit with open firmware ([m5stack/StackChan](https://github.com/m5stack/StackChan), MIT).
The kit was a gift from Mr. Roy.
This repo holds only our own code and a script that patches M5Stack's source; it does not include their source.

## License

[MIT](LICENSE).
