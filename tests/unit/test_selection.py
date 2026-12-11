import numpy as np
import pytest

from frame_studio.domain import gates, selection
from frame_studio.domain.video import Video

VIDEO = Video(vid="a" * 32, name="v.mp4", path="/videos/v.mp4", bytes=1, origin="folder")
TIMES = [i / 25 for i in range(500)]
SECTION = {
    "id": "s001",
    "kind": "section",
    "start_frame": 10,
    "end_frame": 99,
    "rule": {"method": "every_nth", "n": 10},
}
FRAME = {"id": "f001", "kind": "frame", "frame_index": 200, "note": " look "}


def clean(item, labels=()):
    return selection.clean(item, len(TIMES), TIMES, list(labels))


def test_clean_adds_times_and_strips_the_note():
    assert clean(FRAME) == {"id": "f001", "kind": "frame", "frame_index": 200, "t_s": 8.0, "note": "look"}
    sec = clean(SECTION)
    assert (sec["start_s"], sec["end_s"], sec["rule"]) == (0.4, 3.96, {"method": "every_nth", "n": 10})


@pytest.mark.parametrize(
    "item",
    [
        {**FRAME, "id": "s001"},
        {**FRAME, "frame_index": 500},
        {**SECTION, "start_frame": 120},
        {**SECTION, "rule": {"method": "nope"}},
        {**SECTION, "label": "other"},
    ],
)
def test_clean_refuses_bad_items(item):
    with pytest.raises(ValueError):
        clean(item, labels=["event"])


def test_merge_keeps_author_and_marks_a_change():
    first = selection.merge([], [clean(SECTION)], "ann", "t1")
    assert first[0]["author"] == "ann" and "updated_utc" not in first[0]
    same = selection.merge(first, [clean(SECTION)], "bob", "t2")
    assert same[0]["author"] == "ann" and same[0]["created_utc"] == "t1" and "updated_utc" not in same[0]
    moved = selection.merge(first, [clean({**SECTION, "end_frame": 50})], "bob", "t3")
    assert moved[0]["updated_utc"] == "t3"
    with pytest.raises(selection.SelectionError):
        selection.merge([], [clean(FRAME), clean(FRAME)], "ann", "t1")


def test_status_follows_the_frame_fields_only():
    data = selection.empty(VIDEO)
    data["selections"] = [clean(SECTION)]
    assert selection.status(data) == "none"
    run = {
        "run_sha256": "r",
        "selections_sha256": selection.selections_sha(data["selections"]),
        "filters": {},
        "frames": [
            {"frame_index": 10, "selections": ["s001"], "sharpness": 1.0},
            {"frame_index": 20, "selections": ["s001"], "sharpness": 2.0},
        ],
    }
    data["extraction"] = selection.accept(data, run, {20: ""}, "ann", "t1")
    assert data["extraction"]["counts"] == {"candidates": 2, "accepted": 1, "excluded": 1}
    assert data["extraction"]["excluded"][0]["reason"] == "excluded in review"
    data["selections"][0]["note"] = "new note"
    assert selection.status(data) == "accepted"
    data["selections"][0]["end_frame"] = 50
    assert selection.status(data) == "stale"


def test_accept_refuses_a_changed_selection_and_an_empty_review():
    data = selection.empty(VIDEO)
    data["selections"] = [clean(FRAME)]
    run = {"run_sha256": "r", "selections_sha256": "old", "filters": {}, "frames": []}
    with pytest.raises(selection.SelectionError, match="changed"):
        selection.accept(data, run, {}, "ann", "t")
    run["selections_sha256"] = selection.selections_sha(data["selections"])
    run["frames"] = [{"frame_index": 200, "selections": ["f001"], "sharpness": 1.0}]
    with pytest.raises(selection.SelectionError, match="every frame"):
        selection.accept(data, run, {200: "blur"}, "ann", "t")


def test_check_file_refuses_another_video():
    data = selection.empty(VIDEO)
    other = Video(vid="b" * 32, name="w.mp4", path="/w.mp4", bytes=1, origin="folder")
    with pytest.raises(selection.SelectionError, match="md5"):
        selection.check_file(data, other, "w.mp4.selections.yaml")


def test_change_gate_keeps_a_frame_after_motion_and_the_gap():
    gate = gates.ChangeGate({"method": "motion_gated", "motion_threshold": 10, "min_gap_frames": 2})
    dark, bright = np.zeros((64, 64, 3), np.uint8), np.full((64, 64, 3), 200, np.uint8)
    assert [gate.consider(f) for f in (dark, dark, bright, bright, dark)] == [True, False, True, False, True]


def test_sharpest_per_bin_keeps_one_frame_per_bin():
    gate = gates.SharpestPerBin({"n": 2}, TIMES, 0, 9)
    rng = np.random.default_rng(0)
    for i in range(10):
        gate.consider(i, (rng.random((32, 32, 3)) * (255 if i in (3, 7) else 10)).astype(np.uint8))
    assert sorted(i for i, _ in gate.frames()) == [3, 7]
