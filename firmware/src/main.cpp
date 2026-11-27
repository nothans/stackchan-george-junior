/*
 * StackChan firmware entry point (ours): boot straight into Home.
 *
 * Replaces the factory main.cpp. There is no launcher, no setup wizard, no AI agent, and xiaozhi never
 * starts, so the robot makes no connections to M5Stack, xiaozhi, or time servers. Home talks only to the
 * Raspberry Pi on the local network (and Bluetooth for setup).
 *
 * SPDX-License-Identifier: MIT
 */
#include <smooth_ui_toolkit.hpp>
#include <uitk/short_namespace.hpp>
#include <mooncake_log.h>
#include <mooncake.h>
#include <apps/app_home/app_home.h>
#include <hal/hal.h>

using namespace mooncake;
using namespace smooth_ui_toolkit;

extern "C" void app_main(void)
{
    mclog::set_level(mclog::level_info);
    mclog::set_time_format(mclog::time_format_unix_milliseconds);

    GetHAL().init();

    ui_hal::on_delay([](uint32_t ms) { GetHAL().delay(ms); });
    ui_hal::on_get_tick([]() { return GetHAL().millis(); });

    const int home = GetMooncake().installApp(std::make_unique<AppHome>());
    GetMooncake().openApp(home);

    while (1) {
        GetHAL().feedTheDog();
        GetHAL().updateHeapStatusLog();
        GetMooncake().update();
    }
}
