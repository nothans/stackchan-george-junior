# How we built it

George and I built George Junior on 2026-11-25, from the sealed box to a robot with moods, in one evening.
This is the order we did it in, and why each piece ended up the way it is.

## 1. Unbox, and back up before touching anything

The kit (M5Stack K151) came with a sheet of nine StackChan stickers, each a different mood, and George loved it.
The robot shipped charged, with factory firmware v1.2.4; the latest was v1.6.2.

![George Junior's parts: the face, a camera and two microphones, two servos, three touch pads, and twelve lights](images/stackchan-features.png)

Before tapping anything on the welcome screen, we plugged it into the PC, read the whole 16 MB flash to a file, and checked the file against the chip:

```bash
uv run --with esptool==5.1.0 esptool --chip esp32s3 --baud 921600 read-flash 0 0x1000000 stackchan-factory.bin
uv run --with esptool==5.1.0 esptool --chip esp32s3 verify-flash 0 stackchan-factory.bin
```

That backup paid off right away.
The settings area of the flash (NVS) holds each robot's servo calibration, measured at the factory, and the official update image blanks it.
Our kit's zero points were about 14 and 21 degrees off the firmware's defaults.
So every flash after that kept NVS: first a v1.6.2 image with our NVS spliced in, then only the app and its assets.

## 2. Drive the factory firmware over Bluetooth

Reading the v1.6.2 source showed that the Dance app opens a Bluetooth server with no pairing and no login, taking JSON for the head, the face, and the lights.
[tools/stackchan_ble.py](../tools/stackchan_ble.py) drives it from a PC with `bleak`.
The first thing we did with it was CheerLights: the robot's lights follow the [CheerLights](https://cheerlights.com) color, and it nods when the color changes.
The first color was green.

## 3. Sticker faces by voice

George's favorite thing was the sticker sheet, so the first demo was the stickers: hold one up, say its name, and the robot makes that face.
[tools/sticker_voice.py](../tools/sticker_voice.py) listened on the PC microphone with Whisper and sent the face over Bluetooth.
George said "angry!", and it worked.
"Ha ha" made it laugh back, and that became his favorite.

The factory firmware cannot draw the stickers' flames, sparkles, or steam over Bluetooth.
That was the first reason to build our own firmware.

## 4. Our own firmware

M5Stack's firmware is open source (ESP-IDF, MIT).
[firmware/apply_patch.py](../firmware/apply_patch.py) changes a v1.6.2 checkout in a few places:

- Boot straight into one app, Home: the face, servos, lights, touch pads, and battery.
- Never start the AI agent, the app launcher, or any cloud service.
- Add sticker decorations: sparkles, steam, lightning bolts, Z z z, string lights, a rainbow meter, an oscilloscope mouth, and text like "IT'S ALIVE!".
- Talk to one Raspberry Pi over Wi-Fi.

It builds in Docker, and flashing only the app and assets over USB takes about a minute and leaves the calibration alone.
Details: [firmware](firmware.md).

## 5. Move the brain to a Raspberry Pi

With the PC doing the listening, the robot only worked while the PC was on.
We already had a Raspberry Pi 3 B+ running voice commands for our retro TV channel, so the brain moved there.
The robot streams its microphone to the Pi; the Pi decides what to do and sends back the face, head moves, lights, and speech, which plays on the robot's own speaker.

Two changes came with the move:

- Listening went from Whisper to Vosk, which the Pi already ran for its voice commands.
  Vosk listens for a fixed list of phrases, which keeps it fast on a Pi 3 B+ and means it only ever returns words the brain knows what to do with.
- Speaking went to Piper, rendered ahead of time and cached, because the Pi 3 B+ renders speech slower than real time.

## 6. A voice George liked

The first voice was Piper speaker 20, pitched up by speeding it up.
George said it was "something that came out of my nightmares."
Speeding a voice up moves its formants along with the pitch, which makes it sound unnatural.
So George auditioned six natural voices with no pitch change and picked speaker 660 ([tools/voice_audition.py](../tools/voice_audition.py)).

![Waveforms of the first try and the six voices George auditioned](images/voice-audition.png)

## 7. George names it

George asked it "what's your name?", so it needed one.
He named it George Junior, and it answers "I'm George Junior! What's your name?", then "Nice to meet you, George! We have the same name!"

## 8. George's ideas

From there, George asked for things and we built them while he played:

- Questions: how are you, how old are you, who made you, what time is it, what day is it, what's the weather, how's your battery.
- Greetings, good night, and a slow wake-up with a stretch and a yawn.
- Bored after 30 seconds with nothing to do, asleep after a minute, and awake again at any noise.
- Petting: a swipe on the head pads purrs and says "That feels nice!"; a tap is a "Boop!".
- A love meter that fills a fifth with each pet, laugh, and "I love you", and a Love Party at full: a 3-2-1 countdown, a 140 BPM song made on the Pi, big head sweeps, and rainbow lights.

How each one works: [brain](brain.md).
How the fixes came out of the Pi's log while he played: [building it with Claude Code](claude-code.md).

## 9. Tests from what it heard

At the end of the evening, every phrase the robot heard (96 different ones, a nine-year-old and his dad talking) became a test, with the reaction it should start.
A fix for one mishearing that breaks another now fails a test.
