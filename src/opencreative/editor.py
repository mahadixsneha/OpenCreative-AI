"""Automatic video editor (Phase 8) — FFmpeg with safe argument lists.

Every command is built as an argument list (never a shell string from user
input), inputs are validated, and outputs are probed before success is
reported. Also: audio mixing (Phase 7) and subtitle generation.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .media import MediaError, probe, validate_media_file


class EditorError(Exception):
    pass


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise EditorError("ffmpeg not found — install it (Termux: pkg install ffmpeg)")
    return exe


def _run(args: list[str]) -> None:
    out = subprocess.run([_ffmpeg(), "-y", "-v", "error", *args],
                         capture_output=True, text=True, timeout=1800)
    if out.returncode != 0:
        raise EditorError(f"ffmpeg failed: {out.stderr.strip()[:400]}")


def _finish(path: Path) -> dict:
    validate_media_file(path, kinds=("mp4", "mp3", "wav", "ogg"))
    info = probe(path)
    if info["duration_seconds"] <= 0:
        raise EditorError(f"output has no duration: {path}")
    return info


def merge_clips(clips: list[Path], output: Path, width: int = 720, height: int = 1280) -> dict:
    if len(clips) < 2:
        raise EditorError("merge needs at least 2 clips")
    for clip in clips:
        validate_media_file(clip, kinds=("mp4",))
    args: list[str] = []
    for clip in clips:
        args += ["-i", str(clip)]
    filters = "".join(
        f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30[v{i}];"
        for i in range(len(clips)))
    filters += "".join(f"[v{i}]" for i in range(len(clips)))
    filters += f"concat=n={len(clips)}:v=1:a=0[vout]"
    args += ["-filter_complex", filters, "-map", "[vout]",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output)]
    _run(args)
    return _finish(output)


def trim_clip(clip: Path, output: Path, start: float = 0, duration: float | None = None) -> dict:
    validate_media_file(clip, kinds=("mp4", "mp3", "wav"))
    args = ["-ss", str(start), "-i", str(clip)]
    if duration:
        args += ["-t", str(duration)]
    args += ["-c", "copy", str(output)]
    _run(args)
    return _finish(output)


def resize_video(clip: Path, output: Path, width: int, height: int) -> dict:
    validate_media_file(clip, kinds=("mp4",))
    _run(["-i", str(clip), "-vf",
          f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
          f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2",
          "-c:a", "copy", str(output)])
    return _finish(output)


def add_audio(video: Path, audio: Path, output: Path) -> dict:
    validate_media_file(video, kinds=("mp4",))
    validate_media_file(audio, kinds=("mp3", "wav", "ogg"))
    _run(["-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a",
          "-c:v", "copy", "-c:a", "aac", "-shortest", str(output)])
    return _finish(output)


def mix_audio(voice: Path, music: Path, output: Path, music_volume: float = 0.15,
              fade_out_seconds: float = 2.0) -> dict:
    """Voice over background music with ducked volume and fade-out."""
    validate_media_file(voice, kinds=("mp3", "wav", "ogg"))
    validate_media_file(music, kinds=("mp3", "wav", "ogg"))
    duration = probe(voice)["duration_seconds"]
    fade_start = max(0.0, duration - fade_out_seconds)
    _run(["-i", str(voice), "-i", str(music), "-filter_complex",
          f"[1:a]volume={music_volume},afade=t=out:st={fade_start}:d={fade_out_seconds}[bg];"
          "[0:a][bg]amix=inputs=2:duration=first:dropout_transition=0[aout]",
          "-map", "[aout]", str(output)])
    return _finish(output)


def normalize_audio(audio: Path, output: Path) -> dict:
    validate_media_file(audio, kinds=("mp3", "wav", "ogg"))
    _run(["-i", str(audio), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", str(output)])
    return _finish(output)


def make_srt(lines: list[tuple[float, float, str]]) -> str:
    def ts(seconds: float) -> str:
        ms = int(round(seconds * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    parts = []
    for i, (start, end, text) in enumerate(lines, 1):
        parts.append(f"{i}\n{ts(start)} --> {ts(end)}\n{text}\n")
    return "\n".join(parts)


def burn_subtitles(video: Path, srt_path: Path, output: Path) -> dict:
    validate_media_file(video, kinds=("mp4",))
    if not srt_path.is_file():
        raise EditorError(f"subtitle file not found: {srt_path}")
    # Escape path for the subtitles filter (colons/backslashes).
    escaped = str(srt_path.resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    _run(["-i", str(video), "-vf", f"subtitles='{escaped}'",
          "-c:a", "copy", str(output)])
    return _finish(output)


def add_watermark_text(video: Path, output: Path, text: str) -> dict:
    validate_media_file(video, kinds=("mp4",))
    safe = text.replace("'", "").replace(":", " ")[:60]
    _run(["-i", str(video), "-vf",
          f"drawtext=text='{safe}':fontcolor=white:fontsize=28:"
          "x=w-tw-20:y=h-th-20:box=1:boxcolor=black@0.4",
          "-c:a", "copy", str(output)])
    return _finish(output)


def render_timeline(timeline: dict, output: Path) -> dict:
    """Structured timeline: {width,height,clips:[paths],audio?,subtitles_srt?}"""
    clips = [Path(c) for c in timeline.get("clips", [])]
    if not clips:
        raise EditorError("timeline has no clips")
    width, height = timeline.get("width", 720), timeline.get("height", 1280)
    tmp = output.with_suffix(".tmp.mp4")
    if len(clips) == 1:
        resize_video(clips[0], tmp, width, height)
    else:
        merge_clips(clips, tmp, width, height)
    current = tmp
    if timeline.get("audio"):
        nxt = output.with_suffix(".audio.mp4")
        add_audio(current, Path(timeline["audio"]), nxt)
        current.unlink(missing_ok=True)
        current = nxt
    if timeline.get("subtitles_srt"):
        nxt = output.with_suffix(".subs.mp4")
        burn_subtitles(current, Path(timeline["subtitles_srt"]), nxt)
        current.unlink(missing_ok=True)
        current = nxt
    current.replace(output)
    return _finish(output)
