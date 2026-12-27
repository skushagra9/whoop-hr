# whoop-hr

Read live heart rate from a WHOOP band on your Mac, over Bluetooth.

Step 1 of the project: get the live number on screen. Later steps
(auto-pause music when asleep, nudge the AC) hook into the same
`on_heart_rate` callback in `whoop_hr.py`.

## One-time setup (already done)
- Python venv in `.venv` with `bleak` installed.

## Each time you run it
1. In the WHOOP app: turn ON **Broadcast Heart Rate**
   (usually under the band / device settings).
2. Keep the band near the laptop.
3. In Terminal:

       cd ~/whoop-hr
       ./run.sh

   Or just list nearby devices without connecting:

       ./run.sh --scan

You should see lines like:

    [16:52:03]  63 bpm
    [16:52:04]  63 bpm

Press Ctrl+C to stop.

## If no device is found
- Broadcast Heart Rate is probably still off, or the band is too far.
- First run may trigger a macOS Bluetooth permission prompt for your
  terminal app. Allow it, then run again.

---

## Step 2: pause music when you fall asleep  (`sleep_pause.py`)

Reads your live HR and pauses playback once your heart rate stays **low and
steady** for a sustained window (the fall-asleep signal).

### Real use tonight
Find your typical **sleeping** heart rate in the WHOOP app (it's lower than
your daytime resting HR), then set `--sleep-bpm` a few beats above it.

    cd ~/whoop-hr && source .venv/bin/activate

    # Spotify desktop app:
    python sleep_pause.py --sleep-bpm 55 --sleep-minutes 10 --pause spotify

    # Anything else (Apple Music, YouTube, podcasts) via the Mac media key:
    python sleep_pause.py --sleep-bpm 55 --sleep-minutes 10 --pause mediakey

    # Belt and braces: try both
    python sleep_pause.py --sleep-bpm 55 --pause both

### Flags
- `--sleep-bpm N`      asleep if HR stays at/below N (default 58)
- `--sleep-minutes M`  how long it must stay low+steady (default 10; fractions ok)
- `--steady-bpm N`     max bpm swing allowed in the streak (default 8)
- `--pause spotify|mediakey|both`
- `--test-pause`       fire the pause once and exit (no band needed)

### Test the trigger while awake
Set the threshold above your current HR and use a short window:

    python sleep_pause.py --sleep-bpm 110 --steady-bpm 25 --sleep-minutes 0.25 --pause mediakey

### Permissions
- **Spotify** path: first run asks to let your terminal control Spotify. Allow it.
- **Media key** path: needs your terminal in System Settings > Privacy &
  Security > Accessibility, or macOS silently ignores the key.
