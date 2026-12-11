"""State of the dataset versions written by frame-studio: <root>/<key>.json.

The record of a version is in the stage repo. This file keeps only the paths and the steps done.
"""

from __future__ import annotations

from pathlib import Path

from ...adapters.files import read_json, write_json
from ...adapters.jobs import now_utc

STEPS = ("prepare", "repro", "publish")


class Versions:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def save(self, key: str, written: dict, note: str) -> dict:
        data = {"key": key, "written": written, "note": note, "created_utc": now_utc(), "done": {}}
        write_json(self._path(key), data)
        return data

    def load(self, key: str) -> dict:
        data = read_json(self._path(key))
        if data is None:
            raise KeyError(f"no dataset version {key} from frame-studio")
        return data

    def mark_done(self, key: str, step: str) -> None:
        data = self.load(key)
        data["done"][step] = now_utc()
        write_json(self._path(key), data)

    def all(self) -> list[dict]:
        if not self.root.is_dir():
            return []
        return sorted((read_json(p) for p in self.root.glob("*.json")), key=lambda d: d["created_utc"], reverse=True)


def next_step(data: dict) -> str | None:
    return next((s for s in STEPS if s not in data["done"]), None)
