"""Tests for ui.look: colours, % text, y scale, graph points and pixel scaling.

Purpose: prove the drawing maths the views rely on, without any window.
"""

import pytest

from perffloat import texts
from perffloat.settings import MetricSetting, Settings
from perffloat.ui import look

CPU = MetricSetting("cpu", True, "#3794FF")
BOX = (0.0, 0.0, 100.0, 40.0)  # left, top, right, bottom


@pytest.mark.parametrize(
    ("value", "colour"),
    [
        (50.0, "#3794FF"),
        (79.9, "#3794FF"),
        (80.0, look.WARNING),
        (85.0, look.WARNING),
        (95.0, look.CRITICAL),
        (97.0, look.CRITICAL),
        (None, "#3794FF"),
    ],
)
def test_colour_for_r12_thresholds(value: float | None, colour: str) -> None:
    """R12: from 80 % the warning colour, from 95 % the critical colour."""
    assert look.colour_for(value, CPU) == colour


def test_warning_colours_match_design() -> None:
    """R12: the DESIGN.md warning and critical colours."""
    assert (look.WARNING, look.CRITICAL) == ("#FF9F1C", "#F14C4C")


def test_colour_for_r12_own_thresholds() -> None:
    """R12: a metric's own warn / crit levels are used, not the defaults."""
    metric = MetricSetting("gpu0", True, "#2EC4B6", warn=50.0, crit=60.0)
    assert look.colour_for(49.0, metric) == "#2EC4B6"
    assert look.colour_for(55.0, metric) == look.WARNING
    assert look.colour_for(60.0, metric) == look.CRITICAL


@pytest.mark.parametrize(("value", "text"), [(23.4, "23 %"), (0.0, "0 %"), (100.0, "100 %")])
def test_fmt_pct(value: float, text: str) -> None:
    """A reading is shown rounded, with a space before %."""
    assert look.fmt_pct(value) == text


def test_fmt_pct_none_english() -> None:
    """An unreadable value shows "n/a"."""
    assert look.fmt_pct(None) == "n/a"


def test_fmt_pct_none_french(monkeypatch: pytest.MonkeyPatch) -> None:
    """In French it shows "n/d"."""
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    texts.language.cache_clear()
    assert look.fmt_pct(None) == "n/d"


@pytest.mark.parametrize(
    ("value", "y"), [(0.0, 40.0), (100.0, 0.0), (50.0, 20.0), (-5.0, 40.0), (120.0, 0.0)]
)
def test_to_y_scale_and_clamp(value: float, y: float) -> None:
    """y_min is the bottom, y_max the top; values outside stay inside the box."""
    assert look.to_y(value, 0.0, 100.0, 0.0, 40.0) == y


def test_to_y_own_range() -> None:
    """With y 20-60 a reading of 40 is in the middle."""
    assert look.to_y(40.0, 20.0, 60.0, 10.0, 50.0) == 30.0


def points(series: list[tuple[float, float | None]], interval: float = 1.0) -> list[list[float]]:
    """graph_points over 10 s ending at t=10, y 0-100, in BOX, one reading every `interval` s."""
    s = Settings(x_range_s=10, interval_ms=round(interval * 1000))
    return look.graph_points(series, 10.0, s, BOX)


def test_graph_points_own_y_range() -> None:
    """The settings' y_min / y_max set the graph's height: y 0-50 puts 25 % in the middle."""
    s = Settings(x_range_s=10, y_max=50.0)
    assert look.graph_points([(9.0, 25.0), (10.0, 25.0)], 10.0, s, BOX) == [
        [90.0, 20.0, 100.0, 20.0]
    ]


def test_graph_points_one_segment() -> None:
    """Three readings make one line; now is the right edge, now - x_range the left edge."""
    series = [(0.0, 0.0), (5.0, 50.0), (10.0, 100.0)]
    assert points(series, interval=5.0) == [[0.0, 40.0, 50.0, 20.0, 100.0, 0.0]]


def test_graph_points_gap_breaks_line() -> None:
    """A gap (None) splits the line in two."""
    series = [(1.0, 10.0), (2.0, 10.0), (3.0, None), (4.0, 10.0), (5.0, 10.0)]
    assert points(series) == [[10.0, 36.0, 20.0, 36.0], [40.0, 36.0, 50.0, 36.0]]


def test_graph_points_sleep_breaks_line() -> None:
    """ISS-022: two readings further apart than 3 x the interval (sleep) are not joined."""
    series = [(1.0, 10.0), (2.0, 10.0), (6.0, 10.0), (7.0, 10.0)]
    assert points(series) == [[10.0, 36.0, 20.0, 36.0], [60.0, 36.0, 70.0, 36.0]]


def test_graph_points_three_intervals_still_joined() -> None:
    """Exactly 3 x the interval is a slow tick, not a sleep: the line goes on."""
    series = [(1.0, 10.0), (4.0, 10.0)]
    assert points(series) == [[10.0, 36.0, 40.0, 36.0]]


def test_graph_points_sleep_uses_interval() -> None:
    """At 100 ms, 0.5 s without a reading is already a break."""
    series = [(9.0, 10.0), (9.1, 10.0), (9.6, 10.0), (9.7, 10.0)]
    assert len(points(series, interval=0.1)) == 2


def test_graph_points_drops_old_and_lone_points() -> None:
    """Points left of the x range are not drawn; a single point between breaks makes no line."""
    series = [(-5.0, 10.0), (-4.0, 10.0), (2.0, 10.0), (3.0, None), (5.0, 10.0), (6.0, 10.0)]
    assert points(series) == [[50.0, 36.0, 60.0, 36.0]]


def test_graph_points_empty() -> None:
    """No readings, no line."""
    assert points([]) == []
    assert points([(5.0, None)]) == []


def minute(series: list[tuple[float, float | None]], interval_ms: int) -> list[list[float]]:
    """graph_points over 60 s ending at t=60 in BOX (100 px: a column is 1.2 s)."""
    return look.graph_points(series, 60.0, Settings(x_range_s=60, interval_ms=interval_ms), BOX)


def fives_then_tenths() -> list[tuple[float, float | None]]:
    """Readings every 5 s from 0 to 40 s, then every 100 ms up to 60 s."""
    old: list[tuple[float, float | None]] = [(5.0 * i, 50.0) for i in range(9)]
    return old + [(40.0 + i / 10, 50.0) for i in range(1, 201)]


def test_lowering_the_interval_keeps_the_old_line_iss036() -> None:
    """ISS-036: 5 s readings then 100 ms readings, drawn at 100 ms: one line from 0 s."""
    lines = minute(fives_then_tenths(), 100)
    assert len(lines) == 1
    assert lines[0][0] == 0.0


def test_sleep_after_lowering_the_interval_still_breaks_iss036() -> None:
    """ISS-036: after the change, 5 s without a reading at 100 ms is a sleep again."""
    series = [p for p in fives_then_tenths() if not 50.0 < p[0] < 55.0]
    assert len(minute(series, 100)) == 2


def test_two_sleeps_with_one_reading_between_both_break_iss036() -> None:
    """A lone reading between two sleeps joins neither side; it makes no line."""
    series: list[tuple[float, float | None]] = [(float(i), 50.0) for i in range(11)]
    series += [(30.0, 50.0)] + [(float(i), 50.0) for i in range(50, 61)]
    lines = minute(series, 1000)
    assert [(line[0], line[-2]) for line in lines] == [(0.0, look_x(10.0)), (look_x(50.0), 100.0)]


def look_x(time: float) -> float:
    """x of `time` in BOX over the minute ending at t=60."""
    return time * 100.0 / 60.0


def test_column_is_two_pixels() -> None:
    """A column of BOX (100 px over 10 s) is 2 px: 0.2 s."""
    assert look.column_s(Settings(x_range_s=10), BOX) == pytest.approx(0.2)


def test_thin_keeps_first_lowest_highest_last_iss043() -> None:
    """ISS-043: 1000 readings in one column leave 4: first, lowest, highest, last."""
    series: list[tuple[float, float | None]] = [(i / 1000, 50.0) for i in range(1000)]
    series[300] = (0.3, 2.0)
    series[700] = (0.7, 98.0)
    assert look.thin(series, 1.0) == [(0.0, 50.0), (0.3, 2.0), (0.7, 98.0), (0.999, 50.0)]


def test_thin_keeps_a_gap_and_splits_the_run_iss043() -> None:
    """A gap inside a column is kept; the readings on each side are thinned apart."""
    run = [(0.0, 10.0), (0.1, 11.0), (0.2, 12.0), (0.3, 13.0), (0.4, 14.0)]
    after = [(0.6, 10.0), (0.7, 10.0), (0.8, 10.0), (0.9, 10.0)]
    series: list[tuple[float, float | None]] = [*run, (0.5, None), *after]
    expected = [(0.0, 10.0), (0.1, 11.0), (0.3, 13.0), (0.4, 14.0), (0.5, None), *after]
    assert look.thin(series, 10.0) == expected


def test_graph_points_cost_per_pixel_iss043() -> None:
    """ISS-043: 10 000 readings over 100 px make one line of at most 2 points per pixel."""
    series: list[tuple[float, float | None]] = [(i / 1000, float(i % 100)) for i in range(10000)]
    lines = points(series, interval=0.1)
    assert len(lines) == 1
    assert len(lines[0]) <= 2 * 2 * 100


def test_thinned_fed_point_by_point_matches_thin_iss043() -> None:
    """Thinned kept tick by tick gives the same points as thinning the whole series at once;
    `since` drops the older ones."""
    series = [(i * 0.1, float(i * 37 % 101)) for i in range(500)]
    series[250] = (25.0, None)
    kept = look.Thinned(1.0)
    for p in series:
        kept.add([p])
    assert kept.points == look.thin(series, 1.0)
    assert len(kept.points) <= 4 * 50 + 1
    assert kept.since(40.0) == [p for p in look.thin(series, 1.0) if p[0] >= 40.0]


def test_thinned_skips_points_it_already_has() -> None:
    """Readings not newer than the last kept one are not added twice."""
    kept = look.Thinned(1.0)
    kept.add([(0.0, 1.0), (2.0, 2.0)])
    kept.add([(2.0, 2.0), (3.0, 3.0)])
    assert kept.points == [(0.0, 1.0), (2.0, 2.0), (3.0, 3.0)]


@pytest.mark.parametrize(
    ("value", "y"), [(0.0, 90.0), (50.0, 50.0), (100.0, 10.0), (130.0, 10.0), (-3.0, 90.0)]
)
def test_gauge_fill_from_the_bottom_r5(value: float, y: float) -> None:
    """R5: a gauge 10-90 px is filled from the bottom up to the value, kept inside."""
    assert look.gauge_fill(value, Settings(), 10.0, 90.0) == y


def test_gauge_fill_own_y_range_and_na_r5() -> None:
    """R5: the y range sets a full gauge (50 % of 0-50 fills it); n/a fills nothing (None)."""
    assert look.gauge_fill(50.0, Settings(y_max=50.0), 10.0, 90.0) == 10.0
    assert look.gauge_fill(None, Settings(), 10.0, 90.0) is None


@pytest.mark.parametrize(
    ("metric_id", "label", "value", "result"),
    [
        ("gpu0", "GPU 0 NVIDIA GeForce GTX 1050", 7.0, ("GPU0", "7 %")),
        ("gpu12", "GPU 12 Intel", 0.0, ("GPU12", "0 %")),
        ("disk_C", "C:", None, ("C:", "n/a")),
        ("cpu", "CPU", 23.4, ("CPU", "23 %")),
        ("ram", "RAM", 100.0, ("RAM", "100 %")),
    ],
)
def test_bar_text_short_label_and_percent_r6(
    metric_id: str, label: str, value: float | None, result: tuple[str, str]
) -> None:
    """R5, R6: the short label (GPU0, C:, CPU, RAM) and the % of one metric."""
    assert look.bar_text(metric_id, label, value) == result


@pytest.mark.parametrize(
    ("px", "scale", "result"),
    [(20, 1.0, 20), (20, 1.25, 25), (260, 1.5, 390), (1, 1.25, 1), (1, 1.5, 2), (6, 1.25, 8)],
)
def test_scaled_r22(px: int, scale: float, result: int) -> None:
    """R22: sizes are whole pixels at 100-150 %, halves rounded up."""
    assert look.scaled(px, scale) == result


@pytest.mark.parametrize(
    ("value", "mean", "mark"),
    [
        (50.0, 80.0, "light"),  # mean above the fill
        (50.0, 20.0, "dark"),  # mean inside the fill
        (50.0, 54.0, "edge"),  # 4 points above: still the edge
        (50.0, 46.0, "edge"),  # 4 points inside: still the edge
        (50.0, 54.5, "light"),
        (50.0, 45.5, "dark"),
        (50.0, 50.0, "edge"),
        (None, 20.0, "light"),  # no current value
        (50.0, None, "light"),  # no mean
    ],
)
def test_mean_mark_r5(value: float | None, mean: float | None, mark: str) -> None:
    """R5: the compact mean tick is light above the fill, dark inside it, and light and longer
    within MARK_NEAR points of the current value."""
    assert look.MARK_NEAR == 4
    assert look.mean_mark(value, mean) == mark
