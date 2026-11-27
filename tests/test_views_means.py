"""Tests for the means in the compact and bar views on a real hidden Tk canvas.

Purpose: prove the compact mean tick (colour and length from `look.mean_mark`) and the grey mean
after each % of the bar (R5, R6).
"""

import tkinter as tk
from collections.abc import Iterator
from tkinter import font

import pytest

from perffloat import texts
from perffloat.settings import MetricSetting, Settings
from perffloat.ui import look, views

NOW = 1_000_000.0
LABELS = {"cpu": "CPU", "gpu0": "GPU 0 NVIDIA GeForce GTX 1050"}


@pytest.fixture(scope="module")
def root() -> Iterator[tk.Tk]:
    """One hidden Tk root for the file."""
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def canvas(root: tk.Tk) -> Iterator[tk.Canvas]:
    """A fresh canvas for each test."""
    c = tk.Canvas(root, width=260, height=400)
    yield c
    c.destroy()


def two_metrics() -> Settings:
    """CPU and GPU 0 shown."""
    return Settings(
        metrics=[MetricSetting("cpu", True, "#3794FF"), MetricSetting("gpu0", True, "#2EC4B6")]
    )


def compact(canvas: tk.Canvas, scale: float = 1.0) -> views.CompactView:
    """A CompactView of two_metrics under a 20 px header."""
    return views.CompactView(canvas, two_metrics(), LABELS, scale=scale, top=20)


def tick_length(canvas: tk.Canvas, g: views.Gauge) -> float:
    """The length of a gauge's mean tick."""
    x0, _, x1, _ = canvas.coords(g.tick)
    return x1 - x0


@pytest.mark.parametrize(
    ("mean", "colour", "length"),
    [(80.0, views.TEXT, 22), (20.0, views.BACKGROUND, 22), (52.0, views.TEXT, 28)],
)
def test_compact_tick_light_above_dark_inside_light_longer_at_the_edge_r5(
    canvas: tk.Canvas, mean: float, colour: str, length: float
) -> None:
    """R5: with the fill at 50, a mean above is light, inside is dark, and within 4 points is
    light and 3 px longer on each side (28 px at 100 %)."""
    view = compact(canvas)
    view.update(NOW, {"cpu": 50.0}, {"cpu": mean}, {})
    tick = view.rows[0].tick
    assert canvas.itemcget(tick, "fill") == colour
    assert tick_length(canvas, view.rows[0]) == length
    assert float(canvas.itemcget(tick, "width")) == 2


def test_compact_tick_longer_at_the_edge_scaled_r5(canvas: tk.Canvas) -> None:
    """R5, R22: at 125 % the gauge is 28 px wide and the edge tick 4 px longer on each side."""
    view = compact(canvas, scale=1.25)
    view.update(NOW, {"cpu": 50.0}, {"cpu": 50.0}, {})
    assert tick_length(canvas, view.rows[0]) == 28 + 2 * look.scaled(3, 1.25)


def test_compact_tick_follows_the_mean_between_updates_r5(canvas: tk.Canvas) -> None:
    """R5: the same tick item goes back to light and short when the mean leaves the fill edge."""
    view = compact(canvas)
    count = len(canvas.find_all())
    view.update(NOW, {"cpu": 50.0}, {"cpu": 50.0}, {})
    assert tick_length(canvas, view.rows[0]) == 28
    view.update(NOW + 1, {"cpu": 50.0}, {"cpu": 90.0}, {})
    assert tick_length(canvas, view.rows[0]) == 22
    view.update(NOW + 2, {"cpu": 50.0}, {"cpu": 10.0}, {})
    assert canvas.itemcget(view.rows[0].tick, "fill") == views.BACKGROUND
    assert len(canvas.find_all()) == count


def test_compact_no_mean_no_tick_r5(canvas: tk.Canvas) -> None:
    """R5: no mean yet (first seconds) -> no tick, whatever the current value."""
    view = compact(canvas)
    view.update(NOW, {"cpu": 50.0}, {"cpu": None}, {})
    assert canvas.itemcget(view.rows[0].tick, "state") == "hidden"


def test_compact_tick_unchanged_in_warning_colour_r5(canvas: tk.Canvas) -> None:
    """R5, R12: a fill in the critical colour does not change the tick's colour rule."""
    view = compact(canvas)
    view.update(NOW, {"cpu": 96.0}, {"cpu": 20.0}, {})
    assert canvas.itemcget(view.rows[0].fill, "fill") == look.CRITICAL
    assert canvas.itemcget(view.rows[0].tick, "fill") == views.BACKGROUND


def bar(canvas: tk.Canvas, scale: float = 1.0) -> views.BarView:
    """A BarView of two_metrics at the top of the canvas."""
    return views.BarView(canvas, two_metrics(), LABELS, scale=scale, top=0)


def label_x(canvas: tk.Canvas) -> list[float]:
    """The left edge of every text item that reads "GPU0" (the second entry's label)."""
    found = [i for i in canvas.find_all() if canvas.type(i) == "text"]
    return [canvas.bbox(i)[0] for i in found if canvas.itemcget(i, "text") == "GPU0"]


def test_bar_mean_in_grey_after_each_percent_r6(canvas: tk.Canvas) -> None:
    """R6: "CPU 23 % 18 %": the mean is a plain number in grey, right of its % and left of the
    next label."""
    view = bar(canvas)
    view.update(NOW, {"cpu": 23.0, "gpu0": 7.0}, {"cpu": 18.0, "gpu0": 6.0}, {})
    cpu, gpu = view.rows
    assert [canvas.itemcget(e.avg, "text") for e in view.rows] == ["18 %", "6 %"]
    assert [canvas.itemcget(e.avg, "fill") for e in view.rows] == [views.SECONDARY] * 2
    assert canvas.bbox(cpu.pct)[2] <= canvas.bbox(cpu.avg)[0]
    assert canvas.bbox(cpu.avg)[2] <= label_x(canvas)[0]
    assert canvas.bbox(gpu.avg)[2] <= view.width


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_bar_widest_percent_and_mean_fit_r6(canvas: tk.Canvas, scale: float) -> None:
    """R6, R22: "100 %" twice per entry does not reach the next label nor leave the bar."""
    view = bar(canvas, scale)
    full = {"cpu": 100.0, "gpu0": 100.0}
    view.update(NOW, full, full, {})
    first = view.rows[0]
    assert canvas.bbox(first.pct)[2] <= canvas.bbox(first.avg)[0]
    assert canvas.bbox(first.avg)[2] <= label_x(canvas)[0]
    assert canvas.bbox(view.rows[1].avg)[2] <= view.width


def test_bar_entries_do_not_move_with_the_numbers_r6(canvas: tk.Canvas) -> None:
    """R6: the room of "100 %" is fixed, so the next entry stays put from 5 % to 100 %."""
    view = bar(canvas)
    view.update(NOW, {"cpu": 5.0, "gpu0": 5.0}, {"cpu": 5.0, "gpu0": 5.0}, {})
    small = label_x(canvas)
    view.update(NOW + 1, {"cpu": 100.0, "gpu0": 100.0}, {"cpu": 100.0, "gpu0": 100.0}, {})
    assert label_x(canvas) == small


def test_bar_no_mean_na_grey_r6(canvas: tk.Canvas) -> None:
    """R6: no mean yet (first seconds) -> "n/a" in grey after the %."""
    view = bar(canvas)
    view.update(NOW, {"cpu": 23.0, "gpu0": 7.0}, {}, {})
    assert [canvas.itemcget(e.avg, "text") for e in view.rows] == ["n/a", "n/a"]
    assert [canvas.itemcget(e.avg, "fill") for e in view.rows] == [views.SECONDARY] * 2


def test_bar_no_mean_na_in_french_r23(canvas: tk.Canvas, monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: in French the missing mean reads "n/d"."""
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    texts.language.cache_clear()
    view = bar(canvas)
    view.update(NOW, {"cpu": 23.0}, {}, {})
    assert canvas.itemcget(view.rows[0].avg, "text") == "n/d"


def test_bar_warning_mean_stays_grey_r6(canvas: tk.Canvas) -> None:
    """R6, R12: a metric in warning colour has its % in orange but its mean in grey."""
    view = bar(canvas)
    view.update(NOW, {"cpu": 85.0, "gpu0": 99.0}, {"cpu": 84.0, "gpu0": 98.0}, {})
    assert [canvas.itemcget(e.pct, "fill") for e in view.rows] == [look.WARNING, look.CRITICAL]
    assert [canvas.itemcget(e.avg, "fill") for e in view.rows] == [views.SECONDARY] * 2


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_bar_label_percent_and_mean_share_a_baseline_iss073_r6(
    canvas: tk.Canvas, scale: float
) -> None:
    """R6, ISS-073: label, % and mean sit on one baseline although the % uses a bigger font."""
    small = font.Font(canvas, family="Segoe UI", size=9)
    big = font.Font(canvas, family="Segoe UI Semibold", size=10)
    view = bar(canvas, scale)
    view.update(NOW, {"cpu": 30.0, "gpu0": 5.0}, {"cpu": 65.0, "gpu0": 5.0}, {})
    entry = view.rows[0]
    label = [i for i in canvas.find_all() if canvas.itemcget(i, "text") == "CPU"][0]
    # a text item's bbox top is its line top; the baseline is the font's ascent below it
    baselines = [
        canvas.bbox(label)[1] + small.metrics("ascent"),
        canvas.bbox(entry.pct)[1] + big.metrics("ascent"),
        canvas.bbox(entry.avg)[1] + small.metrics("ascent"),
    ]
    assert len(set(baselines)) == 1, baselines


def texts_of(canvas: tk.Canvas) -> list[int]:
    """Every text item of the canvas."""
    return [i for i in canvas.find_all() if canvas.type(i) == "text"]


@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_bar_row_centred_in_the_bar_iss073_r6(
    canvas: tk.Canvas, monkeypatch: pytest.MonkeyPatch, scale: float, lang: str
) -> None:
    """R6, R22, R23: the texts have as much room above as below in the bar, at least 22 px
    (scaled) high, whatever the language or scale."""
    monkeypatch.setenv("PERFFLOAT_LANG", lang)
    texts.language.cache_clear()
    view = bar(canvas, scale)
    view.update(NOW, {"cpu": 100.0, "gpu0": 5.0}, {"cpu": 100.0, "gpu0": 5.0}, {})
    boxes = [canvas.bbox(i) for i in texts_of(canvas)]
    above = min(b[1] for b in boxes)
    below = view.height - max(b[3] for b in boxes)
    assert abs(above - below) <= 1, (above, below)
    assert view.height >= look.scaled(views.BAR, scale)


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_bar_percent_and_mean_right_aligned_iss073_r6(canvas: tk.Canvas, scale: float) -> None:
    """R6: "5 %" and "100 %" end at the same x, so the digits of every entry line up."""
    view = bar(canvas, scale)
    view.update(NOW, {"cpu": 5.0, "gpu0": 5.0}, {"cpu": 5.0, "gpu0": 5.0}, {})
    ends = [(canvas.bbox(e.pct)[2], canvas.bbox(e.avg)[2]) for e in view.rows]
    view.update(NOW + 1, {"cpu": 100.0, "gpu0": 100.0}, {"cpu": 100.0, "gpu0": 100.0}, {})
    assert [(canvas.bbox(e.pct)[2], canvas.bbox(e.avg)[2]) for e in view.rows] == ends


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_bar_gaps_even_between_entries_iss073_r6(canvas: tk.Canvas, scale: float) -> None:
    """R6, R22: with "100 %" shown, label to %, % to mean and mean to the next label are the same
    for every entry (the first two equal, the third 8 px more at 100 %)."""
    view = bar(canvas, scale)
    full = {"cpu": 100.0, "gpu0": 100.0}
    view.update(NOW, full, full, {})
    labels = sorted(
        (i for i in texts_of(canvas) if canvas.itemcget(i, "text") in ("CPU", "GPU0")),
        key=lambda i: canvas.bbox(i)[0],
    )
    rights = [canvas.bbox(i)[2] for i in labels]
    cpu, gpu = view.rows
    gaps = [
        [canvas.bbox(e.pct)[0] - right, canvas.bbox(e.avg)[0] - canvas.bbox(e.pct)[2]]
        for e, right in zip(view.rows, rights, strict=True)
    ]
    assert gaps[0] == gaps[1], gaps
    assert gaps[0][0] == gaps[0][1], gaps  # label to %, % to mean
    # Tk's boxes are a pixel wider than the ink on each side, so compare to the other gaps
    extra = look.scaled(views.ENTRY_GAP, scale) - look.scaled(views.LABEL_GAP, scale)
    assert canvas.bbox(labels[1])[0] - canvas.bbox(cpu.avg)[2] == gaps[0][1] + extra
    right_pad = view.width - canvas.bbox(gpu.avg)[2]
    assert abs(right_pad - look.scaled(views.PAD, scale)) <= 1, right_pad


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_bar_hint_and_height_unchanged_iss073_r6(canvas: tk.Canvas, scale: float) -> None:
    """R6: with no visible metric the hint shows inside a bar at least 22 px (scaled) high."""
    s = Settings(metrics=[MetricSetting("cpu", False, "#3794FF")])
    view = views.BarView(canvas, s, LABELS, scale=scale, top=0)
    assert view.rows == []
    assert view.height >= look.scaled(views.BAR, scale)
    boxes = [canvas.bbox(i) for i in texts_of(canvas)]
    assert boxes
    assert all(0 <= b[1] and b[3] <= view.height for b in boxes)
