"""Extraction rules of a section [start_frame, end_frame].

Time is the source presentation time of each decoded frame.

  all                  every frame
  every_nth            every n-th frame from the start frame                n
  every_seconds        one frame each `seconds` of source time              seconds
  count                n frames, evenly spread over the section time        n
  random               n frames, uniform random                             n, seed
  random_spread        one random frame in each of n equal time bins        n, seed
  edges                every edge_nth frame in the first first_s and the    first_s, last_s,
                       last last_s seconds; every middle_nth frame between   edge_nth, middle_nth
  sharpest_per_bin     the sharpest frame in each of n equal time bins      n
  motion_gated         a frame that moved >= threshold from the last kept   motion_threshold,
                       frame                                                 min_gap_frames
  scene_change         a frame with a histogram distance >= threshold to    scene_threshold,
                       the last kept frame                                   min_gap_frames
  sharp_colour_spread  n sharp frames, spread over time, brightness and     n, min_gap_s
                       colour (see spread.py)

A rule in DECODED knows its frames only after the decode. A random rule salts its seed with the
video id and the selection id.
"""

from __future__ import annotations

import bisect
import random
from collections.abc import Callable
from typing import NamedTuple

PARAMS: dict[str, dict[str, str]] = {
    "all": {},
    "every_nth": {"n": "int"},
    "every_seconds": {"seconds": "float"},
    "count": {"n": "int"},
    "random": {"n": "int", "seed": "seed"},
    "random_spread": {"n": "int", "seed": "seed"},
    "edges": {"first_s": "float", "last_s": "float", "edge_nth": "int", "middle_nth": "int"},
    "sharpest_per_bin": {"n": "int"},
    "motion_gated": {"motion_threshold": "float", "min_gap_frames": "int"},
    "scene_change": {"scene_threshold": "float", "min_gap_frames": "int"},
    "sharp_colour_spread": {"n": "int", "min_gap_s": "float"},
}
METHODS = tuple(PARAMS)
DECODED = ("sharpest_per_bin", "motion_gated", "scene_change", "sharp_colour_spread")


class RuleError(ValueError):
    pass


def validate(rule: dict | None) -> dict:
    """Return the rule with only its parameters, as numbers. Refuse a missing or bad value."""
    method = rule.get("method") if isinstance(rule, dict) else None
    if method not in PARAMS:
        raise RuleError(f"rule method {method!r} is unknown; use one of {', '.join(METHODS)}")
    out: dict = {"method": method}
    for key, kind in PARAMS[method].items():
        try:
            value = float(rule[key]) if kind == "float" else int(rule[key])
        except (KeyError, TypeError, ValueError):
            raise RuleError(f"rule {method}: {key} is missing or not a number") from None
        if value < 0 or (kind == "int" and value < 1) or (key == "seconds" and value <= 0):
            raise RuleError(f"rule {method}: {key} = {value} is out of range")
        out[key] = value
    return out


def describe(rule: dict) -> str:
    p = rule
    return {
        "all": "every frame",
        "every_nth": f"every {p.get('n')}th frame",
        "every_seconds": f"one frame each {p.get('seconds')} s",
        "count": f"{p.get('n')} frames, evenly spread",
        "random": f"{p.get('n')} random frames (seed {p.get('seed')})",
        "random_spread": f"{p.get('n')} random frames, one per time bin (seed {p.get('seed')})",
        "edges": (
            f"every {p.get('edge_nth')}th frame in the first {p.get('first_s')} s and last "
            f"{p.get('last_s')} s, every {p.get('middle_nth')}th frame between"
        ),
        "sharpest_per_bin": f"sharpest frame in each of {p.get('n')} time bins",
        "motion_gated": f"motion gate {p.get('motion_threshold')}, min gap {p.get('min_gap_frames')} frames",
        "scene_change": f"scene change {p.get('scene_threshold')}, min gap {p.get('min_gap_frames')} frames",
        "sharp_colour_spread": (
            f"{p.get('n')} sharp frames, spread over time, brightness and colour, min gap {p.get('min_gap_s')} s"
        ),
    }[rule["method"]]


def _nearest(times: list[float], t: float, lo: int, hi: int) -> int:
    i = bisect.bisect_left(times, t, lo, hi + 1)
    if i > hi:
        return hi
    if i > lo and t - times[i - 1] <= times[i] - t:
        return i - 1
    return i


def bins(times: list[float], start: int, end: int, n: int) -> list[list[int]]:
    """n equal time bins of the section. Each bin is a list of frame indices and can be empty."""
    t0, t1 = times[start], times[end]
    width = (t1 - t0) / n if t1 > t0 else 0
    out: list[list[int]] = [[] for _ in range(n)]
    for i in range(start, end + 1):
        k = min(n - 1, int((times[i] - t0) / width)) if width else min(n - 1, (i - start) * n // (end - start + 1))
        out[k].append(i)
    return out


class Span(NamedTuple):
    """A section: frames start to end, with the source time of each frame of the video."""

    start: int
    end: int
    times: list[float]

    @property
    def frames(self) -> list[int]:
        return list(range(self.start, self.end + 1))


def _every_seconds(rule: dict, span: Span, rng: random.Random) -> list[int]:
    t0, t1, step = span.times[span.start], span.times[span.end], rule["seconds"]
    k_max = int((t1 - t0) / step + 1e-9)
    return sorted({_nearest(span.times, t0 + k * step, span.start, span.end) for k in range(k_max + 1)})


def _count(rule: dict, span: Span, rng: random.Random) -> list[int]:
    n, every = rule["n"], span.frames
    if n >= len(every):
        return every
    t0, t1 = span.times[span.start], span.times[span.end]
    return sorted({_nearest(span.times, t0 + (k + 0.5) * (t1 - t0) / n, span.start, span.end) for k in range(n)})


def _random_spread(rule: dict, span: Span, rng: random.Random) -> list[int]:
    if rule["n"] >= len(span.frames):
        return span.frames
    return sorted(rng.choice(b) for b in bins(span.times, span.start, span.end, rule["n"]) if b)


def _edges(rule: dict, span: Span, rng: random.Random) -> list[int]:
    every, times = span.frames, span.times
    t0, t1 = times[span.start], times[span.end]
    head = [i for i in every if times[i] - t0 < rule["first_s"]]
    tail = [i for i in every if t1 - times[i] < rule["last_s"] and (not head or i > head[-1])]
    middle = [i for i in every if (not head or i > head[-1]) and (not tail or i < tail[0])]
    return sorted(
        set(head[:: rule["edge_nth"]]) | set(tail[::-1][:: rule["edge_nth"]]) | set(middle[:: rule["middle_nth"]])
    )


PLANNERS: dict[str, Callable[[dict, Span, random.Random], list[int]]] = {
    "all": lambda rule, span, rng: span.frames,
    "every_nth": lambda rule, span, rng: span.frames[:: rule["n"]],
    "every_seconds": _every_seconds,
    "count": _count,
    "random": lambda rule, span, rng: sorted(rng.sample(span.frames, min(rule["n"], len(span.frames)))),
    "random_spread": _random_spread,
    "edges": _edges,
}


def planned(rule: dict, span: Span, salt: str) -> list[int]:
    """Frame indices of a section. Empty for a rule in DECODED. salt: video id and selection id."""
    planner = PLANNERS.get(rule["method"])
    return planner(rule, span, random.Random(f"{rule.get('seed', 0)}:{salt}")) if planner else []
