#!/data/data/com.termux/files/usr/bin/bash
# OpenCreative AI — Termux installer. Safe to re-run.
set -e
cd "$(dirname "$0")/.."

if ! command -v python >/dev/null 2>&1; then
  echo "Installing Python and FFmpeg..."
  pkg update -y && pkg install -y python ffmpeg
fi
command -v ffmpeg >/dev/null 2>&1 || pkg install -y ffmpeg

python -m pip install --upgrade pip
python -m pip install -e .
echo
echo "Installed. Now run:"
echo "  opencreative setup"
echo "  opencreative doctor"
