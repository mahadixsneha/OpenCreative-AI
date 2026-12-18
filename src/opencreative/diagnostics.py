"""``opencreative doctor`` — honest environment diagnostics."""
from __future__ import annotations

import platform
import shutil
import sqlite3
import subprocess
import sys

from .config import Settings, is_termux


def _ffmpeg_version() -> str | None:
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=10)
        first = out.stdout.splitlines()[0] if out.stdout else ""
        return first.strip() or exe
    except (OSError, subprocess.SubprocessError):
        return exe


def run_doctor(settings: Settings) -> list[dict]:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    add("python", sys.version_info >= (3, 10), platform.python_version())
    add("platform", True, f"{platform.system()} {platform.machine()}" + (" (Termux)" if is_termux() else ""))
    ff = _ffmpeg_version()
    add("ffmpeg", ff is not None, ff or "not found — install it (Termux: pkg install ffmpeg)")
    add("sqlite", True, sqlite3.sqlite_version)
    try:
        settings.ensure_dirs()
        probe = settings.data_dir / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        add("data_dir_writable", True, str(settings.data_dir))
    except OSError as exc:
        add("data_dir_writable", False, str(exc))
    usage = shutil.disk_usage(settings.home if settings.home.exists() else ".")
    free_gb = usage.free / (1024 ** 3)
    add("disk_free", free_gb > 0.2,
        f"{free_gb:.1f} GB free" + (" (low for video work)" if free_gb < 2 else ""))
    add("low_memory_mode", True, "on" if settings.low_memory else "off")
    add("dashboard_bind", settings.host == "127.0.0.1",
        f"{settings.host}:{settings.port}" + ("" if settings.host == "127.0.0.1" else " (non-local: auth required, Phase 9)"))
    return checks
