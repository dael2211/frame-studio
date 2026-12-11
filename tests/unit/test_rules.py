import pytest

from frame_studio.domain import rules

FPS = 25.0
TIMES = [i / FPS for i in range(1000)]  # constant frame rate
VFR = [0.0]
for i in range(1, 1000):  # variable frame rate: 20 to 30 fps
    VFR.append(VFR[-1] + (1 / 20 if (i // 50) % 2 else 1 / 30))


def plan(method, start=100, end=399, times=TIMES, sel="s001", **p):
    return rules.planned(rules.validate({"method": method, **p}), rules.Span(start, end, times), f"{'v' * 32}:{sel}")


def test_all_and_every_nth():
    assert plan("all", 10, 14) == [10, 11, 12, 13, 14]
    assert plan("every_nth", 5, 31, n=10) == [5, 15, 25]


def test_every_seconds_uses_the_source_time():
    got = plan("every_seconds", 0, 999, times=VFR, seconds=2.0)
    assert len(got) == int(VFR[999] / 2.0) + 1
    assert all(abs(VFR[i] - k * 2.0) <= 1 / 20 for k, i in enumerate(got))


def test_count_is_even_over_time():
    got = plan("count", 100, 199, n=4)
    assert got in ([112, 138, 162, 188], [112, 137, 162, 187])
    assert plan("count", 0, 9, n=50) == list(range(10))


def test_random_is_reproducible_and_salted_per_section():
    a = plan("random", n=8, seed=3)
    assert a == plan("random", n=8, seed=3) and len(a) == 8 and all(100 <= i <= 399 for i in a)
    assert a != plan("random", n=8, seed=3, sel="s002")


def test_random_spread_has_one_frame_in_each_time_bin():
    got = plan("random_spread", 0, 999, n=10, seed=1)
    assert len(got) == 10
    assert [i // 100 for i in got] == list(range(10))


def test_edges_oversample_the_first_and_last_seconds():
    got = plan("edges", 100, 399, first_s=1.0, last_s=1.0, edge_nth=2, middle_nth=25)
    head = [i for i in got if i < 125]
    tail = [i for i in got if i > 374]
    middle = [i for i in got if 125 <= i <= 374]
    assert head == list(range(100, 125, 2)) and 399 in tail and len(tail) == 13
    assert middle == list(range(125, 375, 25))


def test_decoded_rules_have_no_plan_and_bins_cover_the_section():
    assert plan("sharpest_per_bin", n=5) == []
    bins = rules.bins(TIMES, 100, 399, 6)
    assert sum(len(b) for b in bins) == 300 and all(len(b) == 50 for b in bins)


@pytest.mark.parametrize(
    "rule",
    [
        {"method": "every_nth"},
        {"method": "every_nth", "n": 0},
        {"method": "every_seconds", "seconds": 0},
        {"method": "nope"},
        {"method": "random", "n": 5},
    ],
)
def test_bad_rules_are_refused(rule):
    with pytest.raises(rules.RuleError):
        rules.validate(rule)
