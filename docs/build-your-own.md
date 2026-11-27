# Build your own

From the box to a StackChan that talks only to a Raspberry Pi in your house.
We went from the box to a talking robot in one evening.

## What you need

- An M5Stack StackChan kit (SKU K151).
- A Raspberry Pi with Raspberry Pi OS, on your Wi-Fi, that you can reach over SSH with a key.
  A Pi 3 B+ works; a newer one renders speech faster.
- A computer with:
  - [uv](https://docs.astral.sh/uv/), which runs every Python script here with pinned packages.
  - Docker.
  - Git.
  - Bluetooth.
  - A USB-C cable for the robot.

## 1. Back up the robot

Plug the robot into the computer with the USB-C port on its base and read the whole flash:

```bash
uv run --with esptool==5.1.0 esptool --chip esp32s3 --baud 921600 read-flash 0 0x1000000 stackchan-factory.bin
uv run --with esptool==5.1.0 esptool --chip esp32s3 verify-flash 0 stackchan-factory.bin
```

The second command must say the digest matched.
Keep the file somewhere safe and out of git; it is your way back, and it holds your robot's servo calibration.

## 2. Build the firmware

```bash
git clone https://github.com/nothans/stackchan-george-junior.git
cd stackchan-george-junior
git clone -c core.autocrlf=false https://github.com/m5stack/StackChan.git
git -C StackChan checkout 28b9f0c8
uv run firmware/apply_patch.py StackChan
cd firmware
docker run --rm -v "$PWD/../StackChan":/src:ro -v "$PWD/build-out":/out \
  -v stackchan-work:/work -v "$PWD":/scripts:ro espressif/idf:v6.1 bash /scripts/build.sh
```

On Windows, run these in Git Bash and put `MSYS_NO_PATHCONV=1` in front of `docker run`.
The first build fetches the firmware's dependencies and takes a while; later builds reuse them.

## 3. Flash it

Flash only the app and its assets, so the servo calibration stays:

```bash
cd build-out
uv run --with esptool==5.1.0 esptool --chip esp32s3 --baud 921600 write-flash \
  --flash-mode dio --flash-size 16MB --flash-freq 80m \
  0x20000 stack-chan.bin 0xa00000 generated_assets.bin
cd ../..
```

The robot restarts into its face with "Wi-Fi setup: run setup_wifi.py" in a speech bubble.

## 4. Set up the Pi

On the Pi:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
sudo apt install -y unzip
```

Then, on your computer, make `brain/brain.local.toml` with your Pi and your names (see [brain settings](brain.md#settings)):

```toml
[deploy]
ssh = "pi@raspberrypi.local"

[names]
robot = "Sparky"
kid = "Ada"
gift_from = "Grandma"
meet_kid = "Nice to meet you, Ada!"
robot_heard = ["sparky", "hey sparky"]
kid_heard = ["my name is ada", "i'm ada", "ada"]

[weather]
latitude = 35.68
longitude = 139.69
units = "celsius"
```

Deploy and run the tests:

```bash
uv run --script brain/test_brain.py
bash brain/deploy.sh
```

The tests use their own settings, so they pass whatever your names are.
Check that the Vosk model knows your names:

```bash
ssh pi@raspberrypi.local '~/.local/bin/uv run --script ~/stackchan/stackchan_brain.py --check'
```

## 5. Connect the robot

```bash
uv run tools/setup_wifi.py
```

Type your Wi-Fi name and password; the robot saves them and restarts.
If your Pi is not called `raspberrypi`, point the robot at it:

```bash
uv run tools/setup_wifi.py --server my-pi.local
```

When it connects, the robot says hello in its own voice.

## 6. Watch it while you play

```bash
ssh pi@raspberrypi.local journalctl -fu stackchan-brain -o cat
```

Every phrase it hears, the reaction it picks, and every line it says show up here.
Say "hello", "what's your name?", "it's alive!", and pet its head.
Then leave it alone for a minute and watch it fall asleep.

## If something is off

- **It never connects.** Check the log for `robot connected`.
  If that line never appears, the robot cannot find the Pi: set the server by address with `setup_wifi.py --server 192.168.1.50`.
- **It does not react to a word.** The log shows what Vosk heard.
  If it never hears a name, run `--check`; a word outside the model's vocabulary cannot be heard.
- **It is slow to answer.** The first start renders every line; wait for `all phrases ready` in the log.
- **The head points the wrong way.** NVS was overwritten.
  Restore your backup, then flash only the app and assets.
