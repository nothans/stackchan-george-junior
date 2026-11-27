# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "bleak==1.0.1",
#   "faster-whisper==1.1.1",
#   "numpy==2.2.6",
#   "requests==2.32.3",
#   "sounddevice==0.5.1",
# ]
# ///
"""Say a sticker's name and StackChan makes that face.

George holds up a sticker from the sheet, says its name ("angry!", "in love!", "ha ha!"),
and StackChan answers with the face, the light color, and the head move.

Open the Dance app on the robot first, then:

    uv run sticker_voice.py
    uv run sticker_voice.py --test-file angry.wav   # run one recording through, no robot needed

Speech is recognized on this computer with Whisper; no audio leaves the house.
"""
import argparse
import asyncio
import queue
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

sys.path.insert(0, str(Path(__file__).parent))
from stackchan_ble import (  # noqa: E402
    AVATAR, HAPPY, MOTION, RGB, STICKERS, cheerlights_color, eyes, face, find, lights, motion, send, show_sticker,
)

from bleak import BleakClient  # noqa: E402

RATE = 16000
BLOCK = 0.05  # seconds per audio block

# What a nine-year-old might say for each sticker. Checked in order of where they appear in the sentence.
WORDS = {
    "angry": ["angry", "mad", "grumpy", "devil", "fire", "grr"],
    "steaming": ["steaming", "steamin", "steam", "steamy", "stephen", "steven", "kettle", "hot", "teapot", "tea"],
    "bored": ["bored", "boring", "sleepy", "tired", "sleep"],
    "happy": ["happy", "smile", "sparkle", "sparkles", "sparkly"],
    "sideways": ["sideways", "side", "look away", "looking away", "shy"],
    "in-love": ["in love", "love", "heart", "hearts"],
    "laughing": ["laughing", "laugh", "ha ha", "haha", "funny", "lol"],
    "excited": ["excited", "exciting", "yay", "woohoo", "wow"],
    "neutral": ["neutral", "normal", "regular", "plain", "hello", "hi"],
    "alive": ["alive", "frankenstein"],
    "cheerlights": ["cheerlights", "cheer lights", "cheer light", "cheerlight", "cheer lite"],
}
PROMPT = "Stickers: angry, steaming, bored, happy, sideways, in love, laughing, ha ha, excited, neutral. CheerLights."


async def show_cheerlights(client):
    """Glow the current CheerLights color, with a happy nod."""
    try:
        name, color = await asyncio.to_thread(cheerlights_color)
    except OSError as error:
        print(f"CheerLights fetch failed: {error}")
        await send(client, AVATAR, PUZZLED)
        return
    print(f"-- CheerLights is {name} ({color})")
    await send(client, AVATAR, face(eyes(**HAPPY), mouth_open=50, decorators=["sparkle"]))
    await send(client, RGB, lights(color, seconds=1.0))
    for pitch in (45, 25, 35):
        await send(client, MOTION, motion(0, pitch, 500))
        await asyncio.sleep(0.4)

PUZZLED = face(eyes(weight=75, rotation=0, x=40), mouth_open=10, mouth_rotation=80)  # the firmware's "doubt" eyes


def match(text):
    """Return the sticker named earliest in the text, or None."""
    words = " " + re.sub(r"[^a-z ]+", " ", text.lower()) + " "
    best = None
    # A giggle is a laugh: "hehehe", "ha ha ha", "hee hee", "heh heh", "hahaha" in any length
    # Either one word made of two or more "ha"/"he"/"heh" parts, or two such words in a row
    giggle = re.search(r"\b(?:h[aei]+h?){2,}\b|\bh[aei]+h?\s+h[aei]+h?\b", words)
    if giggle:
        best = (giggle.start(), "laughing")
    for sticker, names in WORDS.items():
        for name in names:
            spot = words.find(f" {name} ")
            if spot >= 0 and (best is None or spot < best[0]):
                best = (spot, sticker)
    return best[1] if best else None


class Listener:
    """Cut the microphone stream into utterances by loudness, then transcribe each one."""

    def __init__(self, model, device=None):
        self.model = model
        self.device = device
        self.blocks = queue.Queue()

    def _callback(self, data, frames, when, status):
        self.blocks.put(data[:, 0].copy())

    def calibrate(self, stream_seconds=1.5):
        levels = []
        end = time.perf_counter() + stream_seconds
        while time.perf_counter() < end:
            levels.append(float(np.sqrt(np.mean(self.blocks.get() ** 2))))
        noise = float(np.median(levels))
        self.threshold = max(noise * 4, 0.01)
        print(f"room noise {noise:.4f}, speech threshold {self.threshold:.4f}")

    def utterances(self):
        """Yield one numpy array per thing said: starts when it gets loud, ends after 0.7 s of quiet."""
        speech, quiet, pre = [], 0.0, []
        while True:
            block = self.blocks.get()
            loud = np.sqrt(np.mean(block ** 2)) > self.threshold
            if not speech:
                pre = (pre + [block])[-6:]  # keep 0.3 s before the start so the first sound is not clipped
                if loud:
                    speech = pre[:]
                    quiet = 0.0
                continue
            speech.append(block)
            quiet = 0.0 if loud else quiet + BLOCK
            if quiet >= 0.7 or len(speech) * BLOCK >= 5.0:
                audio = np.concatenate(speech)
                speech, pre = [], []
                if len(audio) / RATE >= 0.4:
                    yield audio

    def transcribe(self, audio):
        segments, _ = self.model.transcribe(
            audio, language="en", beam_size=5, initial_prompt=PROMPT, condition_on_previous_text=False
        )
        return " ".join(s.text for s in segments).strip()


def load_model(name):
    print(f"loading Whisper {name} (first run downloads it)...")
    return WhisperModel(name, device="cpu", compute_type="int8")


def read_wav(path):
    import wave

    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            raise SystemExit("test file must be 16-bit PCM")
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        if w.getnchannels() > 1:
            audio = audio.reshape(-1, w.getnchannels()).mean(axis=1)
        rate = w.getframerate()
    if rate != RATE:
        audio = np.interp(np.arange(0, len(audio), rate / RATE), np.arange(len(audio)), audio).astype(np.float32)
    return audio


async def robot(args, commands, ready, failed):
    """Own the Bluetooth link: wait for sticker names on the queue and act them out.

    Runs on its own thread. On Windows, the audio and Whisper libraries put the main thread in
    COM's single-threaded (GUI) mode, where bleak cannot scan ("Thread is configured for Windows GUI");
    a fresh thread has no COM state, so bleak works there. Reconnects if the link drops."""
    try:
        device = await find(args.timeout)
    except BaseException as error:  # noqa: BLE001 - report any failure to the main thread
        failed.append(error)
        ready.set()
        return
    print(f"found StackChan at {device.address}")
    while True:
        try:
            async with BleakClient(device) as client:
                await show_sticker(client, "neutral")
                ready.set()
                while client.is_connected:
                    command = await asyncio.to_thread(commands.get)
                    if command == "puzzled":
                        await send(client, AVATAR, PUZZLED)
                    elif command == "cheerlights":
                        await show_cheerlights(client)
                    else:
                        await show_sticker(client, command)
        except OSError as error:
            print(f"Bluetooth link lost ({error}); reconnecting in 5 s")
            await asyncio.sleep(5)


def run(args):
    listener = Listener(load_model(args.model), args.device)

    commands, ready, failed = queue.Queue(), threading.Event(), []
    threading.Thread(target=lambda: asyncio.run(robot(args, commands, ready, failed)), daemon=True).start()
    if not ready.wait(args.timeout + 30) or failed:
        raise SystemExit(f"Could not reach StackChan: {failed[0] if failed else 'timed out'}")

    with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=int(RATE * BLOCK),
                        device=args.device, callback=listener._callback):
        print("calibrating, stay quiet for a moment...")
        listener.calibrate()
        print("listening: hold up a sticker and say its name (Ctrl+C to stop)")
        for audio in listener.utterances():
            text = listener.transcribe(audio)
            sticker = match(text)
            print(f'heard "{text}" -> {sticker or "?"}')
            if sticker:
                commands.put(sticker)
            elif text:
                commands.put("puzzled")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default="base.en", help="Whisper model: tiny.en, base.en, small.en")
    parser.add_argument("--device", type=int, help="microphone index (default: the system default)")
    parser.add_argument("--timeout", type=float, default=10.0, help="seconds to scan for the robot")
    parser.add_argument("--test-file", type=Path, help="transcribe and match one WAV file, then exit")
    args = parser.parse_args()

    if args.test_file:
        listener = Listener(load_model(args.model))
        text = listener.transcribe(read_wav(args.test_file))
        print(f'heard "{text}" -> {match(text) or "?"}')
        return
    for sticker in STICKERS:
        assert sticker in WORDS, sticker
    run(args)


if __name__ == "__main__":
    main()
