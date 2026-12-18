"""Media validation — generated files are verified, never trusted blindly."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class MediaError(Exception):
    pass


_SIGNATURES = [
    (b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpeg"),
    (b"GIF8", "gif"), (b"RIFF", "webp/wav"), (b"ID3", "mp3"),
    (b"\xff\xfb", "mp3"), (b"OggS", "ogg"), (b"fLaC", "flac"),
]


def sniff_format(data: bytes) -> str | None:
    for sig, name in _SIGNATURES:
        if data.startswith(sig):
            if name == "webp/wav":
                return "webp" if data[8:12] == b"WEBP" else "wav"
            return name
    if len(data) > 12 and data[4:8] == b"ftyp":
        return "mp4"
    return None


def validate_media_file(path: Path, kinds: tuple[str, ...] | None = None) -> dict:
    if not path.is_file():
        raise MediaError(f"file does not exist: {path}")
    size = path.stat().st_size
    if size == 0:
        raise MediaError(f"file is empty: {path}")
    with path.open("rb") as fh:
        fmt = sniff_format(fh.read(32))
    if fmt is None:
        raise MediaError(f"unrecognized media format: {path}")
    if kinds and fmt not in kinds:
        raise MediaError(f"expected {kinds}, got {fmt}: {path}")
    return {"path": str(path), "format": fmt, "bytes": size}


def probe(path: Path) -> dict:
    """ffprobe metadata (duration, streams). Raises MediaError if invalid."""
    exe = shutil.which("ffprobe")
    if not exe:
        raise MediaError("ffprobe not found — install FFmpeg")
    out = subprocess.run(
        [exe, "-v", "error", "-show_entries", "format=duration",
         "-show_entries", "stream=codec_type,width,height",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise MediaError(f"ffprobe failed for {path}: {out.stderr.strip()[:200]}")
    import json
    data = json.loads(out.stdout or "{}")
    duration = float(data.get("format", {}).get("duration") or 0)
    streams = data.get("streams", [])
    return {"path": str(path), "duration_seconds": duration,
            "streams": streams,
            "width": next((s["width"] for s in streams if s.get("width")), None),
            "height": next((s["height"] for s in streams if s.get("height")), None)}
