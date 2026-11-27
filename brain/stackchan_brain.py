# /// script
# requires-python = ">=3.11,<3.12"
# dependencies = [
#   "numpy==1.26.4",
#   "piper-tts==1.3.0",
#   "soxr==0.5.0",
#   "vosk==0.3.45",
# ]
# ///
"""StackChan's brain, on the Raspberry Pi.

The robot (our firmware) connects here over Wi-Fi, streams its microphone, and does what it is told:
faces, head moves, lights, and speech played on its own speaker. Everything runs on the Pi; nothing
leaves the house except two lookups, the CheerLights color and the weather.

Settings: brain.toml, then brain.local.toml next to it (your house's values, never published) on top.

    uv run stackchan_brain.py                     # serve the robot (the systemd service runs this)
    uv run stackchan_brain.py --render            # render every phrase into the cache, then exit
    uv run stackchan_brain.py --wav out.wav --voice robot "Systems online."   # try a voice

Protocol (see firmware/src/app_home/pi_link.h): 4-byte header, type then 24-bit big-endian length.
  to robot:   'J' control JSON, 'A' speech PCM (16-bit mono 24 kHz), 'S' stop speech
  from robot: 'H' hello JSON, 'M' microphone PCM (16-bit mono 24 kHz), 'E' event JSON
"""
import argparse
import asyncio
import hashlib
import json
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import tomllib
import urllib.request
import wave
from pathlib import Path

import numpy as np
import soxr

HOME = Path.home() / "stackchan"
VOICES = HOME / "voices"
CACHE = HOME / "cache"
VOICE_CONFIG = Path(__file__).with_name("voice.toml")
BRAIN_CONFIG = Path(__file__).with_name("brain.toml")
LOCAL_CONFIG = Path(__file__).with_name("brain.local.toml")


def merged(base, top):
    out = dict(base)
    for key, value in top.items():
        out[key] = merged(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def settings():
    """brain.toml with brain.local.toml on top. STACKCHAN_BRAIN_CONFIG names one file to use instead (tests)."""
    only = os.environ.get("STACKCHAN_BRAIN_CONFIG")
    if only:
        return tomllib.loads(Path(only).read_text(encoding="utf-8"))
    out = tomllib.loads(BRAIN_CONFIG.read_text(encoding="utf-8"))
    if LOCAL_CONFIG.exists():
        out = merged(out, tomllib.loads(LOCAL_CONFIG.read_text(encoding="utf-8")))
    return out


SETTINGS = settings()
NAMES = {key: str(value) for key, value in SETTINGS["names"].items() if isinstance(value, str)}
TV_URL = SETTINGS.get("cable82", {}).get("url", "")  # "" leaves JARVIS and the TV out
VOSK_MODEL = Path(SETTINGS.get("listen", {}).get("vosk_model", "~/stackchan/vosk-model-small-en-us-0.15")).expanduser()
PORT = int(SETTINGS.get("listen", {}).get("port", 8737))
RATE = 24000  # the robot's speaker and microphone rate
CHEERLIGHTS_URL = "https://api.thingspeak.com/channels/1417/feeds/last.json"
LAST_ACTIVITY = [0.0]  # monotonic time of the last reaction; background rendering waits for quiet


def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)


# ------------------------------------------------------------------ faces

def eyes(weight=100, rotation=0, x=0, y=0, size=0):
    """Both eyes: weight = how open (0-100), rotation in tenths of a degree (mirrored for the right
    eye), x/y look direction (-100..100), size -100..100."""
    left = {"weight": weight, "rotation": rotation, "x": x, "y": y, "size": size}
    return {"leftEye": left, "rightEye": {**left, "rotation": -rotation}}


def face(eye, mouth_open=0, mouth_rotation=0, mouth_x=0, decorators=(), speech=None, mouth_visible=True):
    """mouth_visible=False hides the mouth, for the "smile" or "wave" decorations that take its place."""
    out = {**eye, "mouth": {"weight": mouth_open, "rotation": mouth_rotation, "x": mouth_x, "y": 0,
                            "visible": mouth_visible},
           "decorators": list(decorators)}
    if speech is not None:
        out["speech"] = speech
    return out


OPEN = dict(weight=100, rotation=0)
HAPPY = dict(weight=72, rotation=1550)
ANGRY = dict(weight=70, rotation=450)
SLEEPY = dict(weight=35, rotation=-50)


# ------------------------------------------------------------------ voice

class Voice:
    """Renders phrases with Piper in two styles (cute, robot) and caches them as 24 kHz WAV files."""

    def __init__(self, config_path=VOICE_CONFIG):
        self.config = tomllib.loads(config_path.read_text())
        self._piper = None
        self._lock = threading.Lock()
        CACHE.mkdir(parents=True, exist_ok=True)

    def _model(self):
        if self._piper is None:
            from piper import PiperVoice
            self._piper = PiperVoice.load(str(VOICES / f"{self.config['model']}.onnx"))
        return self._piper

    def _path(self, text, style):
        settings = json.dumps({"model": self.config["model"], **self.config[style]}, sort_keys=True)
        digest = hashlib.sha1(f"{settings}|{text}".encode()).hexdigest()[:16]
        return CACHE / f"{style}-{digest}.wav"

    def cached(self, text, style):
        return self._path(text, style).exists()

    def get(self, text, style="cute"):
        """16-bit mono PCM at 24 kHz, from the cache or rendered now (slower than real time on a Pi 3)."""
        path = self._path(text, style)
        if not path.exists():
            with self._lock:
                if not path.exists():
                    self._write(path, self.render(text, style))
        with wave.open(str(path)) as w:
            return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)

    def render(self, text, style):
        v = self.config[style]
        if v.get("engine") == "espeak-ng":
            return self._render_espeak(text, v)
        from piper import SynthesisConfig

        piper = self._model()
        pitch, speed = float(v.get("pitch", 1.0)), float(v.get("speed", 1.0))
        # Raise the pitch by rendering slower (longer by `pitch`) and then playing it back faster
        syn = SynthesisConfig(
            speaker_id=int(v.get("speaker", 0)),
            length_scale=pitch / speed,
            noise_scale=float(v.get("expressiveness", 0.667)),
            noise_w_scale=float(v.get("rhythm_variation", 0.8)),
        )
        audio = np.frombuffer(b"".join(c.audio_int16_bytes for c in piper.synthesize(text, syn)), dtype=np.int16)
        x = audio.astype(np.float32) / 32768.0
        x = soxr.resample(x, piper.config.sample_rate * pitch, RATE)

        ring = float(v.get("ring_hz", 0))
        if ring > 0:  # ring modulation, the classic metallic robot sound; keep some dry signal so words stay clear
            t = np.arange(len(x)) / RATE
            x = 0.35 * x + 0.65 * x * np.sin(2 * np.pi * ring * t)
        bits = int(v.get("crush_bits", 16))
        if bits < 16:
            levels = 2 ** (bits - 1)
            x = np.round(x * levels) / levels

        peak = float(np.max(np.abs(x))) or 1.0
        x = x / peak * float(v.get("volume", 0.9))
        pad = np.zeros(int(0.08 * RATE), dtype=np.float32)  # a breath of silence so the start is not clipped
        x = np.concatenate([pad, x, pad])
        return (np.clip(x, -1, 1) * 32767).astype(np.int16)

    @staticmethod
    def _render_espeak(text, v):
        """The same voice as JARVIS on CABLE 82: espeak-ng with its voice, speed, and pitch."""
        args = ["espeak-ng", "-v", str(v.get("espeak_voice", "en-us+m3")), "-s", str(v.get("speed", 150)),
                "-p", str(v.get("pitch", 38)), "--stdout", text]
        wav = subprocess.run(args, capture_output=True, timeout=20, check=True).stdout
        import io
        with wave.open(io.BytesIO(wav)) as w:
            rate = w.getframerate()
            audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        x = soxr.resample(audio.astype(np.float32) / 32768.0, rate, RATE)
        peak = float(np.max(np.abs(x))) or 1.0
        x = x / peak * float(v.get("volume", 0.9))
        pad = np.zeros(int(0.08 * RATE), dtype=np.float32)
        return (np.clip(np.concatenate([pad, x, pad]), -1, 1) * 32767).astype(np.int16)

    @staticmethod
    def _write(path, pcm):
        tmp = path.with_suffix(".tmp")
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm.tobytes())
        tmp.replace(path)


# ------------------------------------------------------------------ the robot

class Robot:
    """One connected StackChan."""

    def __init__(self, reader, writer, voice):
        self.reader, self.writer, self.voice = reader, writer, voice
        self.speaking_until = 0.0  # monotonic time until which the microphone is ignored (its own voice)
        self.playing = False       # the robot says its speaker is playing (speech_start .. speech_done)
        self.asleep = False
        self.mood = "neutral"      # the last sticker reaction, for "how are you?"
        self.battery = None        # (level 0-100, charging) from the robot's battery reports
        self.low_warned = False
        self.engagement = 0        # 0-100: positive moments fill it; full means a dance party

    def muted(self):
        """True while StackChan is talking, or just finished, so it never answers its own voice."""
        return self.playing or time.monotonic() < self.speaking_until

    def on_event(self, event):
        if event == "speech_start":
            self.playing = True
            self.playing_since = time.monotonic()
        elif event == "speech_done":
            self.playing = False
            self.speaking_until = max(self.speaking_until, time.monotonic() + 0.5)
            took = time.monotonic() - getattr(self, "playing_since", time.monotonic())
            sent = getattr(self, "audio_sent", 0.0)
            if sent > 3 and took > sent * 1.15 + 0.5:  # the speaker fell behind real time
                log(f"playback slow: {sent:.1f}s of audio took {took:.1f}s on the robot")
            self.audio_sent = 0.0

    async def frame(self, kind, payload):
        n = len(payload)
        self.writer.write(bytes([ord(kind), (n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF]) + payload)
        await self.writer.drain()

    async def send(self, avatar=None, motion=None, rgb=None):
        msg = {k: v for k, v in (("avatar", avatar), ("motion", motion), ("rgb", rgb)) if v is not None}
        await self.frame("J", json.dumps(msg, separators=(",", ":")).encode())

    async def face(self, f):
        await self.send(avatar=f)

    async def lights(self, color, seconds=0.3):
        await self.send(rgb={"leftRgbColor": color, "rightRgbColor": color,
                             "leftRgbDuration": seconds, "rightRgbDuration": seconds})

    async def move(self, yaw=None, pitch=None, speed=400):
        """Degrees; tilt kept within 5..85 as M5Stack recommends."""
        m = {}
        if yaw is not None:
            m["yawServo"] = {"angle": round(max(-128, min(128, yaw)) * 10), "speed": speed}
        if pitch is not None:
            m["pitchServo"] = {"angle": round(max(5, min(85, pitch)) * 10), "speed": speed}
        await self.send(motion=m)

    async def say(self, text, style="cute", wait=True):
        """Lines may name people: "Hi {kid}!" (the names are in brain.toml)."""
        text = random.choice(VARIANTS.get(text, [text])).format_map(NAMES)
        pcm = await asyncio.to_thread(self.voice.get, text, style)
        log(f"say ({style}): {text}")
        await self.play(pcm, wait)

    async def play(self, pcm, wait=True):
        """Send 16-bit mono 24 kHz audio to the robot's speaker; the microphone is ignored meanwhile."""
        seconds = len(pcm) / RATE
        self.audio_sent = getattr(self, "audio_sent", 0.0) + seconds
        start = time.monotonic()
        self.speaking_until = start + seconds + 0.6
        data = pcm.tobytes()
        step = RATE // 5 * 2  # 200 ms per frame
        lead = 1.0  # stay at most a second ahead of the speaker, so a stop or a new reaction lands at once
        for n, i in enumerate(range(0, len(data), step)):
            ahead = start + n * 0.2 - lead - time.monotonic()
            if ahead > 0:
                await asyncio.sleep(ahead)
            await self.frame("A", data[i:i + step])
        if wait:
            await asyncio.sleep(max(0.0, start + seconds - time.monotonic()))

    async def stop_speaking(self):
        await self.frame("S", b"")
        self.speaking_until = time.monotonic() + 0.3


# ------------------------------------------------------------------ reactions

async def neutral(bot):
    await bot.face(face(eyes(**OPEN)))
    await bot.lights("#e8e8e0")
    await bot.move(0, 30, 300)
    await bot.say("Hi {kid}!")


async def angry(bot):
    await bot.face(face(eyes(**ANGRY), mouth_open=5, decorators=["angry"]))
    await bot.lights("#e02010")
    await bot.move(0, 15, 700)
    talk = asyncio.create_task(bot.say("Grrr! I'm so mad!"))
    for yaw in (-12, 12, -12, 0):
        await bot.move(yaw, 15, 900)
        await asyncio.sleep(0.25)
    await talk


async def steaming(bot):
    await bot.face(face(eyes(weight=55, rotation=300, size=-30), mouth_open=30, decorators=["steam"]))
    await bot.lights("#ff6a00")
    talk = asyncio.create_task(bot.say("Hmph! I'm steaming!"))
    for pitch in (40, 25, 40, 25, 30):
        await bot.move(0, pitch, 900)
        await asyncio.sleep(0.2)
    await talk


async def bored(bot):
    await bot.face(face(eyes(**SLEEPY, y=40), mouth_rotation=-60, decorators=["sweat"]))
    await bot.lights("#4060a0")
    await bot.move(15, 10, 150)
    await bot.say("So... boring...")


async def happy(bot):
    await bot.face(face(eyes(**HAPPY), mouth_visible=False, decorators=["sparkle", "smile"]))
    await bot.lights("#ffd000")
    talk = asyncio.create_task(bot.say("Yay! I'm so happy!"))
    for pitch in (45, 30):
        await bot.move(0, pitch, 500)
        await asyncio.sleep(0.4)
    await talk


async def sideways(bot):
    await bot.face(face(eyes(**OPEN, x=100, y=-20), mouth_x=40, decorators=["shy"]))
    await bot.lights("#00a0a0")
    await bot.move(-30, 35, 300)
    await bot.say("Who, me?")


async def in_love(bot):
    await bot.face(face(eyes(**HAPPY, size=40), mouth_open=40,
                        decorators=["heart", {"type": "heart", "x": -112, "y": -66}]))
    await bot.lights("#ff3c8c")
    talk = asyncio.create_task(bot.say("Aww, I love you!"))
    for yaw in (10, -10, 0):
        await bot.move(yaw, 40, 200)
        await asyncio.sleep(0.6)
    await talk


async def laughing(bot):
    await bot.face(face(eyes(**HAPPY), mouth_open=100, decorators=["haha"]))
    await bot.lights("#ffa000")
    talk = asyncio.create_task(bot.say("Ha ha ha ha!"))
    for pitch in (45, 30, 45, 30, 45, 35):
        await bot.move(0, pitch, 900)
        await asyncio.sleep(0.15)
    await talk


async def excited(bot):
    await bot.face(face(eyes(**OPEN, size=100), mouth_open=70, decorators=["sparkle"]))
    await bot.lights("#30c030")
    talk = asyncio.create_task(bot.say("Woo hoo!"))
    for yaw in (-15, 15, -15, 15, 0):
        await bot.move(yaw, 45, 900)
        await asyncio.sleep(0.2)
    await talk


async def its_alive(bot):
    """Frankenstein: dead, lightning, a robot boot-up, a jolt, looking around, then alive."""
    await bot.face(face(eyes(weight=0), decorators=[]))
    await bot.lights("#000000", 0.2)
    await bot.move(0, 5, 300)
    await asyncio.sleep(1.0)
    await bot.face(face(eyes(weight=0), decorators=["bolt"]))
    talk = asyncio.create_task(bot.say("Power surge. Systems online.", "robot"))
    for flash in ("#ffffff", "#000000", "#ffffff", "#202020", "#ffffff", "#000000"):
        await bot.lights(flash, 0.05)
        await asyncio.sleep(0.12)
    await talk
    await bot.move(0, 60, 1000)
    await bot.face(face(eyes(weight=100, size=100), mouth_open=100, decorators=["bolt"]))
    await bot.lights("#c8ff40", 0.1)
    await asyncio.sleep(0.8)
    await bot.face(face(eyes(weight=100, size=40, x=-100), mouth_open=50))
    await bot.move(35, 40, 200)
    await asyncio.sleep(1.3)
    await bot.face(face(eyes(weight=100, size=40, x=100), mouth_open=50))
    await bot.move(-35, 40, 200)
    await asyncio.sleep(1.4)
    await bot.face(face(eyes(**HAPPY), mouth_open=80, decorators=[
        "sparkle", {"type": "text", "text": "IT'S ALIVE!", "x": 0, "y": -92, "color": "#c8ff40"}]))
    await bot.lights("#30c030", 0.5)
    talk = asyncio.create_task(bot.say("It's alive! It's alive!"))
    for pitch in (50, 30, 50, 35):
        await bot.move(0, pitch, 700)
        await asyncio.sleep(0.3)
    await talk


CHEERLIGHTS_SPOKEN = {"oldlace": "warm white", "warmwhite": "warm white"}
COLOR_NAMES = ("red", "green", "blue", "cyan", "white", "warm white", "purple", "magenta", "yellow", "orange", "pink")


async def cheerlights(bot):
    try:
        name, color = await asyncio.to_thread(cheerlights_color)
    except OSError as error:
        log(f"CheerLights lookup failed: {error}")
        await bot.say("I can't reach CheerLights.", "robot")
        return
    log(f"CheerLights is {name} ({color})")
    await bot.face(face(eyes(**HAPPY), mouth_open=50, decorators=[{"type": "stringlights", "color": color}]))
    await bot.lights(color, 1.0)
    talk = asyncio.create_task(bot.say(f"CheerLights is {CHEERLIGHTS_SPOKEN.get(name, name)}.", "robot"))
    for pitch in (45, 25, 35):
        await bot.move(0, pitch, 500)
        await asyncio.sleep(0.4)
    await talk


async def goodnight(bot):
    await bot.face(face(eyes(**SLEEPY), mouth_open=20))
    await bot.say("Good night!")
    await bot.move(0, 8, 120)
    for weight in (25, 12, 0):
        await bot.face(face(eyes(weight=weight, rotation=-50), decorators=[]))
        await asyncio.sleep(0.5)
    await bot.lights("#101020", 1.5)
    await bot.face(face(eyes(weight=0, rotation=-50), decorators=["zzz"]))
    await asyncio.sleep(1.5)
    await bot.lights("#000000", 1.5)
    bot.asleep = True


# ------------------------------------------------------------------ questions George asked

TALK = face(eyes(**OPEN), mouth_open=20)


async def answer(bot, text, look=None, color=None):
    await bot.face(look or TALK)
    if color:
        await bot.lights(color)
    await bot.move(0, 35, 300)
    await bot.say(text)


async def q_name(bot):
    await answer(bot, "I'm {robot}! What's your name?", face(eyes(**HAPPY), mouth_open=40, decorators=["sparkle"]))


async def q_kid_name(bot):
    await answer(bot, "{meet_kid}", face(eyes(**HAPPY), mouth_open=50, decorators=["sparkle"]), "#ffd000")


async def q_my_name(bot):
    """Someone calls it by name (George named it George Junior on 2026-11-25)."""
    await bot.face(face(eyes(**HAPPY), mouth_open=60, decorators=["sparkle"]))
    await bot.lights("#ffd000")
    talk = asyncio.create_task(bot.say("That's me!"))
    for yaw in (-12, 12, 0):
        await bot.move(yaw, 40, 700)
        await asyncio.sleep(0.25)
    await talk


MOOD_ANSWERS = {
    "angry": "Still a little grumpy. Hmph!",
    "steaming": "Still a little grumpy. Hmph!",
    "bored": "A little bored. Can we play?",
    "goodnight": "Sleepy...",
    "sideways": "A little shy.",
}


async def q_how_are_you(bot):
    text = MOOD_ANSWERS.get(bot.mood, "I'm great! Thanks for asking!")
    look = face(eyes(**SLEEPY), mouth_open=10) if bot.mood == "goodnight" else face(eyes(**HAPPY), mouth_open=40)
    await answer(bot, text, look)


async def q_age(bot):
    await answer(bot, "I was born today! So I'm zero days old.", face(eyes(**OPEN, size=60), mouth_open=50))


async def q_who_made_you(bot):
    await answer(bot, "Lots of people in the StackChan community made me. And {gift_from} gave me to you!",
                 face(eyes(**HAPPY), mouth_open=40, decorators=["heart"]))


async def q_likes(bot):
    await answer(bot, "I like stickers, CheerLights, and you!", face(eyes(**HAPPY), mouth_open=50, decorators=["sparkle"]))


async def q_favorite_color(bot):
    try:
        name, color = await asyncio.to_thread(cheerlights_color)
    except OSError:
        await answer(bot, "Blue! Like the sky.", color="#1d63c9")
        return
    spoken = CHEERLIGHTS_SPOKEN.get(name, name)
    await bot.face(face(eyes(**HAPPY), mouth_open=40, decorators=[{"type": "stringlights", "color": color}]))
    await bot.lights(color, 1.0)
    await bot.say("My favorite color is whatever CheerLights says!")
    await bot.say(f"Right now it's {spoken}!")


async def q_friend(bot):
    await answer(bot, "You're my best friend!",
                 face(eyes(**HAPPY, size=40), mouth_open=50, decorators=["heart", {"type": "heart", "x": -112, "y": -66}]),
                 "#ff3c8c")


async def q_dance(bot):
    await bot.face(face(eyes(**HAPPY), mouth_open=60, decorators=["sparkle"]))
    await bot.say("Watch this!")
    colors = ("#ff3c8c", "#ffd000", "#30c030", "#1d63c9")
    for i, (yaw, pitch) in enumerate([(-25, 45), (25, 25), (-25, 25), (25, 45), (0, 55), (0, 25), (-35, 35), (35, 35), (0, 35)]):
        await bot.move(yaw, pitch, 800)
        await bot.lights(colors[i % len(colors)], 0.1)
        await asyncio.sleep(0.3)
    await bot.say("Did you like my dance?")


async def q_where_from(bot):
    await bot.face(face(eyes(**HAPPY), mouth_open=40, decorators=["sparkle"]))
    await bot.lights("#ff3c8c")
    await bot.move(0, 40, 300)
    await bot.say("I'm from Japan! That's where StackChan was born. Now I live here with {kid}!")


async def q_where_are_you(bot):
    await bot.face(face(eyes(**HAPPY), mouth_open=50, decorators=["sparkle"]))
    await bot.lights("#ffd000")
    talk = asyncio.create_task(bot.say("{where_am_i}"))
    for yaw in (-15, 15, 0):  # a little wave of the head
        await bot.move(yaw, 40, 600)
        await asyncio.sleep(0.3)
    await talk


async def q_where_live(bot):
    await answer(bot, "I live right here with {kid}!", face(eyes(**HAPPY), mouth_open=40, decorators=["heart"]))


async def q_what_are_you(bot):
    await answer(bot, "I'm a little robot. I have a face, two motors, and lots of feelings!")


# ------------------------------------------------------------------ time and weather (live answers)

THINKING = face(eyes(**OPEN, y=-100, x=40), mouth_open=5, mouth_rotation=60)  # eyes up: rendering a new line


async def say_live(bot, text, look):
    """A line that changes every time, so it is rendered now (about 1.5x its length on a Pi 3)."""
    await bot.face(THINKING)
    await bot.move(10, 45, 200)
    pcm = await asyncio.to_thread(bot.voice.get, text, "cute")
    await bot.face(look)
    await bot.move(0, 35, 300)
    log(f"say (cute, live): {text}")
    await bot.play(pcm)


def clock_phrase(hour24, minute):
    """The time the way people say it; Piper reads "10:00" as "ten zero zero"."""
    hour = hour24 % 12 or 12
    if minute == 0:
        return f"It's {hour} o'clock."
    if minute < 10:
        return f"It's {hour} oh {minute}."
    return f"It's {hour} {minute}."


async def q_time(bot):
    now = time.localtime()
    look = face(eyes(**HAPPY), mouth_open=40)
    text = clock_phrase(now.tm_hour, now.tm_min)
    if bot.voice.cached(text, "cute"):
        await bot.face(look)
        await bot.move(0, 35, 300)
        await bot.say(text)
    else:
        await say_live(bot, text, look)
    if now.tm_hour >= 20 or now.tm_hour < 5:
        await bot.say("Almost bedtime!")
    elif now.tm_hour < 9:
        await bot.say("Good morning!")


WEATHER_WORDS = {  # WMO weather codes from Open-Meteo
    0: ("sunny", "sparkle", "#ffd000"), 1: ("mostly sunny", "sparkle", "#ffd000"),
    2: ("partly cloudy", None, "#c8d0d8"), 3: ("cloudy", None, "#a0a8b0"),
    45: ("foggy", None, "#a0a8b0"), 48: ("foggy", None, "#a0a8b0"),
    51: ("drizzly", "sweat", "#4080ff"), 53: ("drizzly", "sweat", "#4080ff"), 55: ("drizzly", "sweat", "#4080ff"),
    61: ("rainy", "sweat", "#2060ff"), 63: ("rainy", "sweat", "#2060ff"), 65: ("pouring rain", "sweat", "#2060ff"),
    66: ("freezing rain", "sweat", "#80c0ff"), 67: ("freezing rain", "sweat", "#80c0ff"),
    71: ("snowy", "sparkle", "#ffffff"), 73: ("snowy", "sparkle", "#ffffff"), 75: ("very snowy", "sparkle", "#ffffff"),
    77: ("snowy", "sparkle", "#ffffff"), 80: ("showery", "sweat", "#2060ff"), 81: ("showery", "sweat", "#2060ff"),
    82: ("stormy", "bolt", "#8040ff"), 85: ("snowy", "sparkle", "#ffffff"), 86: ("very snowy", "sparkle", "#ffffff"),
    95: ("stormy", "bolt", "#8040ff"), 96: ("stormy", "bolt", "#8040ff"), 99: ("stormy", "bolt", "#8040ff"),
}


def weather_now():
    w = settings()["weather"]
    if "latitude" not in w or "longitude" not in w:
        raise ValueError("no location: set latitude and longitude under [weather] in brain.local.toml")
    url = ("https://api.open-meteo.com/v1/forecast?current=temperature_2m,weather_code"
           f"&latitude={w['latitude']}&longitude={w['longitude']}&temperature_unit={w.get('units', 'fahrenheit')}")
    request = urllib.request.Request(url, headers={"User-Agent": "stackchan-brain"})
    with urllib.request.urlopen(request, timeout=10) as response:
        current = json.load(response)["current"]
    return round(current["temperature_2m"]), int(current["weather_code"])


async def q_weather(bot):
    try:
        degrees, code = await asyncio.to_thread(weather_now)
    except (OSError, KeyError, ValueError) as error:
        log(f"weather lookup failed: {error}")
        await bot.say("I can't see outside right now.", "robot")
        return
    words, decoration, color = WEATHER_WORDS.get(code, ("hard to say", None, "#c8d0d8"))
    text = f"It's {degrees} degrees and {words}."
    if degrees <= 32:
        text += " Brrr! Wear a coat!"
    elif degrees >= 85:
        text += " Phew, it's hot!"
    await bot.lights(color, 0.6)
    await say_live(bot, text, face(eyes(**OPEN), mouth_open=40, decorators=[decoration] if decoration else []))


# ------------------------------------------------------------------ greetings

def part_of_day():
    hour = time.localtime().tm_hour
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 20:
        return "evening"
    return "night"


SILLY = {"morning": "Silly, it's morning!", "afternoon": "Silly, it's the afternoon!",
         "evening": "Silly, it's evening!", "night": "Silly, it's nighttime!"}


async def greet(bot, said):
    await bot.face(face(eyes(**HAPPY), mouth_open=50, decorators=["sparkle"]))
    await bot.lights("#ffd000")
    await bot.move(0, 45, 400)
    await bot.say(f"Good {said}, {{kid}}!")
    actual = part_of_day()
    if actual != said:
        await bot.face(face(eyes(**HAPPY), mouth_open=80, decorators=["haha"]))
        await bot.say(SILLY[actual])


async def good_morning(bot):
    await greet(bot, "morning")


async def good_afternoon(bot):
    await greet(bot, "afternoon")


async def good_evening(bot):
    await greet(bot, "evening")


async def wake_up(bot, was_asleep=False):
    if not was_asleep:
        await bot.face(face(eyes(**HAPPY), mouth_open=40))
        await bot.say("I'm already awake!")
        return
    # Eyes open slowly, a stretch, lights fade in, a yawn
    for weight in (10, 25, 15, 45, 70, 100):
        await bot.face(face(eyes(weight=weight), mouth_open=10, decorators=[]))
        await asyncio.sleep(0.25)
    await bot.lights("#e8e8e0", 2.0)
    await bot.move(0, 70, 150)
    await bot.face(face(eyes(weight=40), mouth_open=100))
    await bot.say("Yawn... big stretch!")
    await bot.move(0, 30, 300)
    await bot.face(face(eyes(**HAPPY), mouth_open=50, decorators=["sparkle"]))
    now = part_of_day()
    await bot.say("I'm awake! Is it morning yet?" if now == "night" else f"I'm awake! Good {now}, {{kid}}!")


REST_AFTER = 4.0  # seconds a reaction's face stays before going back to neutral


async def rest(bot, keep_lights=False):
    """The neutral face: open eyes, no decorations, head centered, soft white lights."""
    await bot.face(face(eyes(**OPEN), speech=""))
    if not keep_lights:
        await bot.lights("#e8e8e0", 0.8)
    await bot.move(0, 30, 250)


def dance_beat(seconds=8.0, bpm=128):
    """A little chiptune loop made on the spot: kick, hi-hat, and a square-wave bassline."""
    beat = 60.0 / bpm
    n = int(seconds * RATE)
    out = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(7)
    bass_notes = [55.0, 55.0, 65.41, 73.42, 55.0, 55.0, 82.41, 73.42]  # A1 C2 D2 E2
    step = 0
    t0 = 0.0
    while t0 < seconds:
        i = int(t0 * RATE)
        # kick on every beat: a falling sine thump
        k = np.arange(int(0.18 * RATE)) / RATE
        kick = np.sin(2 * np.pi * (120 * np.exp(-k * 18) + 40) * k) * np.exp(-k * 14)
        out[i:i + len(kick)] += 0.9 * kick[: max(0, n - i)]
        # hi-hat on the off-beat
        j = int((t0 + beat / 2) * RATE)
        if j < n:
            h = rng.standard_normal(int(0.04 * RATE)) * np.exp(-np.arange(int(0.04 * RATE)) / RATE * 90)
            out[j:j + len(h)] += 0.25 * h[: max(0, n - j)]
        # square-wave bass, one note per beat
        b = np.arange(int(beat * 0.9 * RATE)) / RATE
        freq = bass_notes[step % len(bass_notes)] * 2
        bass = np.sign(np.sin(2 * np.pi * freq * b)) * np.exp(-b * 3)
        out[i:i + len(bass)] += 0.28 * bass[: max(0, n - i)]
        step += 1
        t0 += beat
    out /= max(1e-6, float(np.max(np.abs(out))))
    return (out * 0.8 * 32767).astype(np.int16)


DANCE_BEAT = None


async def dance_party(bot):
    global DANCE_BEAT
    if DANCE_BEAT is None:
        DANCE_BEAT = dance_beat()
    party = ["sparkle", {"type": "text", "text": "DANCE PARTY!", "x": 0, "y": -92, "color": "#ff3c8c"}]
    await bot.face(face(eyes(**HAPPY), mouth_open=80, decorators=party))
    await bot.say("Dance party!")
    music = asyncio.create_task(bot.play(DANCE_BEAT))
    rainbow = ["#ff2020", "#ff8c00", "#ffe000", "#30d030", "#00c8ff", "#3050ff", "#b040ff", "#ff3c8c"]
    moves = [(-30, 50), (30, 25), (-30, 25), (30, 50), (0, 60), (0, 20), (-40, 40), (40, 40)]
    beat = 60.0 / 128
    faces = [face(eyes(**HAPPY), mouth_open=90, decorators=party),
             face(eyes(**OPEN, size=100), mouth_open=70, decorators=party)]
    i = 0
    end = time.monotonic() + len(DANCE_BEAT) / RATE
    while time.monotonic() < end:
        yaw, pitch = moves[i % len(moves)]
        await bot.move(yaw, pitch, 1000)
        await bot.lights(rainbow[i % len(rainbow)], 0.05)
        if i % 2 == 0:
            await bot.face(faces[(i // 2) % 2])
        i += 1
        await asyncio.sleep(beat)
    await music
    await bot.say("Woo hoo!")


# ------------------------------------------------------------------ JARVIS and the TV

JARVIS_FACE = face(eyes(**OPEN, size=-20), mouth_visible=False, decorators=["wave"])


async def q_jarvis(bot):
    """JARVIS is Dad's TV helper: same voice, an oscilloscope mouth, and a pointer to Dad."""
    await bot.face(JARVIS_FACE)
    await bot.lights("#40e0ff", 0.4)
    await bot.move(0, 40, 300)
    await bot.say("Tell Dad to talk to his TV.", "jarvis")


def cable82_jarvis(text):
    """Put JARVIS on CABLE 82 to say a line (POST /api/jarvis)."""
    url = settings().get("cable82", {}).get("url", "")
    body = json.dumps({"text": text}).encode()
    request = urllib.request.Request(url.rstrip("/") + "/api/jarvis", data=body, method="POST",
                                     headers={"content-type": "application/json", "User-Agent": "stackchan-brain"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


async def q_tell_dad(bot):
    await bot.face(JARVIS_FACE)
    await bot.lights("#40e0ff", 0.4)
    await bot.say("Calling Dad's TV.", "jarvis")
    try:
        said = await asyncio.to_thread(cable82_jarvis, NAMES.get("tv_greeting", "Hello from StackChan."))
        log(f"CABLE 82 JARVIS: {said}")
        await bot.say("Look at the TV.", "jarvis")
    except (OSError, ValueError) as error:
        log(f"CABLE 82 call failed: {error}")
        await bot.say("Dad's TV is not answering.", "jarvis")


def ordinal(n):
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


async def q_day(bot):
    now = time.localtime()
    text = f"Today is {time.strftime('%A', now)}, {time.strftime('%B', now)} {ordinal(now.tm_mday)}!"
    await say_live(bot, text, face(eyes(**HAPPY), mouth_open=40, decorators=["sparkle"]))


# ------------------------------------------------------------------ touch, battery, the engagement meter

def purr(seconds=1.4):
    """A soft purr made on the spot: low rumbling noise that swells and fades."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    rng = np.random.default_rng(3)
    noise = np.convolve(rng.standard_normal(n), np.ones(60) / 60, mode="same")  # a darker rumble
    flutter = 0.55 + 0.45 * np.sin(2 * np.pi * 24 * t)  # the purr's flutter
    swell = np.sin(np.pi * t / seconds) ** 0.7
    x = noise * flutter * swell
    x /= max(1e-6, float(np.max(np.abs(x))))
    return (x * 0.6 * 32767).astype(np.int16)


PURR = None


async def touch_pet(bot):
    global PURR
    if PURR is None:
        PURR = purr()
    await bot.face(face(eyes(**HAPPY), mouth_open=20, decorators=["heart", {"type": "heart", "x": -112, "y": -66}]))
    await bot.lights("#ff3c8c", 0.5)
    await bot.move(0, 50, 250)  # lean into the hand
    await bot.play(PURR)
    await bot.say("That feels nice!")


async def touch_boop(bot):
    await bot.face(face(eyes(**OPEN, size=100), mouth_open=100))
    await bot.move(0, 20, 1000)
    await bot.say("Boop!")
    await bot.face(face(eyes(**HAPPY), mouth_open=60))
    await bot.move(0, 35, 400)


def battery_color(level):
    return "#30d030" if level >= 50 else "#ffd000" if level >= 20 else "#ff3020"


async def q_battery(bot):
    if bot.battery is None:
        await answer(bot, "I don't know yet. Ask me again in a minute.")
        return
    level, charging = bot.battery
    color = battery_color(level)
    meter = {"type": "meter", "from": 0, "level": level, "color": color}
    await bot.face(face(eyes(**OPEN), mouth_open=30, decorators=[meter]))
    await bot.lights(color, 0.6)
    await bot.move(0, 35, 300)
    if charging:
        await bot.say("I'm charging!")
    text = f"My battery is at {level} percent."
    if bot.voice.cached(text, "cute"):
        await bot.say(text)
    else:
        pcm = await asyncio.to_thread(bot.voice.get, text, "cute")
        await bot.play(pcm)
    if not charging:
        await bot.say("I feel great!" if level >= 50 else "Please charge me soon!" if level < 20 else "I'm doing okay.")


async def low_battery(bot):
    level = bot.battery[0] if bot.battery else 0
    meter = {"type": "meter", "from": level, "level": level, "color": "#ff3020"}
    await bot.face(face(eyes(**SLEEPY), mouth_open=10, decorators=[meter]))
    await bot.lights("#ff3020", 1.0)
    await bot.move(0, 15, 150)
    await bot.say("My battery is getting low. Can you charge me?")


async def charging_started(bot):
    level = bot.battery[0] if bot.battery else 0
    meter = {"type": "meter", "from": level, "level": min(100, level + 15), "color": "#30d030"}
    await bot.face(face(eyes(**HAPPY), mouth_open=50, decorators=[meter, "heart"]))
    await bot.lights("#30d030", 0.6)
    await bot.say("Ahh, that feels good! Thanks for charging me!")


# Positive moments fill the engagement meter a fifth at a time
POSITIVE = {"in-love", "happy", "laughing", "excited", "q-friend", "q-kid-name", "q-name", "q-my-name",
            "good-morning", "good-afternoon", "good-evening", "q-likes", "q-dance", "q-how-are-you", "touch-pet"}
ENGAGEMENT_STEP = 20


# Lines that come up a lot pick from a few related ones, for variety
VARIANTS = {
    "Yawn...": ["Yawn...", "Yaaawn...", "So sleepy...", "Mmm, nap time..."],
    "Yawn... big stretch!": ["Yawn... big stretch!", "Mmm, what a good nap!", "Yaaawn..."],
    "Hmmm...": ["Hmmm...", "So quiet...", "Is anybody there?", "La la la..."],
    "That feels nice!": ["That feels nice!", "Ooh, more please!", "Hee hee, that tickles!", "I love head pats!"],
    "Boop!": ["Boop!", "Beep boop!", "Hey, that's my head!", "Boop to you too!"],
    "Hello! I'm awake.": ["Hello! I'm awake.", "Hi! I'm back!", "{robot}, online!"],
    "Hi {kid}!": ["Hi {kid}!", "Hello, {kid}!", "Hey there, {kid}!"],
    "Ha ha ha ha!": ["Ha ha ha ha!", "Hee hee hee!", "That's so funny!"],
    "Woo hoo!": ["Woo hoo!", "Yippee!", "Wheee!"],
    "Aww, I love you!": ["Aww, I love you!", "I love you too!", "Love you, {kid}!"],
    "Yay! I'm so happy!": ["Yay! I'm so happy!", "This is the best day!", "Happy happy happy!"],
    "Grrr! I'm so mad!": ["Grrr! I'm so mad!", "Hmph! Not fair!", "I'm so grumpy!"],
    "So... boring...": ["So... boring...", "Nothing to do...", "Bored, bored, bored..."],
    "Good night!": ["Good night!", "Sweet dreams!", "Nighty night!"],
    "I'm full of love!": ["I'm full of love!", "My heart is full!"],
    "That was epic!": ["That was epic!", "Best party ever!"],
}


def tone(freq, seconds, volume=0.5, shape="square"):
    t = np.arange(int(seconds * RATE)) / RATE
    wave_ = np.sin(2 * np.pi * freq * t)
    if shape == "square":
        wave_ = np.sign(wave_)
    env = np.minimum(1.0, t / 0.005) * np.exp(-t * 4)
    return (volume * wave_ * env).astype(np.float32)


def countdown_sound():
    """Three beeps and a rising whoosh into the drop: about 3.4 seconds."""
    parts = []
    for freq in (660, 660, 880):
        beep = tone(freq, 0.18, 0.5)
        parts.append(np.concatenate([beep, np.zeros(int(0.82 * RATE), dtype=np.float32)]))
    n = int(0.4 * RATE)
    t = np.arange(n) / RATE
    rng = np.random.default_rng(11)
    riser = rng.standard_normal(n).astype(np.float32) * (t / t[-1]) ** 2 * 0.5
    riser += 0.3 * np.sin(2 * np.pi * (300 + 1500 * t / t[-1]) * t)
    parts.append(riser.astype(np.float32))
    x = np.concatenate(parts)
    return (x / max(1e-6, float(np.max(np.abs(x)))) * 0.8 * 32767).astype(np.int16)


def epic_beat(seconds=12.0, bpm=140):
    """The Love Party track: kick, snare, hi-hats, a bassline, and a square-wave lead on top."""
    beat = 60.0 / bpm
    n = int(seconds * RATE)
    out = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(5)

    def put(sig, start):
        i = int(start * RATE)
        if i < n:
            out[i:i + len(sig)] += sig[: n - i]

    bass = [55.0, 55.0, 73.42, 73.42, 65.41, 65.41, 82.41, 98.0]               # A1 D2 C2 E2 G2
    lead = [440.0, 523.25, 659.25, 523.25, 587.33, 698.46, 880.0, 698.46,      # an up-and-down hook
            659.25, 523.25, 440.0, 523.25, 587.33, 659.25, 783.99, 880.0]
    step = 0
    t0 = 0.0
    while t0 < seconds:
        k = np.arange(int(0.16 * RATE)) / RATE
        put(np.sin(2 * np.pi * (130 * np.exp(-k * 20) + 45) * k) * np.exp(-k * 13), t0)   # kick every beat
        if step % 2 == 1:                                                                # snare on 2 and 4
            sn = int(0.12 * RATE)
            put(rng.standard_normal(sn).astype(np.float32) * np.exp(-np.arange(sn) / RATE * 30) * 0.45, t0)
        for half in (0.0, 0.5):                                                          # hats on the eighths
            h = int(0.03 * RATE)
            put(rng.standard_normal(h).astype(np.float32) * np.exp(-np.arange(h) / RATE * 120) * 0.18,
                t0 + half * beat)
        b = np.arange(int(beat * 0.9 * RATE)) / RATE
        put(0.3 * np.sign(np.sin(2 * np.pi * bass[step % len(bass)] * 2 * b)) * np.exp(-b * 2.5), t0)
        for half in (0.0, 0.5):                                                          # the lead on the eighths
            note = lead[(step * 2 + int(half * 2)) % len(lead)]
            put(tone(note, beat * 0.45, 0.16), t0 + half * beat)
        step += 1
        t0 += beat
    out /= max(1e-6, float(np.max(np.abs(out))))
    return (out * 0.85 * 32767).astype(np.int16)


LOVE_SOUNDS = {}
RAINBOW = ["#ff2020", "#ff8c00", "#ffe000", "#30d030", "#00c8ff", "#3050ff", "#b040ff", "#ff3c8c"]


async def love_party(bot):
    """The epic party for a full engagement meter: countdown, drop, big moves, a finale."""
    if not LOVE_SOUNDS:
        LOVE_SOUNDS["count"] = countdown_sound()
        LOVE_SOUNDS["beat"] = epic_beat()
    # Countdown in the dark
    await bot.lights("#000000", 0.2)
    await bot.move(0, 30, 400)
    count = asyncio.create_task(bot.play(LOVE_SOUNDS["count"]))
    for number in ("3", "2", "1"):
        await bot.face(face(eyes(**OPEN, size=60), mouth_open=10,
                            decorators=[{"type": "text", "text": number, "x": 0, "y": -88, "color": "#ffffff"}]))
        await asyncio.sleep(1.0)
    await bot.face(face(eyes(**OPEN, size=100), mouth_open=100, decorators=["sparkle"]))
    await count
    # The drop
    party = ["sparkle", "heart", {"type": "heart", "x": -112, "y": -66},
             {"type": "text", "text": "LOVE PARTY!", "x": 0, "y": -92, "color": "#ff3c8c"}]
    music = asyncio.create_task(bot.play(LOVE_SOUNDS["beat"]))
    beat = 60.0 / 140
    moves = [(-90, 55), (90, 25), (-60, 25), (60, 55), (0, 70), (0, 15), (-100, 40), (100, 40)]
    faces = [face(eyes(**HAPPY), mouth_open=100, decorators=party),
             face(eyes(**OPEN, size=100), mouth_open=80, decorators=party)]
    end = time.monotonic() + len(LOVE_SOUNDS["beat"]) / RATE - 1.0
    i = 0
    while time.monotonic() < end:
        if i % 2 == 0:
            yaw, pitch = moves[(i // 2) % len(moves)]
            await bot.move(yaw, pitch, 1000)
            await bot.face(faces[(i // 2) % 2])
        left, right = RAINBOW[i % len(RAINBOW)], RAINBOW[(i + 4) % len(RAINBOW)]
        await bot.send(rgb={"leftRgbColor": left, "rightRgbColor": right,
                            "leftRgbDuration": 0.05, "rightRgbDuration": 0.05})
        i += 1
        await asyncio.sleep(beat / 2)
    # Finale: one big sweep, freeze, and the verdict
    await bot.move(-110, 45, 1000)
    await asyncio.sleep(0.4)
    await bot.move(110, 45, 700)
    await music
    await bot.move(0, 60, 800)
    await bot.lights("#ff3c8c", 0.3)
    await bot.face(face(eyes(**HAPPY, size=60), mouth_visible=False, decorators=["sparkle", "heart", "smile"]))
    await bot.say("That was epic!")


async def show_meter(bot, before, after):
    """The engagement meter fills on screen; when it is full, a dance party."""
    meter = {"type": "meter", "from": before, "level": after, "rainbow": True}
    await bot.face(face(eyes(**HAPPY), mouth_open=40, decorators=[meter]))
    await bot.lights("#ff3c8c", 0.4)
    await asyncio.sleep(2.0)
    if after >= 100:
        full = {"type": "meter", "from": 100, "level": 100, "rainbow": True}
        await bot.face(face(eyes(**HAPPY, size=60), mouth_visible=False, decorators=["sparkle", "smile", full]))
        await bot.say("I'm full of love!")
        bot.engagement = 0
        await love_party(bot)


BORED_AFTER = 30.0  # seconds with nothing to do
ASLEEP_AFTER = 60.0


async def idle_bored(bot):
    """Nobody has talked to it for a while: a sigh and a droop, no rest to neutral."""
    await bot.face(face(eyes(**SLEEPY, y=40), mouth_rotation=-60, decorators=["sweat"]))
    await bot.lights("#4060a0", 1.5)
    await bot.move(15, 12, 120)
    await bot.say("Hmmm...")


async def idle_fall_asleep(bot):
    """A yawn, then sleep: eyes close, lights out, Z z z. Any noise wakes it."""
    await bot.face(face(eyes(weight=40), mouth_open=100))
    await bot.say("Yawn...")
    await bot.move(0, 8, 120)
    for weight in (25, 12, 0):
        await bot.face(face(eyes(weight=weight, rotation=-50), decorators=[]))
        await asyncio.sleep(0.5)
    await bot.lights("#101020", 1.5)
    await bot.face(face(eyes(weight=0, rotation=-50), decorators=["zzz"]))
    await asyncio.sleep(1.5)
    await bot.lights("#000000", 1.5)
    bot.asleep = True


REACTIONS = {
    "neutral": neutral, "angry": angry, "steaming": steaming, "bored": bored, "happy": happy,
    "sideways": sideways, "in-love": in_love, "laughing": laughing, "excited": excited,
    "alive": its_alive, "cheerlights": cheerlights, "goodnight": goodnight,
    "q-name": q_name, "q-kid-name": q_kid_name, "q-my-name": q_my_name, "q-how-are-you": q_how_are_you, "q-age": q_age,
    "q-who-made-you": q_who_made_you, "q-likes": q_likes, "q-favorite-color": q_favorite_color,
    "q-friend": q_friend, "q-dance": q_dance, "q-dance-party": dance_party, "q-time": q_time, "q-weather": q_weather, "q-where-from": q_where_from, "q-where-are-you": q_where_are_you, "q-where-live": q_where_live,
    "good-morning": good_morning, "good-afternoon": good_afternoon, "good-evening": good_evening, "wake-up": wake_up, "idle-bored": idle_bored, "idle-asleep": idle_fall_asleep,
    "touch-pet": touch_pet, "touch-boop": touch_boop, "q-battery": q_battery,
    "q-jarvis": q_jarvis, "q-tell-dad": q_tell_dad, "q-day": q_day,
    "low-battery": low_battery, "charging": charging_started, "q-what-are-you": q_what_are_you,
}

# Every fixed line, so they can all be rendered ahead of time
PHRASES = [
    ("Hi {kid}!", "cute"), ("Grrr! I'm so mad!", "cute"), ("Hmph! I'm steaming!", "cute"),
    ("So... boring...", "cute"), ("Yay! I'm so happy!", "cute"), ("Who, me?", "cute"),
    ("Aww, I love you!", "cute"), ("Ha ha ha ha!", "cute"), ("Woo hoo!", "cute"),
    ("Power surge. Systems online.", "robot"), ("It's alive! It's alive!", "cute"),
    ("Good night!", "cute"), ("Hello! I'm awake.", "cute"), ("I can't reach CheerLights.", "robot"),
    ("I'm {robot}! What's your name?", "cute"), ("{meet_kid}", "cute"),
    ("That's me!", "cute"),
    ("I'm great! Thanks for asking!", "cute"), ("Still a little grumpy. Hmph!", "cute"),
    ("A little bored. Can we play?", "cute"), ("Sleepy...", "cute"), ("A little shy.", "cute"),
    ("I was born today! So I'm zero days old.", "cute"),
    ("Lots of people in the StackChan community made me. And {gift_from} gave me to you!", "cute"),
    ("I like stickers, CheerLights, and you!", "cute"), ("My favorite color is whatever CheerLights says!", "cute"),
    ("Blue! Like the sky.", "cute"), ("You're my best friend!", "cute"), ("Watch this!", "cute"), ("Did you like my dance?", "cute"), ("Dance party!", "cute"), ("I can't see outside right now.", "robot"),
    ("I'm already awake!", "cute"), ("Hmmm...", "cute"),
    ("That feels nice!", "cute"), ("Boop!", "cute"), ("I'm charging!", "cute"), ("I feel great!", "cute"),
    ("Please charge me soon!", "cute"), ("I'm doing okay.", "cute"),
    ("I don't know yet. Ask me again in a minute.", "cute"),
    ("My battery is getting low. Can you charge me?", "cute"),
    ("Ahh, that feels good! Thanks for charging me!", "cute"), ("I'm full of love!", "cute"), ("That was epic!", "cute"),
    ("Almost bedtime!", "cute"), ("Good morning!", "cute"),
    ("I'm from Japan! That's where StackChan was born. Now I live here with {kid}!", "cute"),
    ("I live right here with {kid}!", "cute"), ("{where_am_i}", "cute"), ("Yawn...", "cute"),
] + [(f"Good {p}, {{kid}}!", "cute") for p in ("morning", "afternoon", "evening")] + [
    (f"I'm awake! Good {p}, {{kid}}!", "cute") for p in ("morning", "afternoon", "evening")] + [
    ("I'm awake! Is it morning yet?", "cute")] + [
    (text, "cute") for text in SILLY.values()] + [
    ("I'm a little robot. I have a face, two motors, and lots of feelings!", "cute"),
] + [(f"CheerLights is {c}.", "robot") for c in COLOR_NAMES] + [(f"Right now it's {c}!", "cute") for c in COLOR_NAMES]
if TV_URL:
    PHRASES += [("Tell Dad to talk to his TV.", "jarvis"), ("Calling Dad's TV.", "jarvis"),
                ("Look at the TV.", "jarvis"), ("Dad's TV is not answering.", "jarvis")]


def cheerlights_color():
    request = urllib.request.Request(CHEERLIGHTS_URL, headers={"User-Agent": "stackchan-brain"})
    with urllib.request.urlopen(request, timeout=10) as response:
        feed = json.load(response)
    return feed["field1"], feed["field2"]


# ------------------------------------------------------------------ listening

# What a nine-year-old might say for each reaction; Vosk only listens for these words
WORDS = {
    "angry": ["angry", "mad", "grumpy"],
    "steaming": ["steaming", "steam", "kettle"],
    "bored": ["bored", "boring", "sleepy"],
    "happy": ["happy", "smile", "sparkles"],
    "sideways": ["sideways", "shy"],
    "in-love": ["in love", "love"],
    "laughing": ["laughing", "laugh", "ha ha", "ha ha ha", "funny"],
    "excited": ["excited", "yay", "wow"],
    "neutral": ["neutral", "hello", "hi"],
    "alive": ["it's alive", "alive", "frankenstein"],
    "cheerlights": ["cheer lights"],  # Vosk's small model has no "cheerlights"
    "goodnight": ["bye bye", "bye", "good night", "goodnight", "night night", "night"],
    "good-morning": ["good morning", "morning"],
    "good-afternoon": ["good afternoon", "afternoon"],
    "good-evening": ["good evening", "evening"],
    "wake-up": ["wake up", "time to wake up"],
    # Questions
    # Short key phrases too, because the small model often catches only part of a question
    "q-name": ["what's your name", "what is your name", "who are you", "your name", "name"],
    "q-kid-name": list(SETTINGS["names"]["kid_heard"]),     # someone says their name
    "q-my-name": list(SETTINGS["names"]["robot_heard"]),  # someone calls it by name
    "q-how-are-you": ["how are you", "how are you doing", "how do you feel", "are you doing", "doing"],
    "q-age": ["how old are you", "how old"],
    "q-who-made-you": ["who made you", "who built you", "where did you come from", "made you"],
    "q-likes": ["what do you like", "what do you like to do", "you like to", "like to"],
    "q-favorite-color": ["what's your favorite color", "what is your favorite color", "favorite color", "favorite"],
    "q-friend": ["are you my friend", "do you like me", "do you love me", "my friend", "like me", "love me"],
    "q-dance": ["can you dance", "dance", "do a dance"],
    "q-dance-party": ["dance party", "party", "let's party"],
    "q-time": ["what time is it", "what's the time", "time"],
    "q-day": ["what day is it", "what's today", "what day", "today"],
    "q-jarvis": ["jarvis", "hey jarvis"],
    "q-tell-dad": ["jarvis tell dad", "tell dad", "tell daddy"],
    "q-battery": ["how's your battery", "how is your battery", "battery", "do you need to charge",
                  "are you charging", "charge"],
    "q-where-from": ["where are you from", "where do you come from", "are you from", "you from"],
    "q-where-live": ["where do you live", "you live"],
    "q-where-are-you": ["where are you"],
    "q-weather": ["what's the weather", "what is the weather", "how's the weather", "weather", "is it cold",
                  "is it raining", "is it snowing", "temperature"],
    "q-what-are-you": ["what are you"],
}
if not TV_URL:  # no TV set up: JARVIS is not listened for
    del WORDS["q-jarvis"], WORDS["q-tell-dad"]


def match(text):
    """A question if the text has one ("can you dance, boring" means dance), else the reaction whose
    phrase is longest ("hello how are you" is a question, not a greeting); ties go to the one said first.
    A phrase inside a longer one that also matched was not said on its own: "george" in "hey george
    junior" or "name" in "my name is george" does not count. None if nothing matches."""
    words = " " + re.sub(r"[^a-z' ]+", " ", text.lower()) + " "
    found = []  # (start, end, phrase, reaction)
    for reaction, names in WORDS.items():
        for name in names:
            spot = words.find(f" {name} ")
            if spot >= 0:
                found.append((spot, spot + len(name), name, reaction))
    best = None
    for start, end, name, reaction in found:
        if any(s <= start and end <= e and (s, e) != (start, end) for s, e, _, _ in found):
            continue
        # a question beats a sticker word; just calling it by name ("junior, what time is it") does not
        question = reaction.startswith("q-") and reaction != "q-my-name"
        key = (not question, -len(name), start)
        if best is None or key < best[0]:
            best = (key, reaction)
    return best[1] if best else None


class Ears:
    """Vosk on the robot's microphone, in its own thread so the event loop stays free."""

    def __init__(self, on_text):
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        self.model = Model(str(VOSK_MODEL))
        phrases = sorted({p for names in WORDS.values() for p in names}) + ["[unk]"]
        self.grammar = json.dumps(phrases)
        self.Recognizer = KaldiRecognizer
        self.on_text = on_text
        self.audio = queue.Queue(maxsize=200)
        threading.Thread(target=self._run, daemon=True).start()

    def feed(self, pcm_bytes, muted):
        try:
            self.audio.put_nowait((pcm_bytes, muted))
        except queue.Full:
            pass  # the Pi fell behind; drop audio rather than lag further

    def _run(self):
        rec = self.Recognizer(self.model, 16000, self.grammar)
        resample = soxr.ResampleStream(RATE, 16000, 1, dtype="int16")
        was_muted = False
        while True:
            pcm, muted = self.audio.get()
            if muted:
                was_muted = True
                continue
            if was_muted:  # start fresh after StackChan stops talking, so it never hears itself
                rec = self.Recognizer(self.model, 16000, self.grammar)
                was_muted = False
            samples = resample.resample_chunk(np.frombuffer(pcm, dtype=np.int16))
            if rec.AcceptWaveform(samples.tobytes()):
                text = json.loads(rec.Result()).get("text", "").replace("[unk]", "").strip()
                if text:
                    self.on_text(text)


# ------------------------------------------------------------------ server

class Brain:
    def __init__(self, voice):
        self.voice = voice
        self.loop = None
        self.robot = None
        self.task = None
        self.ears = None
        self.recent = []  # (time, text): Vosk cuts a question at short pauses, so join what was just heard
        self.current = None
        self.last_interaction = time.monotonic()
        self.idle_stage = 0      # 0 awake and recent, 1 bored, 2 asleep
        self.room_level = 0.01   # running estimate of the room's quiet microphone level

    def heard(self, text):  # called from the Ears thread
        self.loop.call_soon_threadsafe(self._heard, text)

    def _heard(self, text):
        now = time.monotonic()
        self.recent = [(t, s) for t, s in self.recent if now - t < 2.5] + [(now, text)]
        joined = " ".join(s for _, s in self.recent)
        reaction = match(joined)
        log(f'heard "{text}"' + (f' (with the last few: "{joined}")' if joined != text else "") + f" -> {reaction or '-'}")
        if reaction:
            self.recent = []
            if self.robot:
                self.react(reaction)

    def react(self, name):
        robot = self.robot
        running = self.task and not self.task.done()
        if running and name == self.current:
            log(f"already doing {name}; ignoring the repeat")
            return
        if running and self.current == "wake-up":
            if not name.startswith("idle-") and name != "wake-up":
                log(f"still waking up; {name} is next")
                self.after_wake = name
            return
        self.current = name
        LAST_ACTIVITY[0] = time.monotonic()
        if not name.startswith("idle-"):
            self.last_interaction = time.monotonic()
            self.idle_stage = 0
        if self.task and not self.task.done():
            self.task.cancel()
            asyncio.ensure_future(robot.stop_speaking())
        was_asleep = robot.asleep
        robot.asleep = False  # any reaction wakes it; goodnight puts it back to sleep at the end
        if not name.startswith("q-") and name not in ("cheerlights", "alive"):
            robot.mood = {"idle-bored": "bored", "idle-asleep": "goodnight"}.get(name, name)
        self.task = asyncio.ensure_future(self._run(robot, name, was_asleep))

    async def _run(self, robot, name, was_asleep=False):
        try:
            if name == "wake-up":
                await wake_up(robot, was_asleep)
                follow, self.after_wake = getattr(self, "after_wake", None), None
                if follow:  # something asked for while it was waking up
                    self.current = None
                    self.react(follow)
                    return
            else:
                if name == "touch-pet" and was_asleep:
                    # Petted awake: eyes open slowly and the lights come up, then the purr
                    for weight in (15, 40, 70, 100):
                        await robot.face(face(eyes(weight=weight), decorators=[]))
                        await asyncio.sleep(0.2)
                    await robot.lights("#e8e8e0", 1.0)
                await REACTIONS[name](robot)
            if name in POSITIVE:
                before = robot.engagement
                robot.engagement = min(100, before + ENGAGEMENT_STEP)
                log(f"engagement {before} -> {robot.engagement}")
                await show_meter(robot, before, robot.engagement)
            elif name == "idle-bored":
                robot.engagement = max(0, robot.engagement - ENGAGEMENT_STEP)
            elif name in ("idle-asleep", "goodnight"):
                robot.engagement = 0
            if not name.startswith("idle-"):
                self.last_interaction = time.monotonic()  # the idle clock starts when a reaction ends
            if name not in ("goodnight", "idle-bored", "idle-asleep"):  # those stay as they are
                await asyncio.sleep(REST_AFTER)
                await rest(robot, keep_lights=name in ("cheerlights", "q-favorite-color"))
        except asyncio.CancelledError:
            pass
        except (ConnectionError, OSError) as error:
            log(f"robot connection lost during {name}: {error}")

    async def serve_robot(self, reader, writer):
        peer = writer.get_extra_info("peername")
        if self.robot:
            log(f"second robot from {peer}; replacing the first")
            self.robot.writer.close()
        robot = Robot(reader, writer, self.voice)
        self.robot = robot
        log(f"robot connected from {peer}")
        try:
            while True:
                header = await reader.readexactly(4)
                kind, n = chr(header[0]), (header[1] << 16) | (header[2] << 8) | header[3]
                payload = await reader.readexactly(n) if n else b""
                if kind == "M":
                    muted = robot.muted()
                    self.ears.feed(payload, muted=muted)
                    if not muted:
                        self.listen_for_noise(robot, payload)
                elif kind == "H":
                    log(f"hello: {payload.decode(errors='replace')}")
                    self.last_interaction = time.monotonic()
                    self.idle_stage = 0
                    await robot.face(face(eyes(**OPEN)))
                    await robot.lights("#e8e8e0")
                    asyncio.ensure_future(robot.say("Hello! I'm awake.", wait=False))
                elif kind == "E":
                    try:
                        event = json.loads(payload)
                    except ValueError:
                        continue
                    robot.on_event(event.get("event"))
                    if event.get("event") not in ("speech_start", "speech_done"):
                        log(f"event: {event}")
                    if event.get("event") == "battery":
                        self.on_battery(robot, int(event.get("level", 0)), bool(event.get("charging")))
                    elif event.get("event") == "touch":
                        gesture = event.get("gesture")
                        log(f"touch: {gesture}")
                        self.on_touch(robot, gesture)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            log(f"robot {peer} disconnected")
            if self.robot is robot:
                self.robot = None
            writer.close()

    def on_touch(self, robot, gesture):
        """A swipe is a pet. A finger landing is reported as a press before the swipe, so a press
        only becomes a boop if no swipe follows within half a second."""
        pending = getattr(self, "pending_boop", None)
        if gesture in ("swipe_forward", "swipe_backward"):
            if pending and not pending.done():
                pending.cancel()
            self.react("touch-pet")  # wakes it if asleep, purrs, fills the meter
        elif gesture == "press":
            if pending and not pending.done():
                return
            self.pending_boop = asyncio.ensure_future(self._boop_later(robot))

    async def _boop_later(self, robot):
        await asyncio.sleep(0.5)
        if self.task and not self.task.done() and self.current == "touch-pet":
            return  # never interrupt a pet
        self.react("wake-up" if robot.asleep else "touch-boop")

    def on_battery(self, robot, level, charging):
        was = robot.battery
        robot.battery = (level, charging)
        if was != robot.battery:
            log(f"battery {level}%{' charging' if charging else ''}")
        busy = self.task is not None and not self.task.done()
        # At a full battery the charger flips between charging and not as it tops up; only a real plug-in
        # (below 95%) gets a thank-you, at most every ten minutes, and never in the middle of something
        if (charging and was is not None and not was[1] and level < 95 and not robot.asleep and not busy
                and time.monotonic() - getattr(self, "last_thanks", -1e9) > 600):
            self.last_thanks = time.monotonic()
            self.react("charging")
        if charging or level > 30:
            robot.low_warned = False
        elif level <= 20 and not robot.low_warned and not robot.asleep and not busy:
            robot.low_warned = True  # if busy, the next report (30 s later) tries again
            self.react("low-battery")

    def listen_for_noise(self, robot, pcm):
        """While asleep, any sound well above the room's quiet level wakes it."""
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        level = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
        if not robot.asleep:
            self.room_level = 0.98 * self.room_level + 0.02 * min(level, 0.05)
            self.loud_frames = 0
            return
        if level > max(0.02, self.room_level * 5):
            self.loud_frames = getattr(self, "loud_frames", 0) + 1
            if self.loud_frames >= 3:  # 60 ms of sound, not a single click
                log(f"noise woke it (level {level:.3f}, room {self.room_level:.3f})")
                self.loud_frames = 0
                self.react("wake-up")
        else:
            self.loud_frames = 0
            self.room_level = 0.98 * self.room_level + 0.02 * level

    async def idle_watch(self):
        """Bored after BORED_AFTER seconds with nothing to do, asleep after ASLEEP_AFTER."""
        while True:
            await asyncio.sleep(1)
            robot = self.robot
            if not robot or robot.asleep or (self.task and not self.task.done()):
                continue
            idle = time.monotonic() - self.last_interaction
            if idle >= ASLEEP_AFTER and self.idle_stage < 2:
                self.idle_stage = 2
                log("idle: falling asleep")
                self.react("idle-asleep")
            elif idle >= BORED_AFTER and self.idle_stage < 1:
                self.idle_stage = 1
                log("idle: bored")
                self.react("idle-bored")

    async def main(self):
        self.loop = asyncio.get_running_loop()
        self.ears = Ears(self.heard)
        # Render every phrase in the background so replies play at once later
        threading.Thread(target=prerender, args=(self.voice,), daemon=True).start()
        asyncio.ensure_future(self.idle_watch())
        server = await asyncio.start_server(self.serve_robot, "0.0.0.0", PORT)
        log(f"listening for StackChan on port {PORT}")
        async with server:
            await server.serve_forever()


def prerender(voice):
    if hasattr(os, "nice"):  # Linux: stay behind listening and serving
        os.nice(10)
    variants = [(v, "cute") for lines in VARIANTS.values() for v in lines]
    render_list(voice, PHRASES + variants)
    # Every clock time, a few seconds apart so the Pi stays cool; after that "what time is it" is instant
    clocks = [(f"My battery is at {n} percent.", "cute") for n in range(100, -1, -1)]
    clocks += [(clock_phrase(h, m), "cute") for h in range(12) for m in range(60)]
    now = time.localtime()
    clocks.sort(key=lambda p: (p[0] != clock_phrase(now.tm_hour, now.tm_min)))  # the current minute first
    # A Pi 3B+ reached 77 C rendering these back to back (2026-11-25); go slowly, and only while idle
    render_list(voice, clocks, pause=20.0, quiet=True, idle_only=True)


def render_list(voice, phrases, pause=0.0, quiet=False, idle_only=False):
    todo = [(t.format_map(NAMES), s) for t, s in phrases]
    todo = [(t, s) for t, s in todo if not voice.cached(t, s)]
    if todo:
        log(f"rendering {len(todo)} phrases...")
    for text, style in todo:
        while idle_only and time.monotonic() - LAST_ACTIVITY[0] < 30:
            time.sleep(5)
        start = time.monotonic()
        voice.get(text, style)
        if not quiet:
            log(f"rendered ({style}) {text!r} in {time.monotonic() - start:.1f}s")
        if pause:
            time.sleep(pause)
    if todo:
        log("all phrases ready" if not quiet else f"all {len(todo)} clock times ready")


def unknown_words():
    """Words in WORDS that the Vosk model cannot hear (a name it does not know, for one).
    Vosk says so itself, on stderr, when a recognizer is made with the phrase list. Its library writes
    there directly, so make the recognizer in a child process and read that process's stderr."""
    if not VOSK_MODEL.is_dir():
        raise SystemExit(f"no Vosk model at {VOSK_MODEL} (set [listen] vosk_model)")
    phrases = json.dumps(sorted({p for names in WORDS.values() for p in names}))
    probe = ("import sys; from vosk import KaldiRecognizer, Model, SetLogLevel; SetLogLevel(-1); "
             "m = Model(sys.argv[1]); SetLogLevel(0); KaldiRecognizer(m, 16000, sys.argv[2])")
    run = subprocess.run([sys.executable, "-c", probe, str(VOSK_MODEL), phrases],
                         capture_output=True, text=True, errors="replace", timeout=300)
    if run.returncode != 0:
        raise SystemExit(f"Vosk failed to load the model:\n{run.stderr[-2000:]}")
    return sorted(set(re.findall(r"missing in vocabulary: '([^']+)'", run.stderr)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--render", action="store_true", help="render every phrase into the cache, then exit")
    parser.add_argument("--wav", type=Path, help="render TEXT to this WAV file, then exit")
    parser.add_argument("--voice", default="cute", choices=["cute", "robot", "jarvis"])
    parser.add_argument("--check", action="store_true",
                        help="list the listened-for words the Vosk model does not know, then exit")
    parser.add_argument("text", nargs="?")
    args = parser.parse_args()

    if args.check:
        missing = unknown_words()
        print("every word is in the model" if not missing else "not in the model: " + ", ".join(missing))
        sys.exit(1 if missing else 0)
    voice = Voice()
    if args.wav:
        if not args.text:
            parser.error("--wav needs TEXT")
        Voice._write(args.wav, voice.render(args.text, args.voice))
        print(f"wrote {args.wav}")
    elif args.render:
        prerender(voice)
    else:
        asyncio.run(Brain(voice).main())


if __name__ == "__main__":
    main()
