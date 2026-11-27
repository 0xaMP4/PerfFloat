"""Tests for the full-mode view on a real hidden Tk canvas.

Purpose: prove each row's label, current %, mean and graph (R4), the n/a and warning looks,
that canvas items are reused between updates, that long labels fit, the height, and French (R23).
"""

import tkinter as tk
from collections.abc import Iterator
from tkinter import font

import pytest

from perffloat import texts
from perffloat.settings import MetricSetting, Settings
from perffloat.ui import look, views

NOW = 1_000_000.0
CPU, GPU = "#3794FF", "#2EC4B6"


@pytest.fixture(scope="module")
def root() -> Iterator[tk.Tk]:
    """One hidden Tk root for the file, its font scale pinned at 100 % (96 dpi) and put back
    after: a process made DPI aware by an earlier test file draws bigger fonts (ISS-078)."""
    r = tk.Tk()
    r.withdraw()
    before = r.tk.call("tk", "scaling")
    r.tk.call("tk", "scaling", 96 / 72)
    yield r
    r.tk.call("tk", "scaling", before)
    r.destroy()


@pytest.fixture
def canvas(root: tk.Tk) -> Iterator[tk.Canvas]:
    """A fresh canvas for each test."""
    c = tk.Canvas(root, width=260, height=400)
    yield c
    c.destroy()


def two_metrics() -> Settings:
    """CPU and GPU 0 shown, RAM hidden."""
    return Settings(
        metrics=[
            MetricSetting("cpu", True, CPU),
            MetricSetting("gpu0", True, GPU),
            MetricSetting("ram", False, "#B180D7"),
        ]
    )


def make(canvas: tk.Canvas, labels: dict[str, str] | None = None) -> views.FullView:
    """A FullView of two_metrics at 100 %."""
    labels = labels or {"cpu": "CPU", "gpu0": "GPU 0 NVIDIA", "ram": "RAM"}
    return views.FullView(canvas, two_metrics(), labels, scale=1.0, top=20)


def text(canvas: tk.Canvas, item: int) -> str:
    """The text of a canvas item."""
    return str(canvas.itemcget(item, "text"))


def shown_lines(canvas: tk.Canvas, row: views.Row) -> list[int]:
    """The line items of a row that are visible."""
    return [line for _, line in row.lines if canvas.itemcget(line, "state") != "hidden"]


def test_row_shows_label_percent_mean_and_graph_r4(canvas: tk.Canvas) -> None:
    """R4: one row per visible metric: label, % in the metric colour, "avg", a line and its fill."""
    view = make(canvas)
    series = {"cpu": [(NOW - 2, 20.0), (NOW - 1, 23.0)]}
    view.update(NOW, {"cpu": 23.2, "gpu0": 7.0}, {"cpu": 18.0, "gpu0": None}, series)
    assert [r.metric.id for r in view.rows] == ["cpu", "gpu0"]
    cpu = view.rows[0]
    assert text(canvas, cpu.label) == "CPU"
    assert text(canvas, cpu.pct) == "23 %"
    assert canvas.itemcget(cpu.pct, "fill") == CPU
    assert text(canvas, cpu.avg) == "avg 18 %"
    assert len(shown_lines(canvas, cpu)) == 1
    fill, line = cpu.lines[0]
    assert canvas.itemcget(line, "fill") == CPU
    assert canvas.itemcget(fill, "fill") == views.shade(CPU)
    assert len(canvas.coords(line)) == 4
    assert text(canvas, view.rows[1].avg) == "avg n/a"


def test_na_metric_grey_text_and_empty_graph(canvas: tk.Canvas) -> None:
    """A metric with no reading shows "n/a" in grey and no line."""
    view = make(canvas)
    view.update(NOW, {"cpu": 10.0}, {}, {"cpu": [(NOW - 2, 9.0), (NOW - 1, 10.0)]})
    view.update(NOW + 1, {"cpu": None}, {}, {"cpu": [(NOW, None)]})
    cpu, gpu = view.rows
    assert text(canvas, cpu.pct) == "n/a"
    assert canvas.itemcget(cpu.pct, "fill") == views.SECONDARY
    assert shown_lines(canvas, cpu) == []
    assert text(canvas, gpu.pct) == "n/a"
    assert shown_lines(canvas, gpu) == []


def test_warning_colour_for_text_and_line(canvas: tk.Canvas) -> None:
    """At 85 % (warning from 80 %) the % text and the line take the warning colour."""
    view = make(canvas)
    view.update(NOW, {"cpu": 85.0}, {}, {"cpu": [(NOW - 2, 80.0), (NOW - 1, 85.0)]})
    cpu = view.rows[0]
    assert canvas.itemcget(cpu.pct, "fill") == look.WARNING
    assert canvas.itemcget(cpu.lines[0][1], "fill") == look.WARNING


def test_fewer_segments_hide_lines_and_create_nothing(canvas: tk.Canvas) -> None:
    """A graph going from 2 segments to 1 hides the second line; no new canvas item is made."""
    view = make(canvas)
    two = [(NOW - 30, 10.0), (NOW - 29, 12.0), (NOW - 10, 20.0), (NOW - 9, 22.0)]
    view.update(NOW, {"cpu": 22.0}, {}, {"cpu": two})
    assert len(shown_lines(canvas, view.rows[0])) == 2
    items = len(canvas.find_all())
    view.update(NOW + 1, {"cpu": 22.0}, {}, {"cpu": two[2:]})
    assert len(shown_lines(canvas, view.rows[0])) == 1
    assert len(canvas.find_all()) == items


def test_long_label_cut_to_fit_left_of_mean(canvas: tk.Canvas) -> None:
    """A long GPU name ends with "…" and stays left of the widest "avg 100 %"."""
    long_name = "GPU 0 NVIDIA GeForce GTX 1050 Ti with Max-Q Design"
    view = make(canvas, {"cpu": long_name, "gpu0": "GPU 0", "ram": "RAM"})
    view.update(NOW, {"cpu": 100.0}, {"cpu": 100.0}, {})
    cpu = view.rows[0]
    assert text(canvas, cpu.label).endswith("…")
    assert canvas.bbox(cpu.label)[2] <= canvas.bbox(cpu.avg)[0]
    assert canvas.bbox(cpu.avg)[2] <= canvas.bbox(cpu.pct)[0]


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_texts_end_above_the_graph(canvas: tk.Canvas, scale: float) -> None:
    """S08b audit #3: label, mean and % end above the graph, so the graph never covers them."""
    labels = {"cpu": "Intel(R) gpy", "gpu0": "GPU 0", "ram": "RAM"}
    view = views.FullView(canvas, two_metrics(), labels, scale=scale, top=20)
    view.update(NOW, {"cpu": 100.0, "gpu0": 7.0}, {"cpu": 100.0}, {})
    for row in view.rows:
        top, bottom = row.box[1], row.box[3]
        assert all(canvas.bbox(i)[3] <= top for i in (row.label, row.avg, row.pct))
        assert bottom - top >= 30 * scale


def test_short_label_kept_whole(canvas: tk.Canvas) -> None:
    """A label that fits is shown as it is."""
    assert text(canvas, make(canvas).rows[0].label) == "CPU"


# The 0-row case moved to test_full_no_metric_shows_hint (owner decision ISS-050, S10b).
@pytest.mark.parametrize(("scale", "rows", "height"), [(1.0, 2, 126), (1.25, 2, 158)])
def test_height_for_rows_and_scale(canvas: tk.Canvas, scale: float, rows: int, height: int) -> None:
    """Height: 8 px padding, 52 px rows, 6 px between rows, scaled."""
    shown = two_metrics()
    for m in shown.metrics[rows:]:
        m.visible = False
    labels = {"cpu": "CPU", "gpu0": "GPU 0", "ram": "RAM"}
    assert views.FullView(canvas, shown, labels, scale=scale, top=0).height == height


def test_full_no_metric_shows_hint(canvas: tk.Canvas) -> None:
    """ISS-050: 0 visible metrics: full mode shows "No metric shown" as compact and bar do; the
    height is the padding and one text line."""
    s = two_metrics()
    for m in s.metrics:
        m.visible = False
    view = views.FullView(canvas, s, {}, scale=1.0, top=20)
    view.update(NOW, {}, {}, {})
    assert view.rows == []
    hint = item_text(canvas, "No metric shown")
    assert canvas.itemcget(hint, "fill") == views.SECONDARY
    line = font.Font(canvas, family="Segoe UI", size=9).metrics("linespace")
    assert view.height == 2 * views.PAD + line
    assert canvas.bbox(hint)[3] <= 20 + view.height


def test_shade_is_a_quarter_of_the_colour_on_the_graph_background() -> None:
    """The fill under a line is 25 % of its colour over the graph background #181818."""
    assert views.shade("#3794FF") == "#203752"


LABELS = {"cpu": "CPU", "gpu0": "GPU 0 NVIDIA GeForce GTX 1050", "ram": "RAM"}


def compact(canvas: tk.Canvas, s: Settings | None = None, scale: float = 1.0) -> views.CompactView:
    """A CompactView of two_metrics (or `s`) under a 20 px header."""
    return views.CompactView(canvas, s or two_metrics(), LABELS, scale=scale, top=20)


def test_compact_one_gauge_per_metric_with_percent_label_and_mean_r5(canvas: tk.Canvas) -> None:
    """R5: a gauge per visible metric filled from the bottom to the %, % and short label below,
    and a 2 px grey tick at the mean."""
    view = compact(canvas)
    view.update(NOW, {"cpu": 50.0, "gpu0": 7.0}, {"cpu": 25.0}, {})
    assert [g.metric.id for g in view.rows] == ["cpu", "gpu0"]
    cpu = view.rows[0]
    left, top, right, bottom = cpu.box
    assert (right - left, bottom - top) == (22, 80)
    assert canvas.coords(cpu.fill) == [left, top + 40, right, bottom]
    assert canvas.itemcget(cpu.fill, "fill") == CPU
    assert canvas.coords(cpu.tick) == [left, top + 60, right, top + 60]
    assert canvas.itemcget(cpu.tick, "fill") == views.BACKGROUND  # mean inside the fill: dark
    assert float(canvas.itemcget(cpu.tick, "width")) == 2
    assert text(canvas, cpu.pct) == "50 %"
    assert canvas.itemcget(cpu.pct, "fill") == CPU
    assert [text(canvas, g.label) for g in view.rows] == ["CPU", "GPU0"]
    assert canvas.itemcget(view.rows[1].tick, "state") == "hidden"  # no mean yet


def test_compact_warning_colour_r12(canvas: tk.Canvas) -> None:
    """R12: at 96 % (critical from 95 %) the fill and the % take the critical colour."""
    view = compact(canvas)
    view.update(NOW, {"cpu": 96.0}, {}, {})
    assert canvas.itemcget(view.rows[0].fill, "fill") == look.CRITICAL
    assert canvas.itemcget(view.rows[0].pct, "fill") == look.CRITICAL


def test_compact_na_empty_gauge_grey_text(canvas: tk.Canvas) -> None:
    """n/a: no fill, no mean tick, "n/a" in grey, after a reading had filled the gauge."""
    view = compact(canvas)
    view.update(NOW, {"cpu": 50.0}, {"cpu": 40.0}, {})
    view.update(NOW + 1, {"cpu": None}, {"cpu": None}, {})
    cpu = view.rows[0]
    assert canvas.itemcget(cpu.fill, "state") == "hidden"
    assert canvas.itemcget(cpu.tick, "state") == "hidden"
    assert text(canvas, cpu.pct) == "n/a"
    assert canvas.itemcget(cpu.pct, "fill") == views.SECONDARY


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_compact_texts_below_gauge_and_apart(canvas: tk.Canvas, scale: float) -> None:
    """Texts start under the gauge, the label under the %, and columns never overlap."""
    view = compact(canvas, scale=scale)
    view.update(NOW, {"cpu": 100.0, "gpu0": 100.0}, {}, {})
    for g in view.rows:
        assert canvas.bbox(g.pct)[1] >= g.box[3]
        assert canvas.bbox(g.label)[1] >= canvas.bbox(g.pct)[3] - 1  # bbox has a 1 px margin
    first, second = view.rows
    assert max(canvas.bbox(i)[2] for i in (first.pct, first.label)) < min(
        canvas.bbox(i)[0] for i in (second.pct, second.label)
    )
    assert all(canvas.bbox(i)[2] <= view.width for i in (second.pct, second.label))
    assert view.height >= canvas.bbox(second.label)[3] - 20


def test_compact_no_metric_shows_hint(canvas: tk.Canvas) -> None:
    """0 visible metrics: the hint "No metric shown" in grey, inside the view."""
    s = two_metrics()
    for m in s.metrics:
        m.visible = False
    view = compact(canvas, s)
    view.update(NOW, {}, {}, {})
    assert view.rows == []
    hint = item_text(canvas, "No metric shown")
    assert canvas.itemcget(hint, "fill") == views.SECONDARY
    assert canvas.bbox(hint)[2] <= view.width
    assert canvas.bbox(hint)[3] <= 20 + view.height


def test_compact_hint_in_french_fits_r23(
    canvas: tk.Canvas, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R23: in French the hint reads "Aucune mesure affichée" and fits the view."""
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    texts.language.cache_clear()
    view = compact(canvas, Settings())
    hint = item_text(canvas, "Aucune mesure affichée")
    assert canvas.bbox(hint)[2] <= view.width


def item_text(canvas: tk.Canvas, shown: str) -> int:
    """The one canvas item showing `shown`."""
    found = [i for i in canvas.find_all() if canvas.type(i) == "text" and text(canvas, i) == shown]
    assert len(found) == 1, shown
    return found[0]


def bar(canvas: tk.Canvas, s: Settings | None = None, scale: float = 1.0) -> views.BarView:
    """A BarView of two_metrics (or `s`) at the top of the canvas."""
    return views.BarView(canvas, s or two_metrics(), LABELS, scale=scale, top=0)


def test_bar_one_line_label_and_percent_per_metric_r6(canvas: tk.Canvas) -> None:
    """R6: one line "CPU 23 %  GPU0 7 %": labels grey, each % in its metric colour."""
    view = bar(canvas)
    view.update(NOW, {"cpu": 23.0, "gpu0": 7.0}, {}, {})
    assert [e.metric.id for e in view.rows] == ["cpu", "gpu0"]
    cpu_label, gpu_label = item_text(canvas, "CPU"), item_text(canvas, "GPU0")
    assert canvas.itemcget(cpu_label, "fill") == views.SECONDARY
    assert [text(canvas, e.pct) for e in view.rows] == ["23 %", "7 %"]
    assert [canvas.itemcget(e.pct, "fill") for e in view.rows] == [CPU, GPU]
    items = [cpu_label, view.rows[0].pct, gpu_label, view.rows[1].pct]
    boxes = [canvas.bbox(i) for i in items]
    assert all(a[2] <= b[0] for a, b in zip(boxes, boxes[1:], strict=False))  # left to right
    assert all(0 <= b[1] and b[3] <= view.height for b in boxes)  # one line, inside the bar
    assert boxes[-1][2] <= view.width


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_bar_height_and_widest_percent_fit(canvas: tk.Canvas, scale: float) -> None:
    """The bar is 22 px high (scaled) or the text height; "100 %" does not reach the next label."""
    view = bar(canvas, scale=scale)
    view.update(NOW, {"cpu": 100.0, "gpu0": 100.0}, {}, {})
    assert view.height >= look.scaled(22, scale)
    assert canvas.bbox(view.rows[0].pct)[2] <= canvas.bbox(item_text(canvas, "GPU0"))[0]
    assert canvas.bbox(view.rows[1].pct)[2] <= view.width


def test_bar_on_two_lines_r6_iss076(canvas: tk.Canvas) -> None:
    """R6, ISS-076: on two lines, 3 entries go 2 on the first line and 1 on the second, inside
    a bar twice one text line high and narrower than the one-line bar."""
    s = two_metrics()
    s.metrics[2].visible = True
    one = bar(canvas, s)
    two = views.TwoLineBar(canvas, s, LABELS, scale=1.0, top=100)
    boxes = [canvas.bbox(e.pct) for e in two.rows]
    assert boxes[0][1] == boxes[1][1] < boxes[2][1]
    assert boxes[1][3] <= boxes[2][1]  # the lines do not overlap
    assert all(100 <= b[1] and b[3] <= 100 + two.height and b[2] <= two.width for b in boxes)
    assert two.height == 2 * two.line
    assert two.width < one.width
    assert one.line == one.height >= look.scaled(views.BAR, 1.0)


def test_bar_warning_and_na_r12(canvas: tk.Canvas) -> None:
    """R12: at 85 % the % is in the warning colour; n/a is grey."""
    view = bar(canvas)
    view.update(NOW, {"cpu": 85.0, "gpu0": None}, {}, {})
    assert canvas.itemcget(view.rows[0].pct, "fill") == look.WARNING
    assert text(canvas, view.rows[1].pct) == "n/a"
    assert canvas.itemcget(view.rows[1].pct, "fill") == views.SECONDARY


def test_bar_no_metric_shows_hint(canvas: tk.Canvas) -> None:
    """0 visible metrics: the bar shows the hint, inside it."""
    view = bar(canvas, Settings())
    view.update(NOW, {}, {}, {})
    hint = item_text(canvas, "No metric shown")
    assert canvas.bbox(hint)[2] <= view.width
    assert canvas.bbox(hint)[3] <= view.height


def test_mean_in_french_r23(canvas: tk.Canvas, monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: in French the mean reads "moy. 18 %" and n/a reads "n/d"."""
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    texts.language.cache_clear()
    view = make(canvas)
    view.update(NOW, {"cpu": 23.0}, {"cpu": 18.0}, {})
    assert text(canvas, view.rows[0].avg) == "moy. 18 %"
    assert text(canvas, view.rows[1].pct) == "n/d"


@pytest.mark.parametrize(("scale", "lang"), [(1.0, "en"), (1.25, "en"), (1.0, "fr")])
def test_narrow_width_drops_mean_iss048(
    canvas: tk.Canvas, monkeypatch: pytest.MonkeyPatch, scale: float, lang: str
) -> None:
    """ISS-048, R22: at width 100 the mean does not fit: it is hidden, each label is still
    readable (not a lone "…") and nothing is drawn off either edge."""
    monkeypatch.setenv("PERFFLOAT_LANG", lang)
    texts.language.cache_clear()
    s = two_metrics()
    s.width = 100
    labels = {"cpu": "CPU", "gpu0": "GPU 0 NVIDIA GeForce GTX 1050", "ram": "RAM"}
    view = views.FullView(canvas, s, labels, scale=scale, top=20)
    view.update(NOW, {"cpu": 100.0, "gpu0": 100.0}, {"cpu": 100.0, "gpu0": 100.0}, {})
    width = look.scaled(100, scale)
    for row in view.rows:
        assert canvas.itemcget(row.avg, "state") == "hidden"
        assert text(canvas, row.label) not in ("", "…")
        assert canvas.bbox(row.label)[2] <= canvas.bbox(row.pct)[0]
        for item in (row.label, row.pct):
            x0, _, x1, _ = canvas.bbox(item)
            assert 0 <= x0 and x1 <= width
    assert text(canvas, view.rows[0].label) == "CPU"


def test_mean_shown_at_default_width_iss048(canvas: tk.Canvas) -> None:
    """ISS-048: at the default width the mean has room and stays shown."""
    view = make(canvas)
    assert all(canvas.itemcget(r.avg, "state") != "hidden" for r in view.rows)
