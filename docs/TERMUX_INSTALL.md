# Termux Installation (Android)

## Requirements
- Termux from F-Droid (the Play Store build is outdated)
- ~200 MB free storage for Python + FFmpeg
- No root, no Docker, no Node.js needed for the CLI

## Install
```bash
pkg update && pkg install python ffmpeg git
git clone <repo-url> opencreative-ai
cd opencreative-ai
bash scripts/install-termux.sh
opencreative setup
opencreative doctor
```

## Android storage access (optional)
To read/write media in shared storage:
```bash
termux-setup-storage
```
This creates `~/storage/shared`. OpenCreative keeps its own data in
`~/.opencreative` (app-private) by default; set `OPENCREATIVE_HOME` to move it.

## Notes
- Low-memory mode turns on automatically under Termux.
- The dashboard (Phase 9) will serve on `127.0.0.1:8000` for the phone browser;
  it is never exposed publicly by default.
- If Android kills Termux mid-job, job state is in SQLite — run
  `opencreative resume` after restarting.
