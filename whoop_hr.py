#!/usr/bin/env python3
"""
Read live heart rate from a WHOOP band over Bluetooth and print it.

This uses the STANDARD Bluetooth Heart Rate Service, which the WHOOP band
exposes when you turn on "Broadcast Heart Rate" in the WHOOP app. No
reverse-engineering: we read it the same way any app reads a chest strap.

Step 1 of the project: just get the live number onto the screen.
Later steps (auto-pause music when asleep, control the AC) hook into the
same `on_heart_rate` callback below.

Usage:
    python whoop_hr.py            # scan, pick a device, stream HR
    python whoop_hr.py --scan     # just list nearby HR devices and exit
    python whoop_hr.py <address>  # connect straight to a known device id
"""

import asyncio
import sys
from datetime import datetime

from bleak import BleakScanner, BleakClient

# Official Bluetooth SIG numbers. Same on every heart rate sensor.
HEART_RATE_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
HEART_RATE_MEASUREMENT = "00002a37-0000-1000-8000-00805f9b34fb"

SCAN_SECONDS = 10


def parse_heart_rate(data: bytearray) -> int:
    """Pull the BPM out of a Heart Rate Measurement packet.

    Byte 0 is a flags byte. Its lowest bit says whether the heart rate
    value is 1 byte (0) or 2 bytes (1). The value follows immediately.
    """
    flags = data[0]
    if flags & 0x01:
        return int.from_bytes(data[1:3], "little")  # 16-bit value
    return data[1]  # 8-bit value


def on_heart_rate(_sender, data: bytearray) -> None:
    """Called every time the band sends a new reading (about once a second).

    This is the one place to add actions later: compare against your
    sleeping baseline, pause music, nudge the AC, and so on.
    """
    bpm = parse_heart_rate(data)
    now = datetime.now().strftime("%H:%M:%S")
    print(f"[{now}]  {bpm} bpm")


async def find_device(explicit_address: str | None):
    """Return a device id to connect to, scanning if one was not given."""
    if explicit_address:
        return explicit_address

    print(f"Scanning {SCAN_SECONDS}s for heart rate broadcasters...")
    print("(Make sure 'Broadcast Heart Rate' is ON in the WHOOP app.)\n")

    found = await BleakScanner.discover(timeout=SCAN_SECONDS, return_adv=True)

    # Prefer devices advertising the heart rate service; also catch anything
    # named WHOOP in case it does not advertise the service while idle.
    candidates = []
    for address, (device, adv) in found.items():
        services = [s.lower() for s in (adv.service_uuids or [])]
        name = (adv.local_name or device.name or "").strip()
        is_hr = HEART_RATE_SERVICE in services
        is_whoop = "whoop" in name.lower()
        if is_hr or is_whoop:
            candidates.append((address, name or "(no name)", is_hr))

    if not candidates:
        print("No heart rate device found.")
        print("- Turn ON 'Broadcast Heart Rate' in the WHOOP app, then retry.")
        print("- Keep the band close to the laptop.")
        return None

    print("Found:")
    for i, (addr, name, is_hr) in enumerate(candidates):
        tag = "heart-rate service" if is_hr else "name match"
        print(f"  [{i}] {name}  ({tag})  {addr}")

    if len(candidates) == 1:
        print(f"\nUsing the only match: {candidates[0][1]}\n")
        return candidates[0][0]

    choice = input("\nPick a number: ").strip()
    try:
        return candidates[int(choice)][0]
    except (ValueError, IndexError):
        print("Not a valid choice.")
        return None


async def stream(address: str) -> None:
    print(f"Connecting to {address} ...")
    async with BleakClient(address) as client:
        print("Connected. Live heart rate (Ctrl+C to stop):\n")
        await client.start_notify(HEART_RATE_MEASUREMENT, on_heart_rate)
        # Stay connected and let notifications arrive until interrupted.
        while client.is_connected:
            await asyncio.sleep(1)
    print("\nDisconnected.")


async def main() -> None:
    arg = sys.argv[1] if len(sys.argv) > 1 else None

    if arg == "--scan":
        await find_device(None)
        return

    address = await find_device(arg if arg and arg != "--scan" else None)
    if not address:
        sys.exit(1)

    try:
        await stream(address)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")
