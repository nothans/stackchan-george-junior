# /// script
# requires-python = ">=3.11,<3.12"
# dependencies = [
#   "numpy==1.26.4",
#   "soxr==0.5.0",
#   "pytest==8.3.4",
# ]
# ///
"""Tests for the StackChan brain. Runs on any machine, no robot, Pi, Vosk, or Piper needed.

    uv run --script test_brain.py
"""
import ast
import os
import string
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).parent
os.environ["STACKCHAN_BRAIN_CONFIG"] = str(HERE / "test_settings.toml")  # same answers on every machine
sys.path.insert(0, str(HERE))
import stackchan_brain as brain  # noqa: E402

# What George Junior actually heard on 2026-11-25 (Vosk text from the robot's microphone, a nine-year-old
# and his dad talking), and what it should do. None means: do nothing.
HEARD = {
    "alive": "alive", "are  like": None, "are where": None, "are you from": "q-where-from", "are you": None,
    "battery": "q-battery", "bored": "bored", "boring the favorite": "q-favorite-color",
    "bye bye wow": "goodnight", "can ha": None, "can you smile": "happy", "can": None, "charge": "q-battery",
    "cheer lights color": "cheerlights", "cheer lights jarvis": "q-jarvis", "cheer lights": "cheerlights",
    "dance boring": "q-dance", "dance party": "q-dance-party", "dance": "q-dance", "doing": "q-how-are-you",
    "from": None, "george": "q-kid-name", "good evening": "good-evening", "good": None, "goodnight": "goodnight",
    "ha can time": "q-time", "ha ha cheer yay": "laughing", "ha ha": "laughing", "ha kettle": "steaming",
    "ha": None, "happy": "happy", "hello": "neutral", "hi": "neutral", "how are you": "q-how-are-you",
    "how is": None, "how like hi in love": "in-love", "how": None, "i": None, "in": None,
    "is can laugh what are where": "laughing", "is dance": "q-dance", "is like do the": None,
    "is your name": "q-name", "it's alive": "alive", "it's from": None, "jarvis smile": "q-jarvis",
    "jarvis": "q-jarvis", "junior time": "q-time", "junior": "q-my-name", "kettle do the": "steaming",
    "like hello": "neutral", "like how grumpy": "angry", "like to": "q-likes", "like what is what": None,
    "like where": None, "like": None, "love love you": "in-love", "love me": "q-friend", "love you": "in-love",
    "love": "in-love", "mad": "angry", "me": None, "my bye": "goodnight", "name": "q-name", "night": "goodnight",
    "party": "q-dance-party", "sleepy": "bored", "smile": "happy", "the are": None, "the dance": "q-dance",
    "the love me": "q-friend", "the morning": "good-morning", "time is it": "q-time", "time": "q-time",
    "to wake up": "wake-up", "wake up": "wake-up", "weather": "q-weather", "what are": None,
    "what is your name": "q-name", "what is": None, "what time is did": "q-time", "what time is it": "q-time",
    "what's the time": "q-time", "what's the weather": "q-weather", "what's the": None,
    "what's your name": "q-name", "where are you from": "q-where-from", "where are you": "q-where-are-you",
    "where hi": "neutral", "where where where funny": "laughing", "where you from": "q-where-from",
    "where": None, "who angry": "angry", "you": None, "your like me": "q-friend",
    # Earlier in the evening (Whisper on the PC); Vosk only ever returns words from the list, so no giggles here
    "he has": None, "the hen": None, "I'm mad.": "angry", "Yay!": "excited",
    "george junior what time is it": "q-time",
}

# Reactions the brain starts itself, not from words
INTERNAL = {"idle-bored", "idle-asleep", "touch-pet", "touch-boop", "low-battery", "charging"}


@pytest.mark.parametrize("text,expected", sorted(HEARD.items()))
def test_heard_tonight(text, expected):
    assert brain.match(text) == expected


def test_questions_win_over_sticker_words():
    assert brain.match("hello how are you") == "q-how-are-you"
    assert brain.match("dance boring") == "q-dance"


def test_longest_phrase_wins():
    assert brain.match("where are you from") == "q-where-from"
    assert brain.match("jarvis tell dad") == "q-tell-dad"
    assert brain.match("dance party") == "q-dance-party"


def test_every_word_list_has_a_reaction():
    assert set(brain.WORDS) <= set(brain.REACTIONS)


def test_every_reaction_can_happen():
    assert set(brain.REACTIONS) - set(brain.WORDS) == INTERNAL


def _spoken_literals():
    """(text, style) for every say("...") and answer(bot, "...") with a plain string in the brain."""
    tree = ast.parse((HERE / "stackchan_brain.py").read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name == "say" and node.args and isinstance(node.args[0], ast.Constant):
            style = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else "cute"
            found.add((node.args[0].value, style))
        if name == "answer" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
            found.add((node.args[1].value, "cute"))
    return found


def test_every_fixed_line_is_rendered_ahead():
    ready = set(brain.PHRASES) | {(v, "cute") for lines in brain.VARIANTS.values() for v in lines}
    missing = sorted(_spoken_literals() - ready)
    assert not missing, f"these would render live, slowly, on the Pi: {missing}"


def test_variant_lists_include_their_line():
    for line, choices in brain.VARIANTS.items():
        assert line in choices and len(choices) == len(set(choices))


def test_clock_phrase_says_the_time_like_people_do():
    assert brain.clock_phrase(22, 0) == "It's 10 o'clock."
    assert brain.clock_phrase(21, 5) == "It's 9 oh 5."
    assert brain.clock_phrase(9, 34) == "It's 9 34."
    assert brain.clock_phrase(0, 0) == "It's 12 o'clock."
    assert ":" not in brain.clock_phrase(13, 45)


def test_ordinal():
    assert [brain.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 25)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "25th"]


@pytest.mark.parametrize("make,seconds", [
    (brain.dance_beat, 8.0), (brain.epic_beat, 12.0), (brain.purr, 1.4), (brain.countdown_sound, 3.4)])
def test_generated_sounds(make, seconds):
    pcm = make()
    assert pcm.dtype == np.int16
    assert abs(len(pcm) / brain.RATE - seconds) < 0.05
    assert 0.5 * 32767 < int(np.max(np.abs(pcm))) < 32767  # loud enough, never clipped


def test_voices_are_configured():
    voices = tomllib.loads((HERE / "voice.toml").read_text())
    assert {"cute", "robot", "jarvis"} <= set(voices)
    assert voices["jarvis"]["engine"] == "espeak-ng"


def _fields(text):
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


def test_every_name_in_a_line_is_set():
    lines = [t for t, _ in brain.PHRASES] + [v for lines in brain.VARIANTS.values() for v in lines]
    lines += [t for t, _ in _spoken_literals()]
    used = set().union(*(_fields(t) for t in lines))
    assert used == {"kid", "robot", "gift_from", "meet_kid", "where_am_i"}
    assert used <= set(brain.NAMES)
    assert not any("{" in t.format_map(brain.NAMES) for t in lines)


def test_names_fill_in():
    assert "Hi {kid}!".format_map(brain.NAMES) == "Hi George!"
    assert brain.match("hey george junior") == "q-my-name"
    assert brain.match("george junior") == "q-my-name"
    assert brain.match("george jr") == "q-my-name"
    assert brain.match("my name is george") == "q-kid-name"
    assert brain.match("george junior what time is it") == "q-time"


def test_the_published_settings_hold_no_house_details():
    settings = tomllib.loads((HERE / "brain.toml").read_text(encoding="utf-8"))
    assert "latitude" not in settings["weather"] and "longitude" not in settings["weather"]
    assert settings["cable82"]["url"] == ""
    assert "deploy" not in settings


def _run_with(env_extra, code):
    env = {k: v for k, v in os.environ.items() if k != "STACKCHAN_BRAIN_CONFIG"} | env_extra
    out = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True, check=True)
    return out.stdout.strip()


def test_without_a_tv_jarvis_is_left_out(tmp_path):
    plain = tmp_path / "plain.toml"
    plain.write_text((HERE / "brain.toml").read_text(encoding="utf-8"), encoding="utf-8")
    said = _run_with({"STACKCHAN_BRAIN_CONFIG": str(plain)}, (
        "import stackchan_brain as b; "
        "print(b.match('jarvis'), any(s == 'jarvis' for _, s in b.PHRASES), b.match('hi'))"))
    assert said == "None False neutral"


def test_local_settings_go_on_top():
    assert brain.merged({"a": {"x": 1, "y": 2}, "b": 3}, {"a": {"y": 9}, "c": 4}) == {"a": {"x": 1, "y": 9}, "b": 3, "c": 4}


def test_weather_without_a_location_says_so(monkeypatch):
    monkeypatch.setattr(brain, "settings", lambda: {"weather": {"units": "celsius"}})
    with pytest.raises(ValueError, match="latitude"):
        brain.weather_now()


def test_tilt_is_clamped_to_the_safe_range():
    sent = []

    class FakeRobot(brain.Robot):
        async def send(self, avatar=None, motion=None, rgb=None):
            sent.append(motion)

    import asyncio
    bot = FakeRobot(None, None, None)
    asyncio.run(bot.move(0, 100))
    asyncio.run(bot.move(0, -10))
    assert sent[0]["pitchServo"]["angle"] == 850 and sent[1]["pitchServo"]["angle"] == 50


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
