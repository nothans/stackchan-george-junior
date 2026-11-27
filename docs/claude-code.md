# Building it with Claude Code

Everything in this repo was written by [Claude Code](https://claude.com/claude-code), Anthropic's coding agent, running in a terminal on my Windows PC.
George and I ran the robot and said what we wanted.
Claude Code did the research, wrote the firmware patch and the brain, built and flashed the firmware, deployed the brain to the Pi, and watched the Pi's log while George played.

This page describes that loop so you can run it on your own robot.

## The setup

- Claude Code in a terminal, started in the folder that holds this code.
- The robot on a USB cable, for backing up and flashing with `esptool` (run through `uv`, so nothing was installed globally).
- Docker, for building the firmware in Espressif's `espressif/idf:v6.1` image.
- SSH key access to the Raspberry Pi.
  With a key and `-o BatchMode=yes`, the agent can run `ssh` and `scp` without a password prompt, and a missing key fails at once instead of hanging.
- A deploy script ([brain/deploy.sh](../brain/deploy.sh)) that copies the brain, installs the service, and restarts it in one command.

The Wi-Fi password never went through the agent.
[tools/setup_wifi.py](../tools/setup_wifi.py) asks for it with a hidden prompt, sends it once over Bluetooth, and the robot stores it.

## The loop

1. George asks for something: "Can it get bored?", "Can it purr when I pet it?"
2. Claude Code writes it, runs the tests, and runs `deploy.sh`.
3. A background watch on the Pi's log shows what the robot hears, decides, and says, line by line, as it happens.
4. George tries it, and I say what I saw: "it worked", "the music played fine", "it cut off".
5. The log shows what the brain thought happened, and the two together point at the fix.

The service started 24 times between 21:09 and 22:20 that evening, almost every one a new version going out.
The [log from that evening](first-evening-log.txt) is in this repo.

## Watching the log

Claude Code has a Monitor tool: it runs a command in the background, and each line the command prints arrives in the session as an event the agent reacts to.
This was the watch on the Pi, run from the PC:

```bash
ssh -o BatchMode=yes -o ServerAliveInterval=30 pi@raspberrypi.local \
  'journalctl -fu stackchan-brain -o cat -n 0' 2>&1 \
  | grep -vE --line-buffered "rendered \(" \
  | grep -E --line-buffered "robot connected|disconnected|heard|say \(|idle:|noise woke|ignoring|Traceback|Error|rror"
```

- `journalctl -fu stackchan-brain -o cat -n 0` follows the service's output from now on, with no journal prefixes.
- `ServerAliveInterval=30` keeps the SSH session open through quiet stretches.
- `--line-buffered` makes `grep` pass each line on at once instead of in blocks.
- The first `grep` drops the background rendering noise; the second keeps what matters.
  The filter grew with the features: `event:`, `battery`, `touch`, and `engagement` came in when the touch pads and the love meter did.

The watch shows what is happening now.
For what already happened, the agent read a window of the log after a deploy or a surprise:

```bash
ssh pi@raspberrypi.local 'journalctl -u stackchan-brain --since "-60s" -o cat | tail -8'
ssh pi@raspberrypi.local 'journalctl -u stackchan-brain --since "21:57:25" --until "21:59:05" -o cat'
ssh pi@raspberrypi.local 'vcgencmd measure_temp; uptime'
```

The watch only works because the brain logs one line per decision: what it heard and which reaction that became, every line it said and in which voice, and every time it chose to ignore something and why.
A log like that lets an agent follow a play session without seeing the room.

## What the log caught

Each of these came from a line in the log, or from a line that should have been there and wasn't.

- **Questions cut in half.** Vosk ends a phrase at every short pause, so George's questions arrived in pieces: "are you", then "you".
  The brain now joins everything it heard in the last 2.5 seconds before matching, and logs both: `heard "weather" (with the last few: "night weather") -> q-weather`.
- **"Ten zero zero."** `22:00:37 say (cute, live): It's 10:00.` George heard "ten zero zero".
  Times are now written the way people say them: `22:03:37 say (cute, live): It's 10 oh 3.`
- **Good night on waking up.** At night it woke with `I'm awake! Good night, George!`.
  It asks `Is it morning yet?` now.
- **A sleepy line on waking.** `22:00:25 say (cute): Mmm, nap time...` came out of the wake-up, because waking and falling asleep shared a pool of yawns.
  Waking has its own lines now.
- **The Love Party that stopped.** The log showed `engagement 80 -> 100` and `I'm full of love!`, then `battery 100% charging` and no "That was epic!".
  Reading that window showed two causes:
  - At a full battery the charger flips between charging and not, and each flip started a thank-you.
  - The party's 15 seconds of audio had been sent at once, so everything after it waited.

  Audio now goes out at most a second ahead of the speaker, and only a real plug-in below 95% gets a thank-you.
  The next party ran to `Best party ever!` with a charger flip in the middle.
- **Repeats that cancelled the answer.** Three "what time is it" in a row restarted the answer three times.
  A repeat is now ignored while the answer is still going, as it did with the time that night: `already doing q-time; ignoring the repeat`.
- **A press before every pet.** The touch pads report `touch: press` and then `touch: swipe_forward` in the same second, so every pet started with a "Boop!".
  A press now waits half a second for a swipe.
- **A missing settings file.** `weather lookup failed: [Errno 2] No such file or directory: '/home/[user]/stackchan/brain.toml'`: the deploy script did not copy it yet.
- **Words the model does not know.** Vosk printed `Ignoring word missing in vocabulary: 'cheerlights'` every time it started listening.
  It hears "cheer lights" as two words, so that is what the brain listens for; `stackchan_brain.py --check` lists any others.
- **A hot Pi.** `vcgencmd` read 76.8 C while the Pi 3 B+ rendered speech back to back.
  The 720 clock times and 101 battery levels now render one at a time, 20 seconds apart, and only while nobody is playing.

## From the log to the tests

After the evening, the whole log came off the Pi, and every phrase Vosk heard (96 different ones) went into [brain/test_brain.py](../brain/test_brain.py) with the reaction it should start, or none.
The first run caught a regression: "junior time" had become the robot's name instead of a question about the time.
The tests need no robot, Pi, Vosk, or Piper:

```bash
uv run --script brain/test_brain.py
```

## Doing this yourself

- Give the agent a deploy command it can run without you, and SSH key access to the Pi.
- Log one line per decision, in words, with a timestamp.
- Watch the log with a filter while someone plays, and have that person say what they saw.
- Turn what the robot actually heard into tests, so one fix cannot quietly break another.
- Keep secrets out of the agent's way: a person types the Wi-Fi password.
