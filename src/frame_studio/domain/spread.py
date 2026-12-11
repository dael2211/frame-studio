"""Rule sharp_colour_spread: n sharp frames of a section, spread over time, brightness and colour.

Signals of each decoded frame (frame_signals):
  y      luma mean
  rg     redness: mean of red / mean of green
  sharp  variance of the Laplacian of luma, at half resolution
  blk8   blockiness: mean gradient on the 8 px grid / mean gradient off the grid (1.0 = no grid)
  lit    share of pixels with luma > 40
The keyframe flag of each frame comes from the packet table of the video.

Selection (pick):
  exclude     GOP position 0 to 2 (keyframe and the next 2 frames: encoder artefacts);
              blk8 > rolling median (90 frames) + 0.4; time step > 1.5 x the median time step;
              lit < 0.02 (no image); the first and the last 2 s of the video
  bins        n equal time bins of the section
  candidates  clean frames with sharp >= the 75th percentile of the clean frames of the bin
  pick        bin 1: the sharpest candidate. Each next bin: the candidate with the largest distance
              to the selected frames in (z-score of y, z-score of rg), z-scores over the clean frames
              of the section; a tie goes to the sharper frame; minimum gap min_gap_s to a selected
              frame. A bin without a candidate gives no frame.
"""

from __future__ import annotations

from typing import NamedTuple

import cv2
import numpy as np

GOP_HEAD = 3
BLK_WINDOW = 90
BLK_MIN_PERIODS = 20
BLK_MARGIN = 0.4
GAP_FACTOR = 1.5
DEAD_LIT = 0.02
EDGE_S = 2.0
SHARP_Q = 0.75
LIT_LUMA = 40
COLUMNS = ("y", "rg", "sharp", "blk8", "lit")
REASONS = ("gop_head", "blk8_high", "time_gap", "dead", "video_edge")


def _grid_ratio(sums: np.ndarray, step: int) -> float:
    """Mean of the gradient sums on every step-th line / mean off these lines."""
    on = np.zeros(len(sums), bool)
    on[step - 1 :: step] = True
    return float(sums[on].mean() / (sums[~on].mean() + 1e-6))


def frame_signals(bgr: np.ndarray) -> tuple[float, float, float, float, float]:
    """Signals of one BGR frame, in the order of COLUMNS."""
    gray8 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    _, g, r = cv2.mean(bgr)[:3]
    half = cv2.resize(gray8, (gray8.shape[1] // 2, gray8.shape[0] // 2), interpolation=cv2.INTER_AREA)
    sharp = float(cv2.Laplacian(half.astype(np.float32), cv2.CV_32F).var())
    g16 = gray8.astype(np.int16)
    cols = np.abs(np.diff(g16, axis=1)).sum(axis=0, dtype=np.int64)
    rows = np.abs(np.diff(g16, axis=0)).sum(axis=1, dtype=np.int64)
    blk8 = (_grid_ratio(cols, 8) + _grid_ratio(rows, 8)) / 2
    lit = cv2.countNonZero(cv2.threshold(gray8, LIT_LUMA, 255, cv2.THRESH_BINARY)[1]) / gray8.size
    return float(cv2.mean(gray8)[0]), float(r / max(g, 1e-3)), sharp, blk8, float(lit)


def gop_position(key: np.ndarray) -> np.ndarray:
    """Position of each frame after the last keyframe (0 = keyframe). Frames before the first keyframe count from 0."""
    idx = np.arange(len(key))
    start = np.maximum.accumulate(np.where(key, idx, 0))
    return idx - start


def rolling_median(x: np.ndarray, window: int, min_periods: int) -> np.ndarray:
    """Centred rolling median; NaN where the window has fewer than min_periods values."""
    lo, hi = window // 2, (window - 1) // 2
    pad = np.concatenate([np.full(lo, np.nan), x, np.full(hi, np.nan)])
    win = np.lib.stride_tricks.sliding_window_view(pad, window)
    out = np.full(len(x), np.nan)
    ok = (~np.isnan(win)).sum(axis=1) >= min_periods
    out[ok] = np.nanmedian(win[ok], axis=1)
    return out


def exclusions(
    t: np.ndarray, key: np.ndarray, blk8: np.ndarray, lit: np.ndarray, video_span: tuple[float, float]
) -> np.ndarray:
    """Boolean matrix frames x REASONS. A frame with no True is clean. video_span: first and last frame time."""
    t_first, t_last = video_span
    base = rolling_median(blk8, BLK_WINDOW, BLK_MIN_PERIODS)
    dt = np.diff(t, prepend=np.nan)
    step = np.nanmedian(dt) if len(t) > 1 else 0.0
    with np.errstate(invalid="ignore"):
        return np.column_stack(
            [
                gop_position(key) < GOP_HEAD,
                blk8 > base + BLK_MARGIN,
                dt > GAP_FACTOR * step,
                lit < DEAD_LIT,
                (t < t_first + EDGE_S) | (t > t_last - EDGE_S),
            ]
        )


def pick(t: np.ndarray, sig: np.ndarray, clean: np.ndarray, n: int, min_gap_s: float) -> list[int]:
    """Positions (into t) of the selected frames, in bin order. sig: frames x COLUMNS."""
    y, rg, sharp = sig[:, 0], sig[:, 1], sig[:, 2]
    c = np.flatnonzero(clean)
    if len(c) == 0:
        return []
    z = np.column_stack(
        [(y[c] - y[c].mean()) / (y[c].std(ddof=1) or 1.0), (rg[c] - rg[c].mean()) / (rg[c].std(ddof=1) or 1.0)]
    )
    edges = np.linspace(t[0], t[-1], n + 1)
    b = np.clip(np.searchsorted(edges, t[c], side="right") - 1, 0, n - 1)
    chosen: list[int] = []
    for k in range(n):
        m = np.flatnonzero(b == k)
        if len(m) == 0:
            continue
        m = m[sharp[c[m]] >= np.quantile(sharp[c[m]], SHARP_Q)]
        if chosen:
            gap = np.min(np.abs(t[c[m]][:, None] - t[c[chosen]][None, :]), axis=1)
            m = m[gap >= min_gap_s]
        if len(m) == 0:
            continue
        if chosen:
            dist = np.sqrt(((z[m][:, None, :] - z[chosen][None, :, :]) ** 2).sum(-1)).min(1).round(6)
            order = np.lexsort((-sharp[c[m]], -dist))
        else:
            order = np.argsort(-sharp[c[m]], kind="stable")
        chosen.append(int(m[order[0]]))
    return [int(c[i]) for i in chosen]


class Section(NamedTuple):
    start: int
    end: int


def select(rule: dict, section: Section, signals: dict[int, tuple], times: list[float], keys: list[bool]) -> list[int]:
    """Frame indices that the rule selects in the section."""
    a, b = section
    t_all = np.asarray(times)
    t = t_all[a : b + 1]
    sig = np.array([signals[i] for i in range(a, b + 1)])
    ex = exclusions(t, np.asarray(keys[a : b + 1]), sig[:, 3], sig[:, 4], (t_all[0], t_all[-1]))
    return [a + p for p in pick(t, sig, ~ex.any(axis=1), rule["n"], rule["min_gap_s"])]
