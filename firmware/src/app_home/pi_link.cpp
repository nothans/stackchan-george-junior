/*
 * The link between StackChan and its brain on the Raspberry Pi. See pi_link.h for the protocol.
 *
 * SPDX-License-Identifier: MIT
 */
#include "pi_link.h"
#include <hal/hal.h>
#include <board.h>
#include <audio/audio_codec.h>
#include <mooncake_log.h>
#include <esp_heap_caps.h>
#include <lwip/netdb.h>
#include <lwip/sockets.h>
#include <freertos/task.h>
#include <cmath>
#include <cstring>
#include <vector>

static const char* _tag = "PiLink";

static constexpr size_t kChunkFrames      = 480;               // 20 ms at 24 kHz
static constexpr size_t kSpeechBufferBytes = 24000 * 2 * 6;    // six seconds of queued speech
static constexpr uint32_t kSpeakerIdleMs   = 1500;             // turn the amplifier off after this much quiet
static constexpr size_t kMaxControlBytes   = 8192;

PiLink& PiLink::get()
{
    static PiLink instance;
    return instance;
}

void PiLink::start(const std::string& host, int port)
{
    if (_started.exchange(true)) {
        return;
    }
    _host = host;
    _port = port;

    // Speech can arrive faster than it plays; keep it in PSRAM
    auto* storage = static_cast<uint8_t*>(heap_caps_malloc(kSpeechBufferBytes + 1, MALLOC_CAP_SPIRAM));
    auto* control = static_cast<StaticStreamBuffer_t*>(heap_caps_malloc(sizeof(StaticStreamBuffer_t), MALLOC_CAP_INTERNAL));
    _speech       = xStreamBufferCreateStatic(kSpeechBufferBytes, 1, storage, control);

    xTaskCreatePinnedToCore(link_task, "pi_link", 6144, this, 5, nullptr, 0);
    xTaskCreatePinnedToCore(mic_task, "pi_mic", 4096, this, 6, nullptr, 0);
    xTaskCreatePinnedToCore(player_task, "pi_speaker", 4096, this, 7, nullptr, 1);
    mclog::tagInfo(_tag, "started, server {}:{}", _host, _port);
}

bool PiLink::popControl(std::string& json)
{
    std::lock_guard<std::mutex> lock(_control_mutex);
    if (_control.empty()) {
        return false;
    }
    json = std::move(_control.front());
    _control.pop();
    return true;
}

void PiLink::sendEvent(const std::string& json)
{
    send_frame('E', json.data(), json.size());
}

bool PiLink::send_frame(char type, const void* data, size_t len)
{
    std::lock_guard<std::mutex> lock(_send_mutex);
    const int sock = _sock.load();
    if (sock < 0) {
        return false;
    }
    const uint8_t header[4] = {static_cast<uint8_t>(type), static_cast<uint8_t>((len >> 16) & 0xFF),
                               static_cast<uint8_t>((len >> 8) & 0xFF), static_cast<uint8_t>(len & 0xFF)};
    const uint8_t* parts[2] = {header, static_cast<const uint8_t*>(data)};
    const size_t sizes[2]   = {sizeof(header), len};
    for (int p = 0; p < 2; p++) {
        size_t sent = 0;
        while (sent < sizes[p]) {
            const int n = ::send(sock, parts[p] + sent, sizes[p] - sent, 0);
            if (n <= 0) {
                return false;
            }
            sent += n;
        }
    }
    return true;
}

static bool recv_all(int sock, uint8_t* buf, size_t len)
{
    size_t got = 0;
    while (got < len) {
        const int n = ::recv(sock, buf + got, len - got, 0);
        if (n <= 0) {
            return false;
        }
        got += n;
    }
    return true;
}

void PiLink::run_connection(int sock)
{
    const std::string hello = "{\"device\":\"stackchan\",\"mic_rate\":24000,\"speaker_rate\":24000}";
    _sock = sock;
    _connected = true;
    send_frame('H', hello.data(), hello.size());
    mclog::tagInfo(_tag, "connected to the Pi");

    std::vector<uint8_t> payload;
    while (true) {
        uint8_t header[4];
        if (!recv_all(sock, header, sizeof(header))) {
            break;
        }
        const char type  = static_cast<char>(header[0]);
        const size_t len = (size_t(header[1]) << 16) | (size_t(header[2]) << 8) | size_t(header[3]);

        if (type == 'A') {
            // Stream speech straight into the buffer in pieces, so a long reply needs no big allocation
            uint8_t piece[1024];
            size_t left = len;
            bool ok     = true;
            while (left > 0) {
                const size_t n = std::min(left, sizeof(piece));
                if (!recv_all(sock, piece, n)) {
                    ok = false;
                    break;
                }
                // Blocks while the buffer is full, which slows the Pi down to the speaker's pace
                size_t queued = 0;
                while (queued < n) {
                    queued += xStreamBufferSend(_speech, piece + queued, n - queued, pdMS_TO_TICKS(1000));
                }
                left -= n;
            }
            if (!ok) {
                break;
            }
            continue;
        }

        if (len > kMaxControlBytes) {
            mclog::tagWarn(_tag, "message type {} too long ({} bytes); dropping the connection", type, len);
            break;
        }
        payload.resize(len);
        if (len > 0 && !recv_all(sock, payload.data(), len)) {
            break;
        }
        if (type == 'J') {
            std::lock_guard<std::mutex> lock(_control_mutex);
            _control.emplace(reinterpret_cast<const char*>(payload.data()), len);
        } else if (type == 'S') {
            _flush_speech = true;
        }
    }

    {
        std::lock_guard<std::mutex> lock(_send_mutex);
        _sock = -1;
    }
    _connected = false;
    ::close(sock);
    mclog::tagWarn(_tag, "connection to the Pi closed");
}

void PiLink::link_task(void* arg)
{
    auto* self      = static_cast<PiLink*>(arg);
    int backoff_ms  = 1000;
    const std::string port = std::to_string(self->_port);

    while (true) {
        addrinfo hints{};
        hints.ai_family   = AF_INET;
        hints.ai_socktype = SOCK_STREAM;
        addrinfo* result  = nullptr;
        // ".local" names resolve over mDNS (CONFIG_LWIP_DNS_SUPPORT_MDNS_QUERIES)
        if (getaddrinfo(self->_host.c_str(), port.c_str(), &hints, &result) != 0 || result == nullptr) {
            mclog::tagWarn(_tag, "cannot resolve {}; retrying", self->_host);
        } else {
            const int sock = ::socket(result->ai_family, result->ai_socktype, result->ai_protocol);
            if (sock >= 0 && ::connect(sock, result->ai_addr, result->ai_addrlen) == 0) {
                int one = 1;
                setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
                setsockopt(sock, SOL_SOCKET, SO_KEEPALIVE, &one, sizeof(one));
                freeaddrinfo(result);
                backoff_ms = 1000;
                self->run_connection(sock);
                continue;
            }
            if (sock >= 0) {
                ::close(sock);
            }
            freeaddrinfo(result);
            mclog::tagWarn(_tag, "cannot reach {}:{}; retrying", self->_host, self->_port);
        }
        vTaskDelay(pdMS_TO_TICKS(backoff_ms));
        backoff_ms = std::min(backoff_ms * 2, 10000);
    }
}

void PiLink::mic_task(void* arg)
{
    auto* self  = static_cast<PiLink*>(arg);
    auto* codec = Board::GetInstance().GetAudioCodec();
    if (!codec) {
        mclog::tagError(_tag, "no audio codec; microphone off");
        vTaskDelete(nullptr);
        return;
    }
    const size_t channels = std::max(codec->input_channels(), 1);
    std::vector<int16_t> input(kChunkFrames * channels);
    std::vector<int16_t> mono(kChunkFrames);

    while (true) {
        if (!self->_connected) {
            if (codec->input_enabled()) {
                codec->EnableInput(false);
            }
            vTaskDelay(pdMS_TO_TICKS(200));
            continue;
        }
        if (!codec->input_enabled()) {
            codec->EnableInput(true);
        }
        input.resize(kChunkFrames * channels);
        if (!codec->InputData(input)) {
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }
        // The first channel is the microphone; the second (if any) is the speaker reference
        for (size_t i = 0; i < kChunkFrames; i++) {
            mono[i] = input[i * channels];
        }
        self->send_frame('M', mono.data(), mono.size() * sizeof(int16_t));
    }
}

void PiLink::player_task(void* arg)
{
    auto* self  = static_cast<PiLink*>(arg);
    auto* codec = Board::GetInstance().GetAudioCodec();
    if (!codec) {
        mclog::tagError(_tag, "no audio codec; speaker off");
        vTaskDelete(nullptr);
        return;
    }
    std::vector<int16_t> chunk(kChunkFrames);
    uint32_t last_audio = 0;

    while (true) {
        if (self->_flush_speech.exchange(false)) {
            xStreamBufferReset(self->_speech);
        }
        const size_t got =
            xStreamBufferReceive(self->_speech, chunk.data(), kChunkFrames * sizeof(int16_t), pdMS_TO_TICKS(40));
        const uint32_t now = GetHAL().millis();
        if (got >= sizeof(int16_t)) {
            chunk.resize(got / sizeof(int16_t));
            if (!codec->output_enabled()) {
                codec->EnableOutput(true);
            }
            double sum = 0;
            for (int16_t s : chunk) {
                sum += double(s) * s;
            }
            const float rms = std::sqrt(sum / chunk.size()) / 32768.0f;
            self->_speech_level = std::min(1.0f, rms * 4.0f);
            if (!self->_speaking.exchange(true)) {
                self->sendEvent("{\"event\":\"speech_start\"}");
            }
            codec->OutputData(chunk);
            chunk.resize(kChunkFrames);
            last_audio = now;
        } else {
            self->_speech_level = 0.0f;
            if (self->_speaking && now - last_audio > 250) {
                self->_speaking = false;
                self->sendEvent("{\"event\":\"speech_done\"}");
            }
            if (codec->output_enabled() && now - last_audio > kSpeakerIdleMs) {
                codec->EnableOutput(false);
            }
        }
    }
}
