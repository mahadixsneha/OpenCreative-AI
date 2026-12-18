"""Configuration handling.

Settings come from (lowest to highest priority):
1. Built-in defaults
2. ``config.json`` inside the OpenCreative home directory
3. ``OPENCREATIVE_*`` environment variables

Secrets (API keys) are never stored in ``config.json`` by this module;
they belong in environment variables or the provider credential store
added in Phase 3. ``masked()`` is safe to print/log.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


def default_home() -> Path:
    env = os.environ.get("OPENCREATIVE_HOME")
    if env:
        return Path(env).expanduser()
    # Termux: $HOME is already app-private storage, so ~/.opencreative is safe.
    return Path.home() / ".opencreative"


def is_termux() -> bool:
    return bool(os.environ.get("TERMUX_VERSION")) or "com.termux" in os.environ.get("PREFIX", "")


@dataclass
class Settings:
    home: Path = field(default_factory=default_home)
    host: str = "127.0.0.1"  # never bind publicly by default
    port: int = 8000
    log_level: str = "INFO"
    low_memory: bool = False
    language: str = "bn"  # Bengali first, English supported

    @property
    def data_dir(self) -> Path:
        return self.home / "data"

    @property
    def projects_dir(self) -> Path:
        return self.home / "projects"

    @property
    def logs_dir(self) -> Path:
        return self.home / "logs"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "opencreative.db"

    @property
    def config_path(self) -> Path:
        return self.home / "config.json"

    def ensure_dirs(self) -> None:
        for d in (self.home, self.data_dir, self.projects_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)

    def save(self) -> Path:
        self.ensure_dirs()
        payload = asdict(self)
        payload["home"] = str(self.home)
        self.config_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return self.config_path

    def masked(self) -> dict:
        """Config view safe for display/logs (no secret fields exist here)."""
        payload = asdict(self)
        payload["home"] = str(self.home)
        payload["db_path"] = str(self.db_path)
        payload["termux"] = is_termux()
        return payload


def load_settings(home: Path | None = None) -> Settings:
    settings = Settings(home=home or default_home())
    cfg = settings.config_path
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        for key in ("host", "port", "log_level", "low_memory", "language"):
            if key in data:
                setattr(settings, key, data[key])
    # Environment overrides
    if os.environ.get("OPENCREATIVE_HOST"):
        settings.host = os.environ["OPENCREATIVE_HOST"]
    if os.environ.get("OPENCREATIVE_PORT"):
        try:
            settings.port = int(os.environ["OPENCREATIVE_PORT"])
        except ValueError:
            pass
    if os.environ.get("OPENCREATIVE_LOG_LEVEL"):
        settings.log_level = os.environ["OPENCREATIVE_LOG_LEVEL"].upper()
    if os.environ.get("OPENCREATIVE_LOW_MEMORY") in ("1", "true", "yes"):
        settings.low_memory = True
    if is_termux() and "OPENCREATIVE_LOW_MEMORY" not in os.environ:
        settings.low_memory = True
    return settings
