"""Use cases of the selection file: read, save the selections, accept a reviewed run."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from ..domain import selection
from ..domain.video import Video
from .ports import ProxyStore, SelectionStore


class SelectionsError(ValueError):
    pass


def now_utc() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def frame_times(meta: dict) -> list[float]:
    """Source time of each frame: the packet times, or frame / fps when the counts disagree."""
    if meta.get("source_pts"):
        return meta["source_pts"]
    return [round(i / meta["proxy_fps"], 6) for i in range(meta["n_frames"])]


class Selections:
    def __init__(self, store: SelectionStore, proxies: ProxyStore, author: str, labels: list[str]):
        self.store = store
        self.proxies = proxies
        self.author = author
        self.labels = labels

    def load(self, video: Video) -> dict:
        return self.store.load(video)

    def path(self, video: Video) -> Path:
        return self.store.path(video)

    def summary(self, video: Video) -> dict:
        try:
            data = self.store.load(video)
        except selection.SelectionError as exc:
            return {"sections": 0, "frames": 0, "status": "error", "error": str(exc)}
        sel, ex = data["selections"], data.get("extraction") or {}
        return {
            "sections": sum(s["kind"] == "section" for s in sel),
            "frames": sum(s["kind"] == "frame" for s in sel),
            "status": selection.status(data),
            "accepted": (ex.get("counts") or {}).get("accepted"),
            "accepted_utc": ex.get("accepted_utc"),
        }

    def save(self, video: Video, items: list[dict]) -> dict:
        """Replace the selections. Keep the accepted extraction."""
        meta = self.proxies.meta(video.vid)
        if meta is None:
            raise SelectionsError("no proxy, so the frame count is not known")
        if meta["index_check"] == "mismatch":
            raise SelectionsError(
                f"the proxy has {meta['n_frames']} frames, the catalog records "
                f"{meta['expected_frames']}. Frame numbers do not agree"
            )
        times = frame_times(meta)
        data = self.store.load(video)
        clean = [selection.clean(item, meta["n_frames"], times, self.labels) for item in items]
        data["selections"] = selection.merge(data["selections"], clean, self.author, now_utc())
        self.store.save(video, data)
        return data

    def accept(self, video: Video, run: dict, excluded: dict[int, str]) -> Path:
        data = self.store.load(video)
        data["extraction"] = selection.accept(data, run, excluded, self.author, now_utc())
        return self.store.save(video, data)
