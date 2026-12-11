import numpy as np

from frame_studio.domain import rules, spread

FPS = 30.0


def test_rule_is_decoded_and_validated():
    assert "sharp_colour_spread" in rules.DECODED
    r = rules.validate({"method": "sharp_colour_spread", "n": "20", "min_gap_s": "10"})
    assert r == {"method": "sharp_colour_spread", "n": 20, "min_gap_s": 10.0}


def test_gop_position_counts_from_each_keyframe():
    key = np.array([0, 0, 1, 0, 0, 0, 1, 0], bool)
    assert spread.gop_position(key).tolist() == [0, 1, 0, 1, 2, 3, 0, 1]


def test_rolling_median_needs_min_periods():
    out = spread.rolling_median(np.arange(10, dtype=float), 4, 3)
    assert np.isnan(out[0]) and out[1] == 1.0 and out[5] == 4.5  # window of frame i: i-2 to i+1


def test_exclusions_mark_gop_head_gap_dead_and_edge():
    n = 600
    t = np.arange(n) / FPS
    t[300:] += 0.5  # one time gap at frame 300
    key = np.zeros(n, bool)
    key[::30] = True
    lit = np.ones(n)
    lit[400] = 0.0
    ex = spread.exclusions(t, key, np.ones(n), lit, (t[0], t[-1]))
    reason = dict(zip(spread.REASONS, ex.T, strict=True))
    assert reason["gop_head"][[30, 31, 32]].all() and not reason["gop_head"][33]
    assert reason["time_gap"][300] and reason["time_gap"].sum() == 1
    assert reason["dead"][400] and reason["dead"].sum() == 1
    assert reason["video_edge"][0] and reason["video_edge"][-1] and not reason["video_edge"][120]


def test_pick_spreads_over_time_and_colour_and_keeps_the_gap():
    rng = np.random.default_rng(0)
    n = 20 * 60 * int(FPS)  # 20 min
    t = np.arange(n) / FPS
    sig = np.column_stack(
        [rng.uniform(40, 180, n), rng.uniform(0.95, 1.4, n), rng.uniform(1, 10, n), np.ones(n), np.ones(n)]
    )
    got = spread.pick(t, sig, np.ones(n, bool), 20, 10.0)
    assert len(got) == 20
    assert np.diff(np.sort(t[got])).min() >= 10.0
    bins = np.clip(np.searchsorted(np.linspace(t[0], t[-1], 21), t[got], side="right") - 1, 0, 19)
    assert bins.tolist() == list(range(20))
    assert sig[got[0], 2] == sig[t < t[-1] / 20, 2].max()
    picked_y = sig[got, 0]
    assert picked_y.max() - picked_y.min() > 0.8 * (180 - 40)


def test_pick_gives_no_frame_for_an_empty_bin():
    t = np.arange(1000) / FPS
    sig = np.column_stack([np.linspace(0, 1, 1000)] * 3 + [np.ones(1000)] * 2)
    clean = t < t[-1] / 2
    assert len(spread.pick(t, sig, clean, 4, 0.0)) == 2
