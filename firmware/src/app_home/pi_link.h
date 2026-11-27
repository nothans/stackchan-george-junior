/*
 * The link between StackChan and its brain on the Raspberry Pi.
 *
 * One TCP connection, robot to Pi. Every message is a 4-byte header (type, then the payload length as
 * 24-bit big-endian) and the payload.
 *
 *   Pi to robot:  'J' control JSON   {"avatar": {...}, "motion": {...}, "rgb": {...}}, any subset
 *                 'A' speech audio   16-bit little-endian mono PCM at the codec's output rate (24 kHz)
 *                 'S' stop speech    drop whatever audio is still queued
 *   Robot to Pi:  'H' hello JSON     {"device": "stackchan", "mic_rate": 24000, "speaker_rate": 24000}
 *                 'M' microphone     16-bit little-endian mono PCM at the codec's input rate (24 kHz)
 *                 'E' event JSON     {"event": "speech_done"}, {"event": "battery", "level": 80, "charging": false},
 *                                    {"event": "touch", "gesture": "press" | "swipe_forward" | "swipe_backward"}
 *
 * No other network traffic leaves the robot.
 *
 * SPDX-License-Identifier: MIT
 */
#pragma once
#include <atomic>
#include <cstdint>
#include <mutex>
#include <queue>
#include <string>
#include <freertos/FreeRTOS.h>
#include <freertos/stream_buffer.h>

class PiLink {
public:
    static PiLink& get();

    /** Start the background tasks. Call once Wi-Fi is up; safe to call again (it only starts once). */
    void start(const std::string& host, int port);

    bool connected() const { return _connected.load(); }

    /** UI thread: take the next control message from the Pi, if any. */
    bool popControl(std::string& json);

    /** Loudness of the speech playing now, 0 to 1, for moving the mouth. */
    float speechLevel() const { return _speech_level.load(); }
    bool speaking() const { return _speaking.load(); }

    void sendEvent(const std::string& json);

private:
    PiLink() = default;

    static void link_task(void* self);
    static void mic_task(void* self);
    static void player_task(void* self);

    void run_connection(int sock);
    bool send_frame(char type, const void* data, size_t len);

    std::string _host;
    int _port = 0;
    std::atomic<bool> _started{false};
    std::atomic<bool> _connected{false};
    std::atomic<int> _sock{-1};
    std::mutex _send_mutex;

    std::mutex _control_mutex;
    std::queue<std::string> _control;

    StreamBufferHandle_t _speech = nullptr;
    std::atomic<float> _speech_level{0.0f};
    std::atomic<bool> _speaking{false};
    std::atomic<bool> _flush_speech{false};
};
