# Firmware

Our firmware is M5Stack's StackChan firmware (ESP-IDF, MIT) with [apply_patch.py](../firmware/apply_patch.py) run over it.
This repo holds only our files and the patch script; you clone M5Stack's source yourself.

## What the patch changes

- `firmware/main/main.cpp` is replaced with [src/main.cpp](../firmware/src/main.cpp): the robot boots straight into one app, Home, and never starts the app launcher, the setup wizard, the AI agent (xiaozhi), or the time server.
- [src/app_home/](../firmware/src/app_home/) becomes the Home app: the face, servos, lights, touch pads, and battery, Bluetooth for setup and as a backup control path, and one TCP connection to the Pi ([pi_link.h](../firmware/src/app_home/pi_link.h)).
- [src/sticker_decorators.cpp](../firmware/src/sticker_decorators.cpp) adds decorations: sparkles, steam, lightning bolts, Z z z, string lights, a meter, a smile, an oscilloscope mouth, and wobbling text.
- The face JSON parser (`json_helper.cpp`) learns three new keys and a `visible` flag (below).
  Messages without them behave as before.

The robot makes no network connection except to the Pi.

## Before you flash anything

1. **Back up the whole flash** and check the backup against the chip.
   It is your only way back to exactly what shipped, and it holds your robot's servo calibration.

   ```bash
   uv run --with esptool==5.1.0 esptool --chip esp32s3 --baud 921600 read-flash 0 0x1000000 stackchan-factory.bin
   uv run --with esptool==5.1.0 esptool --chip esp32s3 verify-flash 0 stackchan-factory.bin
   ```

   Keep it out of git: it is 16 MB, and once the robot knows your Wi-Fi, it holds the password.

2. **Keep NVS.** The settings area at `0x9000` holds the factory servo zero points (namespace `servo`, keys `zero_pos_1` for pan and `zero_pos_2` for tilt).
   Flashing a full image overwrites it, and the head loses its calibration.
   Flash only the app and the assets, as below.

3. **Keep the tilt between 5 and 85 degrees.** M5Stack warns that the tilt servo's end stops can stall and damage it.
   The brain clamps every tilt to that range.

## Build

You need Docker and a clone of M5Stack's source with LF line endings (on Windows, `core.autocrlf=true` breaks the patch and the build's own fetch script).
We built from commit `28b9f0c8` (2026-11-04, firmware v1.6.2):

```bash
git clone -c core.autocrlf=false https://github.com/m5stack/StackChan.git
git -C StackChan checkout 28b9f0c8
uv run firmware/apply_patch.py StackChan
```

The patch script finds each change by an exact piece of the source and stops if any piece is missing or appears twice, so a newer upstream fails loudly instead of building something half-patched.
It is safe to run twice.

Then build in Espressif's container (the command is also at the top of [build.sh](../firmware/build.sh)):

```bash
cd firmware
docker run --rm \
  -v "$PWD/../StackChan":/src:ro -v "$PWD/build-out":/out \
  -v stackchan-work:/work -v "$PWD":/scripts:ro \
  espressif/idf:v6.1 bash /scripts/build.sh
```

On Windows, run it from Git Bash with `MSYS_NO_PATHCONV=1` in front.
The named volume `stackchan-work` keeps the fetched dependencies and the build cache between runs.
The script runs `idf.py reconfigure` every time, because the firmware's CMake finds source files once at configure time and silently leaves out new ones.

## Flash

Flash only the app (`0x20000`) and the assets (`0xA00000`), so the bootloader, the partition table, and NVS stay as they are:

```bash
cd build-out
uv run --with esptool==5.1.0 esptool --chip esp32s3 --baud 921600 write-flash \
  --flash-mode dio --flash-size 16MB --flash-freq 80m \
  0x20000 stack-chan.bin 0xa00000 generated_assets.bin
```

`esptool` finds the robot's USB serial port on its own; add `--port COM3` or `--port /dev/ttyACM0` if you have more than one.
If it does not connect, hold the reset button for 3 seconds until the green light comes on, then let go.

The boot log shows both servos loading their saved zero points.

## Wi-Fi and the Pi's address

The robot has no setup screen.
Send it your Wi-Fi over Bluetooth from a computer, and it saves it and restarts:

```bash
uv run tools/setup_wifi.py                          # asks for the network name and password
uv run tools/setup_wifi.py --server my-pi.local     # the brain's host, if not raspberrypi.local
uv run tools/setup_wifi.py --forget                 # erase the saved Wi-Fi
```

It looks for the brain at `raspberrypi.local:8737` until told otherwise.
`.local` names resolve over mDNS.

## The link to the Pi

One TCP connection, from the robot to the Pi.
Every message is a 4-byte header (the type, then the payload length as 24-bit big-endian) and the payload.

| Type | Direction | Payload |
|---|---|---|
| `J` | Pi to robot | Control JSON: `{"avatar": {...}, "motion": {...}, "rgb": {...}}`, any subset |
| `A` | Pi to robot | Speech audio: 16-bit little-endian mono PCM, 24 kHz |
| `S` | Pi to robot | Stop speech: drop any audio still queued |
| `H` | Robot to Pi | Hello: `{"device": "stackchan", "mic_rate": 24000, "speaker_rate": 24000}` |
| `M` | Robot to Pi | Microphone: 16-bit little-endian mono PCM, 24 kHz |
| `E` | Robot to Pi | Events: `speech_start`, `speech_done`, `{"event": "battery", "level": 80, "charging": false}`, `{"event": "touch", "gesture": "press" \| "swipe_forward" \| "swipe_backward"}` |

The `avatar`, `motion`, and `rgb` objects are the same JSON the factory firmware's Dance app takes over Bluetooth, so the same messages also work over Bluetooth.

- `motion`: `{"yawServo": {"angle": 300, "speed": 400}, "pitchServo": {"angle": 200, "speed": 400}}`, angles in tenths of a degree, speed 0 to 1000.
- `rgb`: `{"leftRgbColor": "#ff3c8c", "rightRgbColor": "#ff3c8c", "leftRgbDuration": 0.3, "rightRgbDuration": 0.3}`.
- `avatar`: `leftEye`, `rightEye`, and `mouth`, each with `x`, `y`, `rotation`, `weight`, and `size`.

## Face keys the patch adds

- `emotion`: `neutral`, `happy`, `angry`, `sad`, `doubt`, or `sleepy`.
- `speech`: text for the speech bubble; `""` clears it.
- `visible` on an eye or the mouth: `false` hides it, to swap the mouth for a decoration.
- `decorators`: a list that replaces whatever decorations are showing.
  Each item is a name or an object with `type` and optional `x`, `y`, and `color` (`#rrggbb`).

| Decorator | What it draws | Extra keys |
|---|---|---|
| `heart`, `angry`, `sweat`, `shy`, `dizzy` | The factory artwork | |
| `sparkle` | Twinkling stars | |
| `steam` | Puffs rising from the head | |
| `bolt` | Lightning flashes | |
| `zzz` | Z z z drifting up | |
| `stringlights` | A string of lights across the top | `color` |
| `meter` | A battery-style meter that fills | `level` 0 to 100, `from`, `rainbow` |
| `smile` | A big smile in place of the mouth | |
| `wave` | An oscilloscope mouth that follows the speech | |
| `haha` | Wobbling "HA HA!" | |
| `text` | Wobbling text | `text` |

The face message for the "It's alive!" finale:

```json
{"leftEye": {"weight": 72, "rotation": 1550}, "rightEye": {"weight": 72, "rotation": -1550},
 "mouth": {"weight": 80},
 "decorators": ["sparkle", {"type": "text", "text": "IT'S ALIVE!", "x": 0, "y": -92, "color": "#c8ff40"}]}
```

## Bluetooth

Home keeps the factory Bluetooth service (`e2e5e5e0-1234-5678-1234-56789abcdef0`) running, so the robot can be driven without the Pi.
The config characteristic (`e2e5e5e3-...`) takes `setWifi`, `setServer`, and `forgetWifi`; the robot advertises as "StackChan".

## Going back to the factory firmware

Write your backup to the whole chip:

```bash
uv run --with esptool==5.1.0 esptool --chip esp32s3 --baud 921600 write-flash 0 stackchan-factory.bin
```

M5Stack's M5Burner also restores the official firmware, but its image blanks NVS, so the head falls back to the default servo zero points.
