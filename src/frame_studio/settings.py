"""Settings from frame-studio.yaml. Path: argument, FRAME_STUDIO_CONFIG, or the current folder."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ENV = "FRAME_STUDIO_CONFIG"
DEFAULT_FILE = "frame-studio.yaml"
REQUIRED = ("cache_dir", "author")


class SettingsError(RuntimeError):
    pass


def expand(value) -> Path:
    return Path(os.path.expandvars(str(value))).expanduser().resolve()


def _tool(value) -> str:
    """A path is expanded; a bare program name is kept for the PATH lookup."""
    text = str(value)
    return str(expand(text)) if "/" in text or text.startswith("~") else text


@dataclass(frozen=True)
class Settings:
    path: Path
    cache_dir: Path
    author: str
    folders: list[Path] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    host: str = "127.0.0.1"
    port: int = 8765
    tools: dict[str, str] = field(default_factory=dict)
    plugins: dict[str, dict] = field(default_factory=dict)


def config_path(path: Path | None = None) -> Path:
    return Path(path or os.environ.get(ENV) or DEFAULT_FILE).resolve()


def load(path: Path | None = None) -> Settings:
    path = config_path(path)
    if not path.is_file():
        raise SettingsError(f"{path} does not exist. Copy frame-studio.example.yaml and set the values")
    raw = yaml.safe_load(path.read_text()) or {}
    missing = [k for k in REQUIRED if not raw.get(k)]
    if missing:
        raise SettingsError(f"{path}: {', '.join(missing)} not set")
    settings = Settings(
        path=path,
        cache_dir=expand(raw["cache_dir"]),
        author=str(raw["author"]),
        folders=[expand(p) for p in raw.get("folders") or []],
        labels=[str(x) for x in raw.get("labels") or []],
        host=str(raw.get("host", "127.0.0.1")),
        port=int(raw.get("port", 8765)),
        tools={k: _tool(v) for k, v in (raw.get("tools") or {}).items() if v},
        plugins={str(k): dict(v or {}) for k, v in (raw.get("plugins") or {}).items()},
    )
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    return settings
