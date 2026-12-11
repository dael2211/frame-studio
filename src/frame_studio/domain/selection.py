"""Selection file of one video: sections with a rule, single frames, notes, the accepted extraction.

Frame numbers are decode counts. Times are source presentation times in seconds.
`selections_sha256` hashes the frame fields (id, kind, frames, rule). A change of these fields
after an acceptance makes the file stale. A change of a note or a label does not.
"""

from __future__ import annotations

import hashlib
import json
import re

from . import rules
from .video import Video

SCHEMA = "frame-studio/selections/2"
FRAME_INDEX = "decode count"
ID_RE = re.compile(r"^[sf]\d{3,}$")
FRAME_KEYS = ("id", "kind", "start_frame", "end_frame", "frame_index", "rule")
STAMP_KEYS = ("author", "created_utc", "updated_utc")


class SelectionError(ValueError):
    pass


def empty(video: Video) -> dict:
    return {
        "schema": SCHEMA,
        "video": {"md5": video.vid, "name": video.name, **video.selection_head},
        "frame_index": FRAME_INDEX,
        "selections": [],
        "extraction": None,
    }


def check_file(data: dict, video: Video, where: str) -> dict:
    """Refuse a file of another schema or another video. Add the missing keys."""
    if data.get("schema") != SCHEMA:
        raise SelectionError(f"{where}: schema is not {SCHEMA}")
    if (data.get("video") or {}).get("md5") != video.vid:
        raise SelectionError(f"{where}: md5 in the file is not the md5 of the video")
    data.setdefault("selections", [])
    data.setdefault("extraction", None)
    return data


def selections_sha(selections: list[dict]) -> str:
    core = [{k: s[k] for k in FRAME_KEYS if k in s} for s in sorted(selections, key=lambda s: s["id"])]
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()


def status(data: dict) -> str:
    """none: no acceptance; accepted: the acceptance is current; stale: frame fields changed since."""
    ex = data.get("extraction")
    if not ex:
        return "none"
    return "accepted" if ex.get("selections_sha256") == selections_sha(data["selections"]) else "stale"


def clean(item: dict, n_frames: int, times: list[float], labels: list[str]) -> dict:
    """One selection from the UI, checked against the frame count and the label list."""
    sid, kind = str(item.get("id", "")), item.get("kind")
    if not ID_RE.match(sid) or kind not in ("section", "frame") or (kind == "section") != sid.startswith("s"):
        raise SelectionError(f"selection id {sid!r}: use s001 for a section, f001 for a single frame")
    out: dict = {"id": sid, "kind": kind}
    try:
        if kind == "section":
            out.update(_section(sid, item, n_frames, times, labels))
        else:
            f = int(item["frame_index"])
            if not 0 <= f < n_frames:
                raise SelectionError(f"{sid}: frame {f} is not in 0-{n_frames - 1}")
            out.update(frame_index=f, t_s=round(times[f], 3))
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, SelectionError):
            raise
        raise SelectionError(f"{sid}: {exc}") from None
    note = str(item.get("note") or "").strip()
    if note:
        out["note"] = note
    return out


def _section(sid: str, item: dict, n_frames: int, times: list[float], labels: list[str]) -> dict:
    s, e = int(item["start_frame"]), int(item["end_frame"])
    if not 0 <= s <= e < n_frames:
        raise SelectionError(f"{sid}: frames {s}-{e} are not in 0-{n_frames - 1}, or start > end")
    out: dict = {"start_frame": s, "end_frame": e, "start_s": round(times[s], 3), "end_s": round(times[e], 3)}
    label = str(item.get("label") or "").strip()
    if label and labels and label not in labels:
        raise SelectionError(f"{sid}: label {label!r} is not in the label list {labels}")
    if label:
        out["label"] = label
    out["rule"] = rules.validate(item.get("rule"))
    return out


def merge(before: list[dict], items: list[dict], author: str, stamp: str) -> list[dict]:
    """New selection list. An unchanged id keeps its author and time; a changed id gets updated_utc."""
    old = {x["id"]: x for x in before}
    out, ids = [], set()
    for item in items:
        if item["id"] in ids:
            raise SelectionError(f"selection id {item['id']} is not unique")
        ids.add(item["id"])
        prev = old.get(item["id"])
        sel = {
            **item,
            "author": prev.get("author", author) if prev else author,
            "created_utc": prev.get("created_utc", stamp) if prev else stamp,
        }
        if prev and _content(sel) != _content(prev):
            sel["updated_utc"] = stamp
        elif prev and prev.get("updated_utc"):
            sel["updated_utc"] = prev["updated_utc"]
        out.append(sel)
    return sorted(out, key=lambda s: (s.get("start_frame", s.get("frame_index")), s["id"]))


def _content(sel: dict) -> dict:
    return {k: v for k, v in sel.items() if k not in STAMP_KEYS}


def accept(data: dict, run: dict, excluded: dict[int, str], author: str, stamp: str) -> dict:
    """The extraction record of a reviewed run: included frames, excluded frames with the reason."""
    if run["selections_sha256"] != selections_sha(data["selections"]):
        raise SelectionError("the selections changed after this extraction. Extract again")
    frames, dropped = [], []
    for f in run["frames"]:
        entry = {"frame_index": f["frame_index"], "selections": f["selections"], "sharpness": f["sharpness"]}
        reason = excluded.get(f["frame_index"])
        if reason is None:
            frames.append(entry)
        else:
            dropped.append({**entry, "reason": reason or "excluded in review"})
    if not frames:
        raise SelectionError("the review excludes every frame. Nothing to accept")
    return {
        "run": run["run_sha256"],
        "selections_sha256": run["selections_sha256"],
        "filters": run["filters"],
        "accepted_by": author,
        "accepted_utc": stamp,
        "counts": {"candidates": len(run["frames"]), "accepted": len(frames), "excluded": len(dropped)},
        "frames": frames,
        "excluded": dropped,
    }
