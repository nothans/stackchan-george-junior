# /// script
# requires-python = ">=3.12"
# dependencies = ["bleak==1.0.1"]
# ///
"""Control a StackChan running the M5Stack factory firmware over Bluetooth, from a computer.

Open the Dance app on the robot first; that starts its Bluetooth server.

    uv run stackchan_ble.py scan
    uv run stackchan_ble.py move --yaw 30 --pitch 20
    uv run stackchan_ble.py lights "#1d63c9"
    uv run stackchan_ble.py demo
    uv run stackchan_ble.py cheerlights
    uv run stackchan_ble.py sticker angry
    uv run stackchan_ble.py stickers

Angles are in degrees. Pan (yaw) is clamped to -128..128 and tilt (pitch) to 5..85,
the range M5Stack recommends so the tilt servo does not stall at its end stops.
"""
import argparse
import asyncio
import json
import urllib.request

from bleak import BleakClient, BleakScanner

CHEERLIGHTS_URL = "https://api.thingspeak.com/channels/1417/feeds/last.json"  # field1 = name, field2 = hex

SERVICE = "e2e5e5e0-1234-5678-1234-56789abcdef0"  # Dance app control service
MOTION = "e2e5e5e1-1234-5678-1234-56789abcdef0"
AVATAR = "e2e5e5e2-1234-5678-1234-56789abcdef0"
RGB = "e2e5e5e4-1234-5678-1234-56789abcdef0"

YAW_LIMIT = 128
PITCH_MIN, PITCH_MAX = 5, 85


def clamp(value, low, high):
    return max(low, min(high, value))


def motion(yaw=None, pitch=None, speed=400):
    """Build a motion message. The firmware takes tenths of a degree."""
    msg = {}
    if yaw is not None:
        msg["yawServo"] = {"angle": round(clamp(yaw, -YAW_LIMIT, YAW_LIMIT) * 10), "speed": speed}
    if pitch is not None:
        msg["pitchServo"] = {"angle": round(clamp(pitch, PITCH_MIN, PITCH_MAX) * 10), "speed": speed}
    return msg


def lights(color, seconds=0.5):
    return {"leftRgbColor": color, "rightRgbColor": color, "leftRgbDuration": seconds, "rightRgbDuration": seconds}


async def find(timeout):
    device = await BleakScanner.find_device_by_filter(
        lambda d, adv: SERVICE in [u.lower() for u in adv.service_uuids], timeout=timeout
    )
    if device is None:
        raise SystemExit("No StackChan found. Is the Dance app open on the robot?")
    return device


FRAGMENT_MAGIC = bytes([0xAA, 0x55, 0xC3, 0x01])  # magic + version 1, from firmware hal_ble.cpp
FRAGMENT_HEADER = 10
MAX_JSON = 2048


def fragments(data, packet_size):
    """Split data into the firmware's fragment frames: magic(4) index(2) total(2) length(2), big-endian."""
    chunk = packet_size - FRAGMENT_HEADER
    parts = [data[i:i + chunk] for i in range(0, len(data), chunk)]
    for index, part in enumerate(parts):
        header = FRAGMENT_MAGIC + index.to_bytes(2, "big") + len(parts).to_bytes(2, "big") + len(data).to_bytes(2, "big")
        yield header + part


async def send(client, characteristic, message):
    data = json.dumps(message, separators=(",", ":")).encode()
    if len(data) > MAX_JSON:
        raise SystemExit(f"Message is {len(data)} bytes; the robot takes at most {MAX_JSON}.")
    packet_size = client.mtu_size - 3
    if len(data) <= packet_size:
        await client.write_gatt_char(characteristic, data, response=True)
    else:
        for frame in fragments(data, packet_size):
            await client.write_gatt_char(characteristic, frame, response=True)
    print(f"sent {characteristic[:8]} ({len(data)} bytes, packet {packet_size}) {data.decode()}")


def eyes(weight=100, rotation=0, x=0, y=0, size=0):
    """Both eyes. weight = how open (0-100), rotation in tenths of a degree (mirrored for the
    right eye, as the firmware's own emotions do), x/y look direction (-100..100), size -100..100."""
    left = {"weight": weight, "rotation": rotation, "x": x, "y": y, "size": size}
    right = {"weight": weight, "rotation": -rotation, "x": x, "y": y, "size": size}
    return {"leftEye": left, "rightEye": right}


def face(eye, mouth_open=0, mouth_rotation=0, mouth_x=0, mouth_y=0, decorators=()):
    """mouth_open: 0 is a flat line, 100 is a round open mouth.

    decorators: drawings around the face; needs our sticker firmware (firmware/apply_patch.py).
    The factory firmware ignores the key. An empty list clears what is showing."""
    return {
        **eye,
        "mouth": {"weight": mouth_open, "rotation": mouth_rotation, "x": mouth_x, "y": mouth_y},
        "decorators": list(decorators),
    }


# Eye shapes taken from the firmware's own emotions (skins/default/eyes.cpp)
OPEN = dict(weight=100, rotation=0)
HAPPY = dict(weight=72, rotation=1550)  # upside-down arcs, ^ ^
ANGRY = dict(weight=70, rotation=450)
SLEEPY = dict(weight=35, rotation=-50)

# The nine stickers on the sheet: a face, a light color, and how the head moves.
# Moves are (yaw, pitch, speed, pause seconds); the last move is the pose it holds.
STICKERS = {
    "neutral": dict(
        face=face(eyes(**OPEN)), color="#e8e8e0",
        moves=[(0, 30, 300, 0.6)]),
    "angry": dict(
        face=face(eyes(**ANGRY), mouth_open=5, decorators=["angry"]), color="#e02010",
        moves=[(0, 15, 700, 0.3), (-12, 15, 900, 0.25), (12, 15, 900, 0.25), (-12, 15, 900, 0.25), (0, 15, 700, 0.4)]),
    "steaming": dict(
        face=face(eyes(weight=55, rotation=300, size=-30), mouth_open=30, decorators=["steam"]), color="#ff6a00",
        moves=[(0, 40, 900, 0.2), (0, 25, 900, 0.2), (0, 40, 900, 0.2), (0, 25, 900, 0.2), (0, 30, 600, 0.4)]),
    "bored": dict(
        face=face(eyes(**SLEEPY, y=40), mouth_open=0, mouth_rotation=-60, decorators=["sweat"]), color="#4060a0",
        moves=[(15, 10, 150, 1.2)]),
    "happy": dict(
        face=face(eyes(**HAPPY), mouth_open=60, decorators=["sparkle"]), color="#ffd000",
        moves=[(0, 45, 500, 0.4), (0, 30, 500, 0.4)]),
    "sideways": dict(
        face=face(eyes(**OPEN, x=100, y=-20), mouth_open=0, mouth_x=40, decorators=["shy"]), color="#00a0a0",
        moves=[(-30, 35, 300, 0.8)]),
    "in-love": dict(
        face=face(eyes(**HAPPY, size=40), mouth_open=40,
                  decorators=["heart", {"type": "heart", "x": -112, "y": -66}]), color="#ff3c8c",
        moves=[(10, 40, 200, 0.7), (-10, 40, 200, 0.7), (0, 40, 200, 0.6)]),
    "laughing": dict(
        face=face(eyes(**HAPPY), mouth_open=100, decorators=["haha"]), color="#ffa000",
        moves=[(0, 45, 900, 0.15), (0, 30, 900, 0.15), (0, 45, 900, 0.15), (0, 30, 900, 0.15), (0, 45, 900, 0.15), (0, 35, 600, 0.3)]),
    "excited": dict(
        face=face(eyes(**OPEN, size=100), mouth_open=70, decorators=["sparkle"]), color="#30c030",
        moves=[(-15, 45, 900, 0.2), (15, 45, 900, 0.2), (-15, 45, 900, 0.2), (15, 45, 900, 0.2), (0, 45, 600, 0.4)]),
}


async def its_alive(client):
    """Frankenstein: dead, lightning, a jolt, looking around, then alive."""
    print("-- it's alive!")
    # Dead: eyes shut, lights out, head slumped
    await send(client, AVATAR, face(eyes(weight=0), mouth_open=0, decorators=[]))
    await send(client, RGB, lights("#000000", seconds=0.2))
    await send(client, MOTION, motion(0, 5, 300))
    await asyncio.sleep(1.2)
    # Lightning: bolts on screen, white flashes
    await send(client, AVATAR, face(eyes(weight=0), decorators=["bolt"]))
    for flash in ("#ffffff", "#000000", "#ffffff", "#202020", "#ffffff", "#000000"):
        await send(client, RGB, lights(flash, seconds=0.05))
        await asyncio.sleep(0.12)
    # Jolt: head snaps up, eyes pop wide, mouth an O
    await send(client, MOTION, motion(0, 60, 1000))
    await send(client, AVATAR, face(eyes(weight=100, size=100), mouth_open=100, decorators=["bolt"]))
    await send(client, RGB, lights("#c8ff40", seconds=0.1))
    await asyncio.sleep(0.9)
    # Waking up: look slowly around the room
    await send(client, AVATAR, face(eyes(weight=100, size=40, x=-100), mouth_open=50, decorators=[]))
    await send(client, MOTION, motion(35, 40, 200))
    await asyncio.sleep(1.4)
    await send(client, AVATAR, face(eyes(weight=100, size=40, x=100), mouth_open=50))
    await send(client, MOTION, motion(-35, 40, 200))
    await asyncio.sleep(1.6)
    # Alive!
    await send(client, AVATAR, face(eyes(**HAPPY), mouth_open=80, decorators=[
        "sparkle", {"type": "text", "text": "IT'S ALIVE!", "x": 0, "y": -92, "color": "#c8ff40"}]))
    await send(client, RGB, lights("#30c030", seconds=0.5))
    for pitch in (50, 30, 50, 35):
        await send(client, MOTION, motion(0, pitch, 700))
        await asyncio.sleep(0.3)


async def show_sticker(client, name):
    if name == "alive":
        await its_alive(client)
        return
    sticker = STICKERS[name]
    print(f"-- {name}")
    await send(client, AVATAR, sticker["face"])
    await send(client, RGB, lights(sticker["color"], seconds=0.3))
    for yaw, pitch, speed, pause in sticker["moves"]:
        await send(client, MOTION, motion(yaw, pitch, speed))
        await asyncio.sleep(pause)


def cheerlights_color():
    """Return (name, hex) for the current CheerLights color."""
    request = urllib.request.Request(CHEERLIGHTS_URL, headers={"User-Agent": "stackchan-cheerlights"})
    with urllib.request.urlopen(request, timeout=15) as response:
        feed = json.load(response)
    return feed["field1"], feed["field2"]


async def follow_cheerlights(device, interval):
    """Keep the lights on the CheerLights color; nod when it changes. Reconnects if the link drops."""
    current = None
    while True:
        try:
            async with BleakClient(device) as client:
                print("connected; following CheerLights (Ctrl+C to stop)")
                while client.is_connected:
                    try:
                        name, color = await asyncio.to_thread(cheerlights_color)
                    except OSError as error:
                        print(f"CheerLights fetch failed: {error}")
                        await asyncio.sleep(interval)
                        continue
                    if color != current:
                        print(f"CheerLights is {name} ({color})")
                        await send(client, RGB, lights(color, seconds=1.0))
                        if current is not None:
                            # A little nod to say "new color!"
                            for pitch in (45, 20, 30):
                                await send(client, MOTION, motion(pitch=pitch, speed=500))
                                await asyncio.sleep(0.5)
                        current = color
                    await asyncio.sleep(interval)
        except OSError as error:
            print(f"Bluetooth link lost ({error}); reconnecting in 5 s")
            await asyncio.sleep(5)


async def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--timeout", type=float, default=10.0, help="seconds to scan for the robot")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("scan", help="find the robot and list its Bluetooth services")
    move = sub.add_parser("move", help="move the head")
    move.add_argument("--yaw", type=float, help="pan in degrees, left is positive")
    move.add_argument("--pitch", type=float, help="tilt in degrees, 5 to 85")
    move.add_argument("--speed", type=int, default=400, help="100 to 1000")
    light = sub.add_parser("lights", help="set both LED strips to a hex color")
    light.add_argument("color", help='for example "#1d63c9"')
    sub.add_parser("demo", help="look left, look right, nod, and change colors")
    sticker = sub.add_parser("sticker", help="make one of the sticker-sheet faces")
    sticker.add_argument("name", choices=[*STICKERS, "alive"])
    stickers = sub.add_parser("stickers", help="go through all nine sticker faces")
    stickers.add_argument("--hold", type=float, default=2.5, help="seconds to hold each face")
    cheer = sub.add_parser("cheerlights", help="glow the current CheerLights color and nod when it changes")
    cheer.add_argument("--interval", type=float, default=15.0, help="seconds between checks (ThingSpeak's free rate)")
    args = parser.parse_args()

    device = await find(args.timeout)
    print(f"found {device.name or 'StackChan'} at {device.address}")
    if args.command == "cheerlights":
        await follow_cheerlights(device, args.interval)
        return
    async with BleakClient(device) as client:
        if args.command == "scan":
            for service in client.services:
                print(f"service {service.uuid}")
                for ch in service.characteristics:
                    print(f"  {ch.uuid} {','.join(ch.properties)}")
        elif args.command == "move":
            await send(client, MOTION, motion(args.yaw, args.pitch, args.speed))
        elif args.command == "lights":
            await send(client, RGB, lights(args.color))
        elif args.command == "sticker":
            await show_sticker(client, args.name)
        elif args.command == "stickers":
            for name in STICKERS:
                await show_sticker(client, name)
                await asyncio.sleep(args.hold)
            await show_sticker(client, "neutral")
        elif args.command == "demo":
            steps = [
                (motion(0, 30), lights("#1d63c9")),
                (motion(40, 30), lights("#2fa84f")),
                (motion(-40, 30), lights("#e0a020")),
                (motion(0, 60), None),
                (motion(0, 20), None),
                (motion(0, 30), lights("#1d63c9")),
            ]
            for move_msg, light_msg in steps:
                await send(client, MOTION, move_msg)
                if light_msg:
                    await send(client, RGB, light_msg)
                await asyncio.sleep(1.2)


if __name__ == "__main__":
    asyncio.run(main())
