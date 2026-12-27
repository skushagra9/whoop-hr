#!/bin/zsh
# Convenience launcher: activates the venv and streams live heart rate.
# Usage:  ./run.sh          (scan + stream)
#         ./run.sh --scan   (just list nearby devices)
cd "$(dirname "$0")"
source .venv/bin/activate
python whoop_hr.py "$@"
