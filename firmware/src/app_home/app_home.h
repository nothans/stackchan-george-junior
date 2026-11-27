/*
 * Home: the only app in our StackChan firmware. It opens at boot and never closes.
 *
 * The face, servos, and lights take the same JSON as the Dance app, from two places:
 *   - the Raspberry Pi over Wi-Fi (PiLink), the normal path;
 *   - Bluetooth (service e2e5e5e0-...), for setup and as a backup.
 * Wi-Fi is set once over Bluetooth: {"cmd": "setWifi", "data": {"ssid": "...", "password": "..."}} on the
 * config characteristic; the robot saves it and restarts. {"cmd": "setServer", "data": {"host": "...",
 * "port": 8737}} changes which Pi it talks to (default raspberrypi.local:8737).
 *
 * SPDX-License-Identifier: MIT
 */
#pragma once
#include <mooncake.h>
#include <mutex>
#include <queue>
#include <string>

class AppHome : public mooncake::AppAbility {
public:
    AppHome();

    void onCreate() override;
    void onOpen() override;
    void onRunning() override;
    void onClose() override;

private:
    enum class Channel { Avatar, Motion, Rgb };

    std::mutex _mutex;
    std::queue<std::pair<Channel, std::string>> _ble_queue;
    std::string _ble_config;  // last config message, handled on the UI thread

    uint32_t _last_motion_cmd_tick = 0;
    uint32_t _clear_speech_at      = 0;
    bool _was_speaking             = false;
    int _mouth_rest_weight         = 0;
    bool _wifi_started             = false;
    uint32_t _next_battery_report  = 0;

    void apply(Channel channel, const std::string& json);
    void apply_pi_message(const std::string& json);
    void handle_config(const std::string& json);
    void start_wifi();
    void say(const std::string& text, uint32_t forMs = 0);
    void check_auto_angle_sync_mode();
};
