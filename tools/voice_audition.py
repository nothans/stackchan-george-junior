# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "numpy==2.2.6",
#   "piper-tts==1.3.0",
#   "soxr==0.5.0",
#   "sounddevice==0.5.1",
# ]
# ///
"""Audition StackChan voices on the PC: the same line in several Piper speakers, with the cute settings.

    uv run voice_audition.py                       # ten random speakers say the test line
    uv run voice_audition.py --speakers 20 41 118  # these speakers
    uv run voice_audition.py --pitch 1.4 --speed 1.15 --speakers 41
    uv run voice_audition.py --save audition       # also keep the WAV files

Pick a speaker, then put its number (and any pitch or speed change) in brain/voice.toml and run
brain/deploy.sh. The voice model is downloaded once (about 80 MB) to ~/.cache/stackchan/voices, or to
the folder in the STACKCHAN_VOICES environment variable.

Pitch above 1.0 speeds the voice up, which moves its formants too: speaker 20 at 1.3 was "something
that came out of my nightmares". George picked from natural voices at 1.0.
"""
import argparse
import os
import random
import sys
import urllib.request
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd
import soxr
from piper import PiperVoice, SynthesisConfig

MODEL = "en_US-libritts_r-medium"
BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/libritts_r/medium"
VOICES = Path(os.environ.get("STACKCHAN_VOICES", Path.home() / ".cache" / "stackchan" / "voices"))
RATE = 24000


def model_path():
    VOICES.mkdir(parents=True, exist_ok=True)
    onnx = VOICES / f"{MODEL}.onnx"
    for path in (onnx, onnx.with_suffix(".onnx.json")):
        if not path.exists():
            print(f"downloading {path.name}...")
            urllib.request.urlretrieve(f"{BASE}/{path.name}", path)
    return onnx


def render(voice, text, speaker, pitch, speed):
    syn = SynthesisConfig(speaker_id=speaker, length_scale=pitch / speed)
    audio = np.frombuffer(b"".join(c.audio_int16_bytes for c in voice.synthesize(text, syn)), dtype=np.int16)
    x = soxr.resample(audio.astype(np.float32) / 32768.0, voice.config.sample_rate * pitch, RATE)
    return (x / (np.max(np.abs(x)) or 1) * 0.9).astype(np.float32)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--text", default="Hi George! I'm StackChan. Yay, I'm so happy!")
    parser.add_argument("--speakers", type=int, nargs="*")
    parser.add_argument("--pitch", type=float, default=1.0)
    parser.add_argument("--speed", type=float, default=1.05)
    parser.add_argument("--save", type=Path, help="folder to keep the WAV files in")
    args = parser.parse_args()

    voice = PiperVoice.load(str(model_path()))
    speakers = args.speakers or random.sample(range(voice.config.num_speakers), 10)
    for speaker in speakers:
        audio = render(voice, args.text, speaker, args.pitch, args.speed)
        print(f"speaker {speaker}")
        sys.stdout.flush()
        if args.save:
            args.save.mkdir(parents=True, exist_ok=True)
            with wave.open(str(args.save / f"speaker-{speaker}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes((audio * 32767).astype(np.int16).tobytes())
        sd.play(audio, RATE)
        sd.wait()


if __name__ == "__main__":
    main()
