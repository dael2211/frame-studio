"""Decoded rules that read the frames in decode order: one gate per section."""

from __future__ import annotations

import cv2
import numpy as np

from . import metrics, rules

ACTIVITY_WIDTH = 128


def _small_gray(bgr: np.ndarray) -> np.ndarray:
    h, w = bgr.shape[:2]
    small = cv2.resize(bgr, (ACTIVITY_WIDTH, max(1, int(h * ACTIVITY_WIDTH / max(w, 1)))), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)


def _hist(bgr: np.ndarray) -> np.ndarray:
    h = cv2.calcHist([bgr], [0, 1, 2], None, [8, 8, 8], [0, 256] * 3)
    return cv2.normalize(h, h).flatten()


class ChangeGate:
    """motion_gated: mean abs luma change to the last kept frame >= threshold.
    scene_change: Bhattacharyya distance of the colour histograms >= threshold.
    Both keep min_gap_frames between kept frames."""

    def __init__(self, rule: dict):
        self.motion = rule["method"] == "motion_gated"
        self.threshold = float(rule["motion_threshold" if self.motion else "scene_threshold"])
        self.gap = int(rule["min_gap_frames"])
        self.last: np.ndarray | None = None
        self.since_kept = 10**9

    def consider(self, bgr: np.ndarray) -> bool:
        self.since_kept += 1
        if self.since_kept < self.gap:
            return False
        if self.motion:
            cur = _small_gray(bgr)
            keep = self.last is None or float(np.abs(cur - self.last).mean()) >= self.threshold
        else:
            cur = _hist(bgr)
            keep = self.last is None or cv2.compareHist(self.last, cur, cv2.HISTCMP_BHATTACHARYYA) >= self.threshold
        if keep:
            self.last, self.since_kept = cur, 0
        return keep


class SharpestPerBin:
    """sharpest_per_bin: keeps the sharpest frame of each time bin."""

    def __init__(self, rule: dict, times: list[float], start: int, end: int):
        self.bin_of = {i: k for k, idx in enumerate(rules.bins(times, start, end, rule["n"])) for i in idx}
        self.best: dict[int, tuple[float, int, np.ndarray]] = {}

    def consider(self, index: int, bgr: np.ndarray) -> None:
        k = self.bin_of[index]
        score = metrics.sharpness(bgr)
        if k not in self.best or score > self.best[k][0]:
            self.best[k] = (score, index, bgr.copy())

    def frames(self) -> list[tuple[int, np.ndarray]]:
        return [(i, f) for _, i, f in self.best.values()]
