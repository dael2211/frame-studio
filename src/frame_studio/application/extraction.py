"""Extraction run of one video, for the review.

The run decodes the source, applies the rule of each section, adds the single frames, applies
the filters and writes each frame as JPEG. The run is a cache record. The accepted frame list
goes into the selection file.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..domain import gates, metrics, rules, selection, spread
from .library import Library
from .ports import Decoder, Progress, ProxyStore, RunStore
from .selections import Selections, frame_times

MAX_FRAMES = 5000
SIGNAL_THREADS = 6
PROGRESS_EVERY = 25

FrameWriter = Callable[[int, np.ndarray], str]


class ExtractionError(ValueError):
    pass


def run_sha(vid: str, selections_sha: str, filters: dict) -> str:
    return hashlib.sha256(json.dumps([vid, selections_sha, filters], sort_keys=True).encode()).hexdigest()


def canon_filters(filters: dict | None) -> dict:
    f = filters or {}
    return {"min_sharpness": float(f.get("min_sharpness") or 0.0), "drop_dead": bool(f.get("drop_dead"))}


@dataclass
class _Plan:
    """What the decode pass does for each frame."""

    wanted: dict[int, list[str]] = field(default_factory=dict)
    change: dict[str, tuple[gates.ChangeGate, int, int]] = field(default_factory=dict)
    sharpest: dict[str, tuple[gates.SharpestPerBin, int, int]] = field(default_factory=dict)
    spreads: dict[str, tuple[dict, int, int]] = field(default_factory=dict)
    last: int = -1

    @classmethod
    def of(cls, vid: str, sels: list[dict], times: list[float]) -> _Plan:
        p = cls(last=max(s.get("end_frame", s.get("frame_index")) for s in sels))
        for s in sels:
            if s["kind"] == "frame":
                p.wanted.setdefault(s["frame_index"], []).append(s["id"])
                continue
            r, a, b = s["rule"], s["start_frame"], s["end_frame"]
            if r["method"] in ("motion_gated", "scene_change"):
                p.change[s["id"]] = (gates.ChangeGate(r), a, b)
            elif r["method"] == "sharpest_per_bin":
                p.sharpest[s["id"]] = (gates.SharpestPerBin(r, times, a, b), a, b)
            elif r["method"] == "sharp_colour_spread":
                p.spreads[s["id"]] = (r, a, b)
            else:
                for i in rules.planned(r, rules.Span(a, b, times), f"{vid}:{s['id']}"):
                    p.wanted.setdefault(i, []).append(s["id"])
        return p

    def in_spread(self, index: int) -> bool:
        return any(a <= index <= b for _, a, b in self.spreads.values())


class _Collector:
    """The kept frames: metrics, filter result and JPEG file of each frame."""

    def __init__(self, filters: dict, times: list[float], write: FrameWriter):
        self.filters, self.times, self.write = filters, times, write
        self.kept: dict[int, dict] = {}

    def keep(self, index: int, bgr: np.ndarray, sources: list[str]) -> None:
        if index in self.kept:
            self.kept[index]["selections"] = sorted(set(self.kept[index]["selections"]) | set(sources))
            return
        if len(self.kept) >= MAX_FRAMES:
            raise ExtractionError(f"more than {MAX_FRAMES} frames. Use a sparser rule")
        sharp = metrics.sharpness(bgr)
        lit = metrics.lit_fraction(bgr) if self.filters["drop_dead"] else None
        reject = (
            "blur"
            if sharp < self.filters["min_sharpness"]
            else "dead"
            if lit is not None and lit < metrics.DEAD_LIT_FRACTION
            else ""
        )
        self.kept[index] = {
            "frame_index": index,
            "t_s": round(self.times[index], 3),
            "selections": sorted(set(sources)),
            "sharpness": round(sharp, 2),
            "lit_frac": None if lit is None else round(lit, 4),
            "rejected": reject,
            "file": self.write(index, bgr),
        }

    def frames(self) -> list[dict]:
        return sorted(self.kept.values(), key=lambda f: f["frame_index"])


class Extraction:
    def __init__(
        self,
        *,
        library: Library,
        selections: Selections,
        proxies: ProxyStore,
        decoder: Decoder,
        runs: RunStore,
        writer: Callable[[Path], FrameWriter],
    ):
        self.library, self.selections, self.proxies = library, selections, proxies
        self.decoder, self.runs, self.writer = decoder, runs, writer

    def _times(self, vid: str, strict: bool) -> list[float]:
        meta = self.proxies.meta(vid)
        if meta is None:
            raise ExtractionError("no proxy. Build it first")
        if strict and meta["index_check"] == "mismatch":
            raise ExtractionError("the proxy frame count is not the frame count of the catalog")
        return frame_times(meta)

    def plan(self, vid: str) -> dict[str, int | None]:
        """Frame count of each selection without a decode. None: a rule in DECODED."""
        video = self.library.get(vid)
        times = self._times(vid, strict=False)
        out: dict[str, int | None] = {}
        for s in self.selections.load(video)["selections"]:
            if s["kind"] == "frame":
                out[s["id"]] = 1
            elif s["rule"]["method"] in rules.DECODED:
                out[s["id"]] = None
            else:
                span = rules.Span(s["start_frame"], s["end_frame"], times)
                out[s["id"]] = len(rules.planned(s["rule"], span, f"{vid}:{s['id']}"))
        return out

    def run(self, vid: str, filters: dict | None, progress: Progress) -> dict:
        """Decode, select, filter and write the frames. Keep the run in the run store."""
        video = self.library.get(vid)
        sels = self.selections.load(video)["selections"]
        if not sels:
            raise ExtractionError("the video has no selections")
        times = self._times(vid, strict=True)
        filters = canon_filters(filters)
        sel_sha = selection.selections_sha(sels)
        work = self.runs.work_dir(vid)
        src = Path(video.path)
        job = _Pass(
            self.decoder,
            src,
            self.decoder.probe(src),
            video.name,
            times,
            _Plan.of(vid, sels, times),
            _Collector(filters, times, self.writer(work)),
            progress,
        )
        signals = _decode_pass(job)
        if job.plan.spreads:
            _spread_pass(job, signals, self._key_flags(src, times))
        frames = job.out.frames()
        record = {
            "vid": vid,
            "video": video.name,
            "run_sha256": run_sha(vid, sel_sha, filters),
            "selections_sha256": sel_sha,
            "filters": filters,
            "created_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "counts": {
                "candidates": len(frames),
                "rejected_blur": sum(f["rejected"] == "blur" for f in frames),
                "rejected_dead": sum(f["rejected"] == "dead" for f in frames),
            },
            "per_selection": {s["id"]: sum(s["id"] in f["selections"] for f in frames) for s in sels},
            "frames": frames,
        }
        self.runs.keep(vid, record, work)
        return record

    def _key_flags(self, src: Path, times: list[float]) -> list[bool]:
        keys = self.decoder.key_flags(src)
        if len(keys) != len(times):
            raise ExtractionError(
                f"{len(keys)} packets, {len(times)} frames: sharp_colour_spread needs one packet per frame"
            )
        return keys


@dataclass
class _Pass:
    """Inputs and outputs of the decode passes of one run."""

    decoder: Decoder
    src: Path
    info: dict
    name: str
    times: list[float]
    plan: _Plan
    out: _Collector
    progress: Progress

    def frames(self) -> Iterator[tuple[int, np.ndarray]]:
        return enumerate(self.decoder.frames(self.src, self.info["width"], self.info["height"]))


def _decode_pass(job: _Pass) -> dict[int, tuple]:
    """One pass in decode order. Return the spread signals of the frames in spread sections."""
    plan, out = job.plan, job.out
    signals: dict[int, tuple] = {}
    pending: deque = deque()
    index = -1
    with ThreadPoolExecutor(SIGNAL_THREADS) as pool:
        for index, bgr in job.frames():
            if index > plan.last:
                break
            if index % PROGRESS_EVERY == 0:
                job.progress(index, plan.last + 1, job.name)
            sources = list(plan.wanted.get(index, []))
            sources += [sid for sid, (gate, a, b) in plan.change.items() if a <= index <= b and gate.consider(bgr)]
            if sources:
                out.keep(index, bgr, sources)
            for gate, a, b in plan.sharpest.values():
                if a <= index <= b:
                    gate.consider(index, bgr)
            if plan.in_spread(index):
                pending.append((index, pool.submit(spread.frame_signals, bgr)))
                while len(pending) > 4 * SIGNAL_THREADS:
                    i, fut = pending.popleft()
                    signals[i] = fut.result()
        signals.update((i, fut.result()) for i, fut in pending)
    if index < plan.last:
        raise ExtractionError(f"{job.name}: decoded {index + 1} frames, the selections need frame {plan.last}")
    for sid, (gate, _, _) in plan.sharpest.items():
        for i, bgr in gate.frames():
            out.keep(i, bgr, [sid])
    return signals


def _spread_pass(job: _Pass, signals: dict[int, tuple], keys: list[bool]) -> None:
    """Second pass: write the frames that the sharp_colour_spread sections select."""
    picked: dict[int, list[str]] = {}
    for sid, (rule, a, b) in job.plan.spreads.items():
        for i in spread.select(rule, spread.Section(a, b), signals, job.times, keys):
            picked.setdefault(i, []).append(sid)
    last = max(picked, default=-1)
    for index, bgr in job.frames():
        if index > last:
            break
        if index % PROGRESS_EVERY == 0:
            job.progress(index, last + 1, f"{job.name}: selected frames")
        if index in picked:
            job.out.keep(index, bgr, picked[index])
