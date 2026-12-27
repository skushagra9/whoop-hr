#!/usr/bin/env python3
"""
Pause your music/podcast when your WHOOP heart rate says you've fallen asleep.

Builds on step 1 (whoop_hr.py). Same Bluetooth read, plus:
  - a fall-asleep detector (heart rate low + steady for a sustained window)
  - a pause action, either Spotify (desktop app) or the Mac media key

Examples:
    # Real use: pause when HR stays <= 58 bpm for 10 min, via Spotify
    python sleep_pause.py --sleep-bpm 58 --sleep-minutes 10 --pause spotify

    # Universal: use the Mac play/pause media key instead (Apple Music, YouTube, podcasts...)
    python sleep_pause.py --sleep-bpm 58 --pause mediakey

    # Test the trigger NOW while awake: fire if HR stays <= 90 for 15 seconds
    python sleep_pause.py --sleep-bpm 90 --sleep-minutes 0.25 --pause spotify

    # Just test the pause action once and exit (no heart rate needed)
    python sleep_pause.py --test-pause --pause spotify
"""

import argparse
import asyncio
import subprocess
import sys
import time
from collections import deque
from datetime import datetime

from bleak import BleakScanner, BleakClient

HEART_RATE_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
HEART_RATE_MEASUREMENT = "00002a37-0000-1000-8000-00805f9b34fb"
SCAN_SECONDS = 10

# How steady the readings must be inside the window (max - min), in bpm.
# Guards against "low but bouncing around", which is not really sleep.
STEADINESS_BPM = 8


# --------------------------- pause actions ---------------------------

def spotify_is_running() -> bool:
    out = subprocess.run(
        ["osascript", "-e", 'application "Spotify" is running'],
        capture_output=True, text=True,
    )
    return out.stdout.strip() == "true"


def spotify_state() -> str | None:
    """Return 'playing' / 'paused' / 'stopped', or None if Spotify isn't running."""
    if not spotify_is_running():
        return None
    out = subprocess.run(
        ["osascript", "-e", 'tell application "Spotify" to player state as string'],
        capture_output=True, text=True,
    )
    return out.stdout.strip() or None


def pause_spotify() -> bool:
    """Pause the Spotify desktop app. Does not launch it if it's closed."""
    if not spotify_is_running():
        print("  Spotify is not running, nothing to pause.")
        return False
    res = subprocess.run(
        ["osascript", "-e", 'tell application "Spotify" to pause'],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        print("  Spotify pause failed:", res.stderr.strip())
        return False
    return True


def press_media_key() -> bool:
    """Send the system Play/Pause media key (same as the F8 key).

    Works across almost any player. Requires the terminal app to have
    Accessibility permission (System Settings > Privacy & Security >
    Accessibility), otherwise macOS silently ignores it.
    """
    try:
        import Quartz
        from AppKit import NSEvent

        NSSystemDefined = 14
        NX_KEYTYPE_PLAY = 16

        def post(down: bool) -> None:
            flags = 0xA00 if down else 0xB00
            state = 0xA if down else 0xB
            data1 = (NX_KEYTYPE_PLAY << 16) | (state << 8)
            ev = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                NSSystemDefined, (0, 0), flags, 0, 0, None, 8, data1, -1
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev.CGEvent())

        post(True)
        post(False)
        return True
    except Exception as e:
        print("  Media key failed:", type(e).__name__, e)
        return False


def do_pause(method: str) -> bool:
    print(f"  -> pausing via {method}")
    if method == "spotify":
        return pause_spotify()
    if method == "mediakey":
        return press_media_key()
    if method == "both":
        a = pause_spotify()
        b = press_media_key()
        return a or b
    print("  Unknown pause method:", method)
    return False


# --------------------------- sleep detector ---------------------------

class SleepDetector:
    """Fire once the heart rate has stayed low AND steady, without a break,
    for the whole window.

    We track a continuous streak rather than a pruned window. The streak
    starts when a reading first comes in low, and resets the moment a reading
    goes above the threshold or the streak stops being steady. The trigger is
    simply: has the streak lasted at least `window_seconds`?
    """

    def __init__(self, sleep_bpm: int, window_seconds: float,
                 steady_bpm: int, pause_method: str):
        self.sleep_bpm = sleep_bpm
        self.window_seconds = window_seconds
        self.steady_bpm = steady_bpm
        self.pause_method = pause_method
        self.streak_start: float | None = None
        self.streak: deque[int] = deque()
        self.fired = False
        self.done = asyncio.Event()

    def _reset(self) -> None:
        self.streak_start = None
        self.streak.clear()

    def add(self, bpm: int) -> None:
        if self.fired:
            return
        now = time.monotonic()
        stamp = datetime.now().strftime("%H:%M:%S")

        in_range = bpm <= self.sleep_bpm
        if not in_range:
            self._reset()
            print(f"[{stamp}]  {bpm} bpm   (awake, streak reset)")
            return

        # Tentatively extend the streak, then check it is still steady.
        if self.streak_start is None:
            self.streak_start = now
        self.streak.append(bpm)
        if max(self.streak) - min(self.streak) > self.steady_bpm:
            # Too much variation: restart the streak from this reading.
            self.streak_start = now
            self.streak = deque([bpm])

        held = now - self.streak_start
        print(f"[{stamp}]  {bpm} bpm   (settling, {held:4.0f}s / "
              f"{self.window_seconds:.0f}s steady & low)")

        if held >= self.window_seconds:
            print(f"\n*** Asleep: HR <= {self.sleep_bpm} and steady "
                  f"(within {self.steady_bpm} bpm) for {self.window_seconds:.0f}s. "
                  f"Pausing. ***")
            do_pause(self.pause_method)
            self.fired = True
            self.done.set()


# --------------------------- bluetooth plumbing ---------------------------

async def find_whoop() -> str | None:
    print(f"Scanning {SCAN_SECONDS}s for the band (Broadcast Heart Rate must be ON)...")
    found = await BleakScanner.discover(timeout=SCAN_SECONDS, return_adv=True)
    for address, (device, adv) in found.items():
        name = (adv.local_name or device.name or "").strip()
        services = [s.lower() for s in (adv.service_uuids or [])]
        if HEART_RATE_SERVICE in services or "whoop" in name.lower():
            print(f"Found {name or '(no name)'}  {address}\n")
            return address
    print("No heart rate broadcaster found. Is Broadcast Heart Rate on?")
    return None


async def run(args) -> None:
    detector = SleepDetector(
        sleep_bpm=args.sleep_bpm,
        window_seconds=args.sleep_minutes * 60,
        steady_bpm=args.steady_bpm,
        pause_method=args.pause,
    )

    address = args.address or await find_whoop()
    if not address:
        sys.exit(1)

    print(f"Connecting to {address} ...")
    async with BleakClient(address) as client:
        print("Connected. Watching heart rate (Ctrl+C to stop).")
        print(f"Will pause ({args.pause}) when HR stays <= {args.sleep_bpm} "
              f"for {args.sleep_minutes:g} min.\n")

        def cb(_sender, data: bytearray) -> None:
            flags = data[0]
            bpm = int.from_bytes(data[1:3], "little") if flags & 0x01 else data[1]
            detector.add(bpm)

        await client.start_notify(HEART_RATE_MEASUREMENT, cb)
        await detector.done.wait()
        await client.stop_notify(HEART_RATE_MEASUREMENT)

    print("Done.")


def main() -> None:
    p = argparse.ArgumentParser(description="Pause music when WHOOP HR says you're asleep.")
    p.add_argument("address", nargs="?", help="device id (skip scanning)")
    p.add_argument("--sleep-bpm", type=int, default=58,
                   help="asleep if HR stays at/below this (default 58)")
    p.add_argument("--sleep-minutes", type=float, default=10.0,
                   help="how long HR must stay low+steady (default 10; accepts fractions)")
    p.add_argument("--steady-bpm", type=int, default=STEADINESS_BPM,
                   help=f"max bpm swing allowed within the streak (default {STEADINESS_BPM})")
    p.add_argument("--pause", choices=["spotify", "mediakey", "both"], default="spotify",
                   help="how to pause (default spotify)")
    p.add_argument("--test-pause", action="store_true",
                   help="just fire the pause action once and exit")
    args = p.parse_args()

    if args.test_pause:
        print("Testing pause action only:")
        ok = do_pause(args.pause)
        print("Result:", "OK" if ok else "did nothing / failed")
        return

    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
