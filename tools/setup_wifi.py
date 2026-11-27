# /// script
# requires-python = ">=3.12"
# dependencies = ["bleak==1.0.1"]
# ///
"""Give StackChan (running our firmware) your Wi-Fi, or point it at a different Pi, over Bluetooth.

    uv run setup_wifi.py                 # asks for the network name and password
    uv run setup_wifi.py --server my-pi.local --port 8737   # the robot looks for raspberrypi.local by default
    uv run setup_wifi.py --forget        # erase saved Wi-Fi

The password is typed here, sent once over Bluetooth, and saved only on the robot. The robot restarts
after each change.
"""
import argparse
import asyncio
import getpass
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from stackchan_ble import find  # noqa: E402

from bleak import BleakClient  # noqa: E402

CONFIG = "e2e5e5e3-1234-5678-1234-56789abcdef0"


async def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", help="the Pi's host name or address")
    parser.add_argument("--port", type=int, default=8737)
    parser.add_argument("--forget", action="store_true", help="erase the saved Wi-Fi")
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()

    if args.forget:
        message = {"cmd": "forgetWifi"}
    elif args.server:
        message = {"cmd": "setServer", "data": {"host": args.server, "port": args.port}}
    else:
        ssid = input("Wi-Fi network name: ").strip()
        password = getpass.getpass("Wi-Fi password (not shown): ")
        message = {"cmd": "setWifi", "data": {"ssid": ssid, "password": password}}

    device = await find(args.timeout)
    async with BleakClient(device) as client:
        await client.write_gatt_char(CONFIG, json.dumps(message).encode(), response=True)
    print("Sent. StackChan shows what it saved, then restarts.")


if __name__ == "__main__":
    asyncio.run(main())
