# Ways to program StackChan

Before writing any code, we compared five ways to put our own code on the kit (M5Stack K151) without the StackChan phone app.
This is that research, from the vendor docs and the source repos listed at the bottom, as of 2026-11-25.
We took path 5 (the factory firmware from source) because it keeps everything the robot already does, its face, servos, lights, and touch pads, and let us cut the cloud parts out.
Only path 5 and the Bluetooth control below were tried on our kit; the rest is unverified.

## The short answer

Every path starts with one USB flash.
After that, three of them can update over Wi-Fi.

| Path | Language | First flash | Updates over Wi-Fi | Good for |
|---|---|---|---|---|
| Arduino / PlatformIO + `M5StackChan` library | C++ | USB | Yes, if we add ArduinoOTA to our sketch | The main demo; full control of every part |
| Stack-chan community firmware (Moddable) | JavaScript / TypeScript, or blocks | USB, from a browser | No (MODs install over USB; BLE is for preferences and messages) | George: block editor, face editor, simulator |
| ESPHome + Home Assistant | YAML | USB | Yes, built in (`ota: platform: esphome`) | Wiring it into the house |
| UiFlow2 (MicroPython) | Python or blocks | USB, with M5Burner | Yes, through M5Stack's web IDE (an M5Stack account, not the app) | Quick scripts; the best-documented servo API |
| Factory firmware from source (ESP-IDF) | C++ | USB | It has its own OTA, pointed at M5Stack's servers | Changing the stock behavior, or its AI agent |

On paper, Arduino or PlatformIO gives the most control (servos, LEDs, touch, IR, NFC, camera, and audio, and ArduinoOTA for updates over Wi-Fi), and the Stack-chan block editor is the best place for a kid to build on his own.
We took path 5 anyway, because the factory firmware already had the face, the moods, the servo calibration, and the touch handling, and we only had to remove the cloud parts and add a link to the Pi.

## Before flashing anything

1. **Back up the factory firmware.**
   Our own full dump is the most reliable way back, since no vendor tool has to still exist.
   Command (16 MB flash; tested on our kit, then checked with `verify-flash`):
   `uv run --with esptool==5.1.0 esptool --chip esp32s3 read-flash 0 0x1000000 stackchan-factory.bin`
   Keep the file outside the repo (it is 16 MB and holds Wi-Fi settings once configured).
2. **The official way back is M5Burner.**
   Search "StackChan", tick "Only Official", Burn.
   The desktop M5Burner ends service on 2027-01-01; the web version can also restore StackChan (third-party report, unverified).
3. **Download mode:** hold RST for 3 seconds until the green light comes on, then release; the light going off means download mode.
   Use the USB-C port on the base.
4. **Calibrate the servos after any new firmware.**
   Every unit's assembly differs, and each firmware stores its own zero (UiFlow2 has a calibration example; Arduino has `examples/Servo/HomeCalibration`; ESPHome has a calibration button).
5. **Keep the tilt servo between 5 and 85 degrees.**
   M5Stack warns the end stops can stall and permanently damage it.
   Don't force the head by hand while the servos might be powered.

## Hardware facts that matter for code

From the M5Stack docs page, unverified on our kit:

- Servos: two Feetech **SCS0009** serial bus servos on one UART at 1 Mbaud (TX G6, RX G7), IDs 1 (X, pan) and 2 (Y, tilt), with position feedback.
  These are not PWM hobby servos, so ordinary Arduino `Servo` code will not move them.
- Servo power is switched by the IO expander (PY32L020, I2C 0x6F, IO1 = `VM_EN`).
- 12 WS2812C RGB LEDs in two strips of six, driven through the IO expander (IO14).
- IR transmit G5, receive G10.
- Body I2C on G11 (SCL) / G12 (SDA): battery monitor INA226 at 0x41, NFC ST25R3916 at 0x50, three-zone touch Si12T at 0x68.
- The CoreS3 head brings the 2.0-inch touch screen, camera, mics, speaker, IMU, and microSD.

## Path 1: Arduino or PlatformIO (C++)

- Board: the M5Stack board package, board **M5CoreS3**.
- Library: **M5StackChan** from the Library Manager (source: `m5stack/StackChan-BSP`, MIT, updated 2026-10-29).
  It depends on M5Unified, IRremoteESP8266, and M5Unit-NFC, and bundles the Feetech `FTServo_Arduino` driver.
- Examples: Servo (BasicMovement, Dance, HomeCalibration), RGB LED, Touch Sensor, IR NEC, NFC, Battery (INA226), plus the CoreS3 basics (Display, Camera, Mic, Speaker, IMU).
- Servo API from `BasicMovement.ino`: `M5StackChan.begin()`, `M5StackChan.update()` in the loop, `Motion.goHome()`, `Motion.moveX(angle, speed)`.
  Angles are tenths of a degree (X -1280 to 1280, Y 0 to 900); speed is 0 to 1000.
- Upload is USB only in M5Stack's guide.
  For Wi-Fi, add the ESP32 core's standard `ArduinoOTA` to our sketch, flash it once over USB, then upload over the network from the Arduino IDE or with PlatformIO (`upload_protocol = espota`).
  This is standard ESP32 practice, not something M5Stack documents for StackChan; prove it on the kit before relying on it.

## Path 2: Stack-chan community firmware (Moddable, JavaScript)

The original community project (`stack-chan/stack-chan`, Apache-2.0, active as of 2026-11-25) now treats this kit as its standard target, "M5StackChan CoreS3".

- Flash: the [web firmware installer](https://stack-chan.github.io/stack-chan/web/flash/) in Chrome or Edge over USB; no SDK needed.
  This replaces the factory firmware.
- Browser tools: Wi-Fi and preferences over BLE, a MOD Gallery, a Blockly **block editor**, a **face editor**, and a 3D **simulator** that runs MODs without the robot.
- From source: `npm run flash`, `npm run mod -- <manifest>` to install a MOD, `npm run debug` for the xsbug debugger, all over USB.
- Its `m5stackchan` driver enforces the 5 to 85 degree tilt range by default.
- Robot-to-robot and robot-to-browser messages work over ESP-NOW or BLE without the Internet.

## Path 3: ESPHome and Home Assistant (YAML)

- M5Stack publishes `examples/kit/stackchan-bsp.factory.yaml` in `m5stack/esphome-yaml`, with external components for the SCS0009 servos (`scs9009`, `ftservo`), touch, the IO expander, and audio.
  Some components are marked work in progress.
- The config includes `api:` and `ota: platform: esphome`, so after the first USB flash every update goes over Wi-Fi, and Home Assistant gets servos, LEDs, and sensors as entities.
- A separate voice-assistant config exists (`stackchan-voice-assistant.factory.yaml`) with a "Hi StackChan" wake word.

## Path 4: UiFlow2 (MicroPython)

- Flash the StackChan UiFlow2 firmware with M5Burner (it asks for Wi-Fi during the burn).
- The web IDE pushes code over Wi-Fi through M5Stack's cloud, using the access code shown on the device; "Run" tests once and "Download" saves it to the robot.
- The driver is the best-documented servo API: `from hardware.stackchan import StackChan`, `StackChan(i2c=1, uart=1)`, `set_servo_angle(id, deg, time_ms, speed)`, `get_servo_angle(id)`, `set_servo_torque(id, on)`, `set_servo_x_pwm(-100..100)` for continuous spin, `set_servo_zero()`, plus `set_rgb_color`, `get_touch`, battery readings, NFC, and IR.
- Examples include face tracking with the camera (the head follows a face), touch to LEDs, NFC, and IR.
- Unverified: whether the MicroPython REPL is reachable over USB (for example with `mpremote`) without the cloud IDE.

## Path 5: factory firmware from source (ESP-IDF)

- `m5stack/StackChan/firmware`: ESP-IDF **v6.1**, `python3 ./fetch_repos.py`, `idf.py build`, `idf.py flash` over USB.
  A third-party guide says v5.5.4; the upstream README says v6.1, so use v6.1.
- It is built on `xiaozhi-esp32` v2.5.2 (an open-source ESP32 voice-agent firmware) with M5Stack's patches, plus apps for the avatar, dance, ESP-NOW remote, and setup.
- The factory firmware already exposes **MCP tools** to its AI agent (`firmware/main/hal/hal_mcp.cpp`): `self.robot.get_head_angles`, `self.robot.set_head_angles`, `self.robot.set_led_color`, and reminder tools.
  The agent talks to these through a xiaozhi server, which is M5Stack's service by default; xiaozhi servers can be self-hosted (unverified for this firmware).

## Talking to the factory firmware from a computer

Read from the v1.6.2 source on 2026-11-25 (`firmware/main/hal/hal_ble.cpp`, `hal/utils/bleprph/`, `stackchan/json/json_helper.cpp`). The Dance app's live control was tested on our kit from a Windows PC with `bleak` 1.0.1 ([tools/stackchan_ble.py](../tools/stackchan_ble.py)); the factory Wi-Fi setup was not.

- **No app needed to get past setup.**
  On the Welcome screen, **Skip** goes straight to the app launcher.
  **Start** runs a servo test, then shows the app QR codes and waits for the phone over Bluetooth.
- **Wi-Fi setup over Bluetooth, no login.**
  In setup, the robot advertises service `e2e5e5ff-1234-5678-1234-56789abcdef0` and accepts JSON on the config characteristic `e2e5e5e3-...`: `{"cmd":"setWifi","data":{"ssid":"...","password":"..."}}` and `{"cmd":"getWifiStatus"}`.
  The `handshake` command only lets the app check that the robot is genuine (it signs a token with M5Stack's private code); `setWifi` does not need it.
  A Python script with `bleak` can do what the app does here.
- **Live control over Bluetooth in the Dance app, no login.**
  Opening **Dance** starts a Bluetooth server on service `e2e5e5e0-1234-5678-1234-56789abcdef0` with JSON characteristics for motion (`e2e5e5e1-...`), the face (`e2e5e5e2-...`), and the LEDs (`e2e5e5e4-...`), plus the standard battery service.
  Motion example: `{"yawServo":{"angle":300,"speed":400},"pitchServo":{"angle":200,"speed":400}}` (angles in tenths of a degree; `rotate` spins the pan servo; `spring` gives a springy move).
  The face takes `leftEye`, `rightEye`, and `mouth` objects.
  Payloads up to 2 KB; longer ones are split with a 10-byte fragment header.
- **What stays locked:** the StackChan World app's remote control, video, and account features go through M5Stack's servers with a private handshake (`secret_logic`), so a computer cannot use those.
  The AI agent's MCP tools (`self.robot.set_head_angles` and the rest) are called by the xiaozhi server, not from the local network; a LAN MCP server was proposed in PR #127 and is not merged (no authentication).

## Sources

- M5Stack StackChan docs (pin map, servos, M5Burner restore): https://docs.m5stack.com/en/StackChan
- Arduino quick start: https://docs.m5stack.com/en/arduino/stackchan/program
- Arduino library (BSP): https://github.com/m5stack/StackChan-BSP
- UiFlow2 quick start: https://docs.m5stack.com/en/uiflow2/stackchan/program
- UiFlow2 MicroPython driver: https://uiflow-micropython.readthedocs.io/en/latest/controllers/stackchan.html
- Factory firmware, app, and server source: https://github.com/m5stack/StackChan
- Community firmware and browser tools: https://github.com/stack-chan/stack-chan
- ESPHome configs: https://github.com/m5stack/esphome-yaml
- ESPHome docs page: https://docs.m5stack.com/en/homeassistant/kit/stackchan
- M5Burner desktop end of service (third party, Classmethod): https://dev.classmethod.jp/en/articles/web-m5burner/
