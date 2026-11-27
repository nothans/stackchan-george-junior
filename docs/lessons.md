# Lessons

What surprised us while building George Junior on 2026-11-25, so it does not surprise you.

## The kit

- The settings area of the flash (NVS) holds the factory servo calibration, and every robot's is different.
  Ours was about 14 and 21 degrees off the firmware's defaults.
  M5Burner's official image blanks NVS, so flash only the app and assets.
- Keep the tilt servo between 5 and 85 degrees; M5Stack warns its end stops can stall and damage it.
- The robot advertises over Bluetooth as "StackChan" at its Wi-Fi MAC address plus 2.
- With the factory firmware's Dance app open, a computer can drive the head, face, and lights over Bluetooth with no app, pairing, or login.
  Angles are tenths of a degree; colors are `#RRGGBB` strings.
- When the battery is full, the charger flips between charging and not, report after report.
  Never treat a flip as someone plugging it in.
- The touch pads report a press when a finger lands, before the swipe.
  Wait half a second before treating a press as a tap.

## Building the firmware

- On Windows, clone M5Stack's source with LF line endings (`-c core.autocrlf=false`); CRLF breaks the firmware's own fetch script and our patch.
- The firmware's CMake finds source files once, at configure time, so new files are silently left out unless you run `idf.py reconfigure`.
  The build script always does.
- In this LVGL build, line points are integers, so round them.

## The Raspberry Pi

- On a Pi 3 B+, Piper takes 1.4 to 1.7 times as long to render speech as the speech lasts, so render every fixed line ahead and cache it.
- Ours reached 76.8 C rendering back to back.
  Render the long lists slowly, only while nobody is playing.
- Stream speech to the robot at most a second ahead of its speaker.
  Send it all at once and every command after a long sound waits behind it, including "stop".

## Listening and talking

- The robot hears itself.
  Ignore its microphone from `speech_start` until half a second after `speech_done`.
- Vosk with a phrase list returns only listed words, which keeps it fast on a Pi, but it cuts questions at short pauses.
  Join what was heard in the last couple of seconds.
- Vosk's small model warns about every listed word it does not know ("cheerlights", "wakey") each time it starts, and can never hear them.
  Use words it knows: "cheer lights".
- Piper reads "10:00" as "ten zero zero".
  Write times the way people say them.
- Raising a voice's pitch by speeding it up moves the formants too.
  George's verdict on the result: "something that came out of my nightmares."
  Pick a naturally bright speaker instead.

## Windows

- Audio and speech-recognition libraries can switch Python's main thread into COM's GUI mode, and then `bleak` refuses to scan for Bluetooth.
  Run Bluetooth on its own thread.
- Reconnecting over Bluetooth right after a disconnect can fail ("The operation was canceled by the user"); a moment later it works.
  Keep one connection open for long-running commands.

## Working with a nine-year-old

- Let him say what it should do.
  Getting bored, falling asleep, purring, the love meter, and the Love Party were all George's ideas.
- Log what the robot heard.
  Kids don't talk in phrase lists, and the log is how you find out what they actually said.
