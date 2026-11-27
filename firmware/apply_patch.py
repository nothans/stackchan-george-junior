# /// script
# requires-python = ">=3.12"
# ///
"""Turn the StackChan factory firmware source (m5stack/StackChan v1.6.2) into our firmware.

    uv run apply_patch.py <path to StackChan repo checkout>

What it changes:
  - replaces firmware/main/main.cpp with src/main.cpp: boot straight into Home, never start xiaozhi
  - copies src/app_home/ into firmware/main/apps/app_home/: the face, Wi-Fi, and the link to the Pi
  - copies src/sticker_decorators.{h,cpp} into firmware/main/stackchan/avatar/decorators/
  - extends the avatar JSON (Bluetooth face messages) with two optional keys:
      "emotion":    "neutral" | "happy" | "angry" | "sad" | "doubt" | "sleepy"
      "decorators": a list; replaces whatever decorations are showing. Each item is a name or
                    {"type": name, "x": .., "y": .., "color": "#rrggbb"}. Names: heart, angry,
                    sweat, shy, dizzy (stock artwork) and sparkle, steam, bolt, zzz, stringlights,
                    meter, smile, wave, haha, text (sticker_decorators; text takes "text": "IT'S ALIVE!"; meter takes
                    "level" 0-100, "from", and "rainbow": true, and fills from one to the other;
                    wave is an oscilloscope mouth that follows the speech playing).
      "speech":     text for the speech bubble; "" clears it.
  - lets each eye and the mouth take "visible": false (to swap the mouth for a smile decoration)
Messages without these keys behave exactly as before. Safe to run twice.
"""
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).parent
MARK = "// sticker-decorations patch"

INCLUDES = f"""#include <mooncake_log.h>
{MARK}
#include "../avatar/decorators/decorators.h"
#include "../avatar/decorators/sticker_decorators.h"
#include <cstdlib>
#include <string>
"""

EMOTION = """        return;
    }

    if (doc["emotion"].is<const char*>()) {  // sticker-decorations patch
        const std::string emotion = doc["emotion"].as<const char*>();
        if (emotion == "neutral") avatar->setEmotion(Emotion::Neutral);
        else if (emotion == "happy") avatar->setEmotion(Emotion::Happy);
        else if (emotion == "angry") avatar->setEmotion(Emotion::Angry);
        else if (emotion == "sad") avatar->setEmotion(Emotion::Sad);
        else if (emotion == "doubt") avatar->setEmotion(Emotion::Doubt);
        else if (emotion == "sleepy") avatar->setEmotion(Emotion::Sleepy);
    }

    if (doc["speech"].is<const char*>()) {  // sticker-decorations patch: "" clears the bubble
        const char* speech = doc["speech"].as<const char*>();
        if (speech[0] == '\\0') avatar->clearSpeech();
        else avatar->setSpeech(speech);
    }

    if (doc["leftEye"]"""

DECORATORS = """        update_feature(avatar->mouth(), mouthObj);
    }

    if (doc["decorators"].is<ArduinoJson::JsonArray>()) {  // sticker-decorations patch
        avatar->clearDecorators();
        lv_obj_t* screen = lv_screen_active();
        for (ArduinoJson::JsonVariant item : doc["decorators"].as<ArduinoJson::JsonArray>()) {
            std::string type;
            bool has_pos = false;
            int x = 0, y = 0;
            bool has_color = false;
            lv_color_t color{};
            if (item.is<const char*>()) {
                type = item.as<const char*>();
            } else if (item.is<ArduinoJson::JsonObject>()) {
                if (item["type"].is<const char*>()) type = item["type"].as<const char*>();
                if (item["x"].is<int>() && item["y"].is<int>()) {
                    has_pos = true;
                    x = item["x"];
                    y = item["y"];
                }
                if (item["color"].is<const char*>()) {
                    const char* hex = item["color"].as<const char*>();
                    if (hex[0] == '#') hex++;
                    color = lv_color_hex(static_cast<uint32_t>(std::strtoul(hex, nullptr, 16)));
                    has_color = true;
                }
            }

            if (type == "heart") {
                auto d = std::make_unique<HeartDecorator>(screen);
                if (has_pos) d->setPosition(x, y);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "angry") {
                auto d = std::make_unique<AngryDecorator>(screen);
                if (has_pos) d->setPosition(x, y);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "sweat") {
                auto d = std::make_unique<SweatDecorator>(screen);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "shy") {
                auto d = std::make_unique<ShyDecorator>(screen);
                if (has_pos) d->setPosition(x, y);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "dizzy") {
                auto d = std::make_unique<DizzyDecorator>(screen);
                if (has_pos) d->setPosition(x, y);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "sparkle") {
                auto d = std::make_unique<SparkleDecorator>(screen);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "steam") {
                avatar->addDecorator(std::make_unique<SteamDecorator>(screen));
            } else if (type == "zzz") {
                avatar->addDecorator(std::make_unique<ZzzDecorator>(screen));
            } else if (type == "stringlights") {
                auto d = std::make_unique<StringLightsDecorator>(screen);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "wave") {
                auto d = std::make_unique<WaveDecorator>(screen);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "smile") {
                auto d = std::make_unique<SmileDecorator>(screen);
                if (has_pos) d->setPosition(x, y);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "meter") {
                const int level = item["level"] | 0;
                const int from  = item["from"] | level;
                const bool rainbow = item["rainbow"] | false;
                auto d = std::make_unique<MeterDecorator>(screen, from, level, rainbow);
                if (has_pos) d->setPosition(x, y);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "bolt") {
                auto d = std::make_unique<BoltDecorator>(screen);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (type == "haha" || type == "text") {
                std::string text = "HA HA!";
                if (type == "text" && item["text"].is<const char*>()) text = item["text"].as<const char*>();
                auto d = std::make_unique<TextDecorator>(screen, text.c_str());
                if (has_pos) d->setPosition(x, y);
                if (has_color) d->setColor(color);
                avatar->addDecorator(std::move(d));
            } else if (!type.empty()) {
                mclog::tagWarn(_tag, "unknown decorator: {}", type);
            }
        }
    }
}

}  // namespace stackchan::avatar"""


VISIBLE_OLD = """    if (jsonObject["size"].is<int>()) {
        int size = jsonObject["size"];
        feature.setSize(size);
    }
}"""
VISIBLE_NEW = """    if (jsonObject["size"].is<int>()) {
        int size = jsonObject["size"];
        feature.setSize(size);
    }

    if (jsonObject["visible"].is<bool>()) {  // sticker-decorations patch
        feature.setVisible(jsonObject["visible"].as<bool>());
    }
}"""


def replace_once(text, old, new, what):
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"patch anchor for {what} found {count} times, expected 1; has the source changed?")
    return text.replace(old, new)


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    repo = Path(sys.argv[1])
    stackchan = repo / "firmware" / "main" / "stackchan"
    for name in ("sticker_decorators.h", "sticker_decorators.cpp"):
        shutil.copy2(HERE / "src" / name, stackchan / "avatar" / "decorators" / name)

    # Home: the only app, opened at boot, talking to the Pi; our main.cpp replaces the factory one
    main = repo / "firmware" / "main"
    shutil.copytree(HERE / "src" / "app_home", main / "apps" / "app_home", dirs_exist_ok=True)
    shutil.copy2(HERE / "src" / "main.cpp", main / "main.cpp")

    helper = stackchan / "json" / "json_helper.cpp"
    text = helper.read_text(encoding="utf-8")
    if MARK in text:
        print("json_helper.cpp already patched; decorator sources refreshed")
        return

    text = replace_once(text, "#include <mooncake_log.h>\n", INCLUDES, "includes")
    text = replace_once(text, VISIBLE_OLD, VISIBLE_NEW, "feature visibility")

    avatar_start = text.index("void update_from_json(Avatar* avatar, const char* jsonContent)")
    avatar_end = text.index("}  // namespace stackchan::avatar")
    body = text[avatar_start:avatar_end]
    body = replace_once(body, '        return;\n    }\n\n    if (doc["leftEye"]', EMOTION, "emotion")
    body_end = '        update_feature(avatar->mouth(), mouthObj);\n    }\n}\n\n'
    body = replace_once(body, body_end, "", "end of avatar parser")
    text = text[:avatar_start] + body + DECORATORS + text[avatar_end + len("}  // namespace stackchan::avatar"):]

    helper.write_bytes(text.encode("utf-8"))  # keep LF line endings
    print("patched json_helper.cpp and copied sticker_decorators")


if __name__ == "__main__":
    main()
