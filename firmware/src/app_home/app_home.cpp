/*
 * Home: the only app in our StackChan firmware. See app_home.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "app_home.h"
#include "pi_link.h"
#include <hal/hal.h>
#include <mooncake.h>
#include <mooncake_log.h>
#include <stackchan/stackchan.h>
#include <stackchan/avatar/skins/default/default.h>
#include <apps/common/common.h>
#include <ArduinoJson.hpp>
#include <settings.h>
#include <ssid_manager.h>
#include <wifi_manager.h>
#include <esp_mac.h>
#include <esp_system.h>

using namespace mooncake;
using namespace stackchan;

static const char* _name            = "HOME";
static const char* _default_pi_host = "raspberrypi.local";  // Raspberry Pi OS's default name
static const int _default_pi_port   = 8737;

AppHome::AppHome()
{
    setAppInfo().name = _name;
}

void AppHome::onCreate()
{
    mclog::tagInfo(_name, "on create");
}

void AppHome::onOpen()
{
    mclog::tagInfo(_name, "on open");

    GetHAL().startBleServer();

    {
        LvglLockGuard lock;
        auto avatar = std::make_unique<avatar::DefaultAvatar>();
        avatar->init(lv_screen_active());
        GetStackChan().attachAvatar(std::move(avatar));
    }

    // Bluetooth handlers run on the BLE task; queue the messages for the UI thread
    GetHAL().onBleAvatarData.connect([this](const char* data) {
        std::lock_guard<std::mutex> lock(_mutex);
        _ble_queue.emplace(Channel::Avatar, data);
    });
    GetHAL().onBleMotionData.connect([this](const char* data) {
        std::lock_guard<std::mutex> lock(_mutex);
        _ble_queue.emplace(Channel::Motion, data);
    });
    GetHAL().onBleRgbData.connect([this](const char* data) {
        std::lock_guard<std::mutex> lock(_mutex);
        _ble_queue.emplace(Channel::Rgb, data);
    });
    GetHAL().onBleConfigData.connect([this](const char* data) {
        std::lock_guard<std::mutex> lock(_mutex);
        _ble_config = data;
    });

    // Touches on the head go to the Pi, which decides what they mean (a pet, a boop)
    GetHAL().onHeadPetGesture.connect([](HeadPetGesture gesture) {
        const char* name = nullptr;
        switch (gesture) {
            case HeadPetGesture::Press:
                name = "press";
                break;
            case HeadPetGesture::SwipeForward:
                name = "swipe_forward";
                break;
            case HeadPetGesture::SwipeBackward:
                name = "swipe_backward";
                break;
            default:
                break;
        }
        if (name) {
            PiLink::get().sendEvent(std::string("{\"event\":\"touch\",\"gesture\":\"") + name + "\"}");
        }
    });

    if (SsidManager::GetInstance().GetSsidList().empty()) {
        say("Wi-Fi setup: run setup_wifi.py");
    } else {
        start_wifi();
    }
}

void AppHome::start_wifi()
{
    if (_wifi_started) {
        return;
    }
    _wifi_started = true;

    WifiManagerConfig config;
    config.station_hostname = "stackchan";
    auto& wifi              = WifiManager::GetInstance();
    wifi.Initialize(config);
    wifi.SetEventCallback([](WifiEvent event, const std::string& data) {
        if (event == WifiEvent::Connected) {
            Settings settings("stackchan_pi", false);
            const std::string host = settings.GetString("host", _default_pi_host);
            const int port         = settings.GetInt("port", _default_pi_port);
            mclog::tagInfo(_name, "Wi-Fi connected ({}); linking to {}:{}", data, host, port);
            PiLink::get().start(host, port);
        } else if (event == WifiEvent::Disconnected) {
            mclog::tagWarn(_name, "Wi-Fi disconnected; the station keeps retrying");
        }
    });
    // Station mode only: the manager rescans and reconnects on its own, and never opens a setup hotspot
    wifi.StartStation();
}

void AppHome::onRunning()
{
    std::queue<std::pair<Channel, std::string>> ble;
    std::string config;
    {
        std::lock_guard<std::mutex> lock(_mutex);
        std::swap(ble, _ble_queue);
        std::swap(config, _ble_config);
    }

    LvglLockGuard lvgl_lock;

    if (!config.empty()) {
        handle_config(config);
    }
    while (!ble.empty()) {
        apply(ble.front().first, ble.front().second);
        ble.pop();
    }
    std::string pi_message;
    while (PiLink::get().popControl(pi_message)) {
        apply_pi_message(pi_message);
    }

    // Move the mouth with the speech that is playing, then put it back
    auto& mouth         = GetStackChan().avatar().mouth();
    const bool speaking = PiLink::get().speaking();
    if (speaking) {
        if (!_was_speaking) {
            _mouth_rest_weight = mouth.getWeight();
        }
        mouth.setWeight(static_cast<int>(10 + 90 * PiLink::get().speechLevel()));
    } else if (_was_speaking) {
        mouth.setWeight(_mouth_rest_weight);
    }
    _was_speaking = speaking;

    // Tell the Pi the battery level now and then (read here, on the UI thread, like the factory status bar)
    if (PiLink::get().connected() && GetHAL().millis() >= _next_battery_report) {
        _next_battery_report = GetHAL().millis() + 30000;
        const int level      = GetHAL().getBatteryLevel();
        const bool charging  = GetHAL().isBatteryCharging();
        PiLink::get().sendEvent("{\"event\":\"battery\",\"level\":" + std::to_string(level) +
                                ",\"charging\":" + (charging ? "true" : "false") + "}");
    }

    if (_clear_speech_at != 0 && GetHAL().millis() >= _clear_speech_at) {
        GetStackChan().avatar().clearSpeech();
        _clear_speech_at = 0;
    }

    GetStackChan().update();
}

void AppHome::apply(Channel channel, const std::string& json)
{
    switch (channel) {
        case Channel::Avatar:
            GetStackChan().updateAvatarFromJson(json.c_str());
            break;
        case Channel::Motion:
            check_auto_angle_sync_mode();
            GetStackChan().updateMotionFromJson(json.c_str());
            break;
        case Channel::Rgb:
            GetStackChan().updateNeonLightFromJson(json.c_str());
            break;
    }
}

void AppHome::apply_pi_message(const std::string& json)
{
    // {"avatar": {...}, "motion": {...}, "rgb": {...}}: the same objects the Bluetooth characteristics take
    ArduinoJson::JsonDocument doc;
    if (ArduinoJson::deserializeJson(doc, json)) {
        mclog::tagWarn(_name, "bad message from the Pi");
        return;
    }
    static const std::pair<const char*, Channel> parts[] = {
        {"avatar", Channel::Avatar}, {"motion", Channel::Motion}, {"rgb", Channel::Rgb}};
    for (const auto& [key, channel] : parts) {
        if (doc[key].is<ArduinoJson::JsonObject>()) {
            std::string part;
            ArduinoJson::serializeJson(doc[key], part);
            apply(channel, part);
        }
    }
}

void AppHome::handle_config(const std::string& json)
{
    ArduinoJson::JsonDocument doc;
    if (ArduinoJson::deserializeJson(doc, json)) {
        return;
    }
    const std::string cmd = doc["cmd"] | "";
    if (cmd == "setWifi") {
        const char* ssid     = doc["data"]["ssid"] | "";
        const char* password = doc["data"]["password"] | "";
        if (ssid[0] == '\0') {
            say("Wi-Fi name missing", 4000);
            return;
        }
        SsidManager::GetInstance().AddSsid(ssid, password);
        mclog::tagInfo(_name, "Wi-Fi saved for {}; restarting", ssid);
        say(std::string("Saved ") + ssid + ". Restarting...");
        GetStackChan().update();
        GetHAL().delay(1500);
        esp_restart();
    } else if (cmd == "setServer") {
        const char* host = doc["data"]["host"] | _default_pi_host;
        const int port   = doc["data"]["port"] | _default_pi_port;
        Settings settings("stackchan_pi", true);
        settings.SetString("host", host);
        settings.SetInt("port", port);
        say(std::string("Server ") + host + ". Restarting...");
        GetStackChan().update();
        GetHAL().delay(1500);
        esp_restart();
    } else if (cmd == "forgetWifi") {
        SsidManager::GetInstance().Clear();
        say("Wi-Fi forgotten. Restarting...");
        GetStackChan().update();
        GetHAL().delay(1500);
        esp_restart();
    }
}

void AppHome::say(const std::string& text, uint32_t forMs)
{
    GetStackChan().avatar().setSpeech(text);
    _clear_speech_at = forMs > 0 ? GetHAL().millis() + forMs : 0;
}

void AppHome::onClose()
{
    // Home never closes; if it ever does, restart into it
    esp_restart();
}

void AppHome::check_auto_angle_sync_mode()
{
    auto& motion = GetStackChan().motion();
    if (GetHAL().millis() - _last_motion_cmd_tick > 2000) {
        motion.setAutoAngleSyncEnabled(true);
    } else {
        motion.setAutoAngleSyncEnabled(false);
    }
    _last_motion_cmd_tick = GetHAL().millis();
}
