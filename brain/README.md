# Brain

`stackchan_brain.py` runs on a Raspberry Pi as the `stackchan-brain` service: it listens to the robot's microphone with Vosk, picks a reaction, and speaks with Piper.

```bash
uv run --script test_brain.py     # the tests, on any machine
bash deploy.sh                    # copy to the Pi, install the service, restart it
```

Settings go in `brain.local.toml` next to `brain.toml`.
Everything else: [docs/brain.md](../docs/brain.md).
