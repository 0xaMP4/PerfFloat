"""Tests of history: samples kept and trimmed, means, gaps, save and reload.

Purpose: check `perffloat.history` with a fake clock (plain numbers passed in),
never the system time.
"""

import json
import logging
import time
from collections.abc import Callable

import pytest

from perffloat.history import History


def test_series_returns_points_in_order() -> None:
    """Added points come back in time order, None included."""
    h = History(60)
    h.add(1.0, {"cpu": 10.0, "ram": 50.0})
    h.add(2.0, {"cpu": 20.0, "ram": None})
    h.add(3.0, {"cpu": 30.0, "ram": 52.0})
    assert h.series("cpu", 0) == [(1.0, 10.0), (2.0, 20.0), (3.0, 30.0)]
    assert h.series("ram", 0) == [(1.0, 50.0), (2.0, None), (3.0, 52.0)]


def test_series_since_cuts_the_start() -> None:
    """Points before `since` are left out."""
    h = History(60)
    for t in (1.0, 2.0, 3.0):
        h.add(t, {"cpu": t})
    assert h.series("cpu", 2.0) == [(2.0, 2.0), (3.0, 3.0)]


def test_series_of_unknown_metric_is_empty() -> None:
    """A metric never added has no points."""
    assert History(60).series("gpu0", 0) == []


def test_points_older_than_keep_are_dropped() -> None:
    """Only the last `keep_seconds` are kept."""
    h = History(10)
    for t in range(0, 31, 5):  # 0, 5, ... 30
        h.add(float(t), {"cpu": 1.0})
    assert [t for t, _ in h.series("cpu", 0)] == [20.0, 25.0, 30.0]


def test_metric_missing_from_a_sample_is_left_alone() -> None:
    """A metric absent from a sample keeps its old points and gets none."""
    h = History(60)
    h.add(1.0, {"cpu": 10.0, "disk_D": 5.0})
    h.add(2.0, {"cpu": 20.0})  # drive D: unplugged
    assert h.series("disk_D", 0) == [(1.0, 5.0)]


def test_clock_going_back_drops_future_points_and_marks_a_gap() -> None:
    """Clock moved back: points after the new time go, a gap comes before the new point."""
    h = History(60)
    for t in (10.0, 11.0, 12.0, 13.0):
        h.add(t, {"cpu": t})
    h.add(11.5, {"cpu": 99.0})  # time change: clock moved back 1.5 s
    assert h.series("cpu", 0) == [(10.0, 10.0), (11.0, 11.0), (11.5, None), (11.5, 99.0)]


def test_same_time_twice_keeps_both_points() -> None:
    """Two samples at the same time are both kept (not a clock going back)."""
    h = History(60)
    h.add(1.0, {"cpu": 10.0})
    h.add(1.0, {"cpu": 20.0})
    assert h.series("cpu", 0) == [(1.0, 10.0), (1.0, 20.0)]


def test_mean_of_values_in_window() -> None:
    """R4: the mean is the average of the readings in the window."""
    h = History(600)
    for t, v in ((1.0, 10.0), (2.0, 20.0), (3.0, 60.0)):
        h.add(t, {"cpu": v})
    assert h.mean("cpu", 300, now=3.0) == 30.0


def test_mean_ignores_none() -> None:
    """R4: unreadable values (None) do not pull the mean down."""
    h = History(600)
    for t, v in ((1.0, 10.0), (2.0, None), (3.0, 30.0)):
        h.add(t, {"cpu": v})
    assert h.mean("cpu", 300, now=3.0) == 20.0


def test_mean_ignores_gap() -> None:
    """R4: a gap (program off) is not counted as a reading."""
    h = History(600)
    h.add(1.0, {"cpu": 10.0})
    h.mark_gap(2.0)
    h.add(100.0, {"cpu": 30.0})
    assert h.mean("cpu", 300, now=100.0) == 20.0
    assert h.series("cpu", 0) == [(1.0, 10.0), (2.0, None), (100.0, 30.0)]


def test_mean_leaves_out_points_outside_window() -> None:
    """R4: only points from `now - window` to `now` count."""
    h = History(600)
    for t, v in ((0.0, 90.0), (10.0, 10.0), (20.0, 20.0), (30.0, 80.0)):
        h.add(t, {"cpu": v})
    assert h.mean("cpu", 10, now=20.0) == 15.0


def test_mean_with_nothing_to_average_is_none() -> None:
    """R4: no readable value in the window gives None (shown as n/a)."""
    h = History(600)
    h.add(1.0, {"cpu": None})
    h.add(2.0, {"cpu": 50.0})
    assert h.mean("cpu", 300, now=1.5) is None  # only the None in the window
    assert h.mean("gpu0", 300, now=2.0) is None  # unknown metric
    assert h.mean("cpu", 300, now=500.0) is None  # window holds no point


def test_mark_gap_reaches_every_metric() -> None:
    """A gap is put in every metric's series."""
    h = History(600)
    h.add(1.0, {"cpu": 10.0, "ram": 40.0})
    h.mark_gap(5.0)
    assert h.series("cpu", 2.0) == [(5.0, None)]
    assert h.series("ram", 2.0) == [(5.0, None)]


def test_saved_history_reloads_with_a_gap_for_the_time_off() -> None:
    """R15: kept points come back after a restart, and the time off is a gap."""
    h = History(600)
    h.add(100.0, {"cpu": 10.0, "ram": None})
    h.add(101.0, {"cpu": 20.0, "ram": 40.0})
    saved = json.loads(json.dumps(h.to_dict()))  # as written to and read from the file
    back = History.from_dict(saved, now=400.0, keep=600)
    assert back.series("cpu", 0) == [(100.0, 10.0), (101.0, 20.0), (400.0, None)]
    assert back.series("ram", 0) == [(100.0, None), (101.0, 40.0), (400.0, None)]
    assert back.mean("cpu", 600, now=400.0) == 15.0


def test_reload_drops_points_older_than_keep() -> None:
    """R15: points older than the longest window are dropped at reload."""
    saved = {"series": {"cpu": [[0.0, 10.0], [500.0, 20.0]]}}
    back = History.from_dict(saved, now=1000.0, keep=600)
    assert back.series("cpu", 0) == [(500.0, 20.0), (1000.0, None)]


def test_reload_drops_points_after_now() -> None:
    """R15: clock moved back while the program was off: points "in the future" go."""
    saved = {"series": {"cpu": [[100.0, 10.0], [200.0, 20.0]]}}
    back = History.from_dict(saved, now=150.0, keep=600)
    assert back.series("cpu", 0) == [(100.0, 10.0), (150.0, None)]


def test_reload_with_every_point_too_old_is_empty() -> None:
    """R15: a metric whose points are all too old gets no points (not a lone gap)."""
    saved = {"series": {"cpu": [[0.0, 10.0]]}}
    assert History.from_dict(saved, now=5000.0, keep=600).series("cpu", 0) == []


def test_reload_clamps_values_out_of_range() -> None:
    """Stored values outside 0-100 are clamped where they enter."""
    saved = {"series": {"cpu": [[1.0, 150.0], [2.0, -5.0], [3, 50]]}}
    back = History.from_dict(saved, now=3.0, keep=600)
    assert back.series("cpu", 0) == [(1.0, 100.0), (2.0, 0.0), (3.0, 50.0), (3.0, None)]


@pytest.mark.parametrize(
    "damaged",
    [
        None,
        "text",
        [],
        {},
        {"series": []},
        {"series": {"cpu": "10"}},
        {"series": {"cpu": [[1.0]]}},
        {"series": {"cpu": [[1.0, 2.0, 3.0]]}},
        {"series": {"cpu": [1.0]}},
        {"series": {"cpu": [[1.0, "50"]]}},
        {"series": {"cpu": [[float("nan"), 50.0]]}},
        {"series": {"cpu": [[1.0, float("inf")]]}},
        {"series": {"cpu": [[True, 50.0]]}},
        {"series": {"cpu": [[None, 50.0]]}},
        {"series": {"cpu": [[2.0, 50.0], [1.0, 60.0]]}},
        {"series": {"ram": [[1.0, 50.0]], "cpu": [[1.0, "bad"]]}},
    ],
)
def test_damaged_data_gives_empty_history_and_a_warning(
    damaged: object, caplog: pytest.LogCaptureFixture
) -> None:
    """Damaged stored data: empty history (nothing half-loaded), one warning logged."""
    with caplog.at_level(logging.WARNING, logger="perffloat.history"):
        back = History.from_dict(damaged, now=10.0, keep=600)
    assert back.series("cpu", 0) == [] and back.series("ram", 0) == []
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage().startswith("history: damaged data, starting empty (")


def _best_of_5(work: Callable[[], object]) -> float:
    """Fastest of 5 runs of `work`, in seconds (the others may be slowed by the PC)."""
    best = float("inf")
    for _ in range(5):
        start = time.perf_counter()
        work()
        best = min(best, time.perf_counter() - start)
    return best


def test_one_hour_at_100_ms_stays_fast() -> None:
    """R4: 36 000 points (1 h at 100 ms): mean over 1 h in under 5 ms, one add too."""
    ids = ["cpu", "gpu0", "gpu1", "disk_C", "disk_D", "ram"]
    h = History(3600)
    for i in range(36_000):
        h.add(i * 0.1, dict.fromkeys(ids, float(i % 100)))
    now = 35_999 * 0.1
    assert len(h.series("cpu", 0)) == 36_000
    assert _best_of_5(lambda: h.mean("cpu", 3600, now)) < 0.005
    # Past 1 h every add also drops the oldest point of each metric.
    later = iter(range(36_000, 36_005))
    assert _best_of_5(lambda: h.add(next(later) * 0.1, dict.fromkeys(ids, 50.0))) < 0.005
    assert len(h.series("cpu", 0)) == 36_000


def test_clock_going_back_cuts_metrics_missing_from_the_sample() -> None:
    """Clock moved back: a metric absent from the sample loses its "future" points too."""
    h = History(60)
    h.add(10.0, {"cpu": 1.0, "disk_D": 2.0})
    h.add(11.0, {"cpu": 1.0, "disk_D": 2.0})
    h.add(5.0, {"cpu": 3.0})  # drive D: unplugged at the moment the clock moved back
    assert h.series("cpu", 0) == [(5.0, None), (5.0, 3.0)]
    assert h.series("disk_D", 0) == [(5.0, None)]


@pytest.mark.parametrize(
    "damaged",
    [
        {"series": {"cpu": [[10**400, 50.0]]}},  # time too large for a float
        {"series": {"cpu": [[1.0, 10**400]]}},  # value too large for a float
    ],
)
def test_number_too_large_for_a_float_is_damage(
    damaged: object, caplog: pytest.LogCaptureFixture
) -> None:
    """A huge integer (valid JSON) gives an empty history and one warning, not a crash."""
    with caplog.at_level(logging.WARNING, logger="perffloat.history"):
        back = History.from_dict(damaged, now=10.0, keep=600)
    assert back.series("cpu", 0) == []
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage().startswith("history: damaged data, starting empty (")


def test_reload_after_clock_going_back_keeps_the_gap_and_the_point() -> None:
    """A history saved after a time change (two points at the same time) reloads whole."""
    h = History(600)
    h.add(10.0, {"cpu": 1.0})
    h.add(11.0, {"cpu": 2.0})
    h.add(10.5, {"cpu": 5.0})
    back = History.from_dict(json.loads(json.dumps(h.to_dict())), now=20.0, keep=600)
    assert back.series("cpu", 0) == [(10.0, 1.0), (10.5, None), (10.5, 5.0), (20.0, None)]


def test_nan_and_infinity_stored_as_none_iss026() -> None:
    """ISS-026, R15: NaN or infinity reaching `add` is stored as None (a gap in the line), so the
    saved history reloads whole instead of being dropped as damage."""
    h = History(600)
    h.add(1.0, {"cpu": 10.0, "ram": float("nan")})
    h.add(2.0, {"cpu": float("inf"), "ram": 50.0})
    h.add(3.0, {"cpu": float("-inf"), "ram": 51.0})
    assert h.series("cpu", 0) == [(1.0, 10.0), (2.0, None), (3.0, None)]
    assert h.series("ram", 0) == [(1.0, None), (2.0, 50.0), (3.0, 51.0)]
    back = History.from_dict(json.loads(json.dumps(h.to_dict())), now=4.0, keep=600)
    assert not back.damaged
    assert back.series("ram", 0) == [(1.0, None), (2.0, 50.0), (3.0, 51.0), (4.0, None)]


def test_damaged_flag_set_only_when_data_rejected() -> None:
    """`damaged` says the saved data was rejected (the caller keeps the file as .bad, ISS-033)."""
    assert History.from_dict({"series": {"cpu": [[1.0, "bad"]]}}, now=2.0, keep=600).damaged
    assert not History.from_dict({"series": {"cpu": [[1.0, 5.0]]}}, now=2.0, keep=600).damaged
    assert not History(600).damaged


def test_reload_keeps_a_point_at_exactly_now_minus_keep() -> None:
    """The oldest point still inside the kept time is not dropped."""
    saved = {"series": {"cpu": [[400.0, 10.0], [500.0, 20.0]]}}
    back = History.from_dict(saved, now=1000.0, keep=600)
    assert back.series("cpu", 0) == [(400.0, 10.0), (500.0, 20.0), (1000.0, None)]
