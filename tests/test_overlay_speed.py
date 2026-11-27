"""Speed of the full-mode tick with a long, fast graph, on a real Tk root.

Purpose: prove a graph costs per pixel, not per point (ISS-043, R4): 6 metrics with 36 000
readings each (100 ms over 1 h) tick in under 20 ms, and every graph is still drawn; the
points kept between ticks are rebuilt when the clock goes back.
"""

import logging
import statistics
import time
import tkinter as tk
from collections.abc import Iterator
from dataclasses import replace

import pytest

from perffloat import settings
from perffloat.history import History
from perffloat.metrics import MetricInfo
from perffloat.ui import look, overlay, views

log = logging.getLogger("perffloat.tests")
INFOS = [
    MetricInfo("cpu", "CPU", "cpu", ""),
    MetricInfo("gpu0", "GPU 0", "gpu", "a"),
    MetricInfo("gpu1", "GPU 1", "gpu", "b"),
    MetricInfo("disk_c", "C:", "disk", "C:"),
    MetricInfo("disk_d", "D:", "disk", "D:"),
    MetricInfo("ram", "RAM", "ram", ""),
]
POINTS = 36_000  # 1 h at 100 ms
START = 1_000_000.0


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root."""
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


def test_long_fast_graph_ticks_in_20_ms_iss043_r4(root: tk.Tk) -> None:
    """ISS-043, R4: 6 metrics x 36 000 points: a tick takes under 20 ms and draws every graph."""
    s = replace(settings.defaults(INFOS), mode="full", interval_ms=100, x_range_s=3600)
    history = History(3600)
    for n in range(POINTS):
        history.add(START + n / 10, {i.id: float(n * 7 % 100) for i in INFOS})
    now = [START + POINTS / 10]
    o = overlay.Overlay(root, s, INFOS, history, lambda: {i.id: 50.0 for i in INFOS})
    o.clock = lambda: now[0]  # type: ignore[method-assign]  # a hand-moved clock
    o.tick()  # the first tick reads the whole range once
    took = []
    for _ in range(5):
        now[0] += 0.1
        begin = time.perf_counter()
        o.tick()
        took.append(time.perf_counter() - begin)
    log.info("tick times (ms): %s", [round(t * 1000, 1) for t in took])
    assert statistics.median(took) < 0.020
    assert isinstance(o.view, views.FullView)
    c = o.canvas
    for row in o.view.rows:
        shown = [c.coords(line) for _, line in row.lines if c.itemcget(line, "state") != "hidden"]
        width = row.box[2] - row.box[0]
        assert len(shown) == 1  # one unbroken line over the hour
        # At most 2 points (4 numbers) per pixel, plus a column cut at each edge.
        assert len(shown[0]) <= 4 * (width + 2 * look.COLUMN_PX)


def test_clock_set_back_rebuilds_the_kept_points(root: tk.Tk) -> None:
    """After the clock goes back 500 s, the next readings are drawn at once, not after 500 s."""
    s = replace(settings.defaults(INFOS[:1]), mode="full")
    now = [1000.0]
    o = overlay.Overlay(root, s, INFOS[:1], History(3600), lambda: {"cpu": 30.0})
    o.clock = lambda: now[0]  # type: ignore[method-assign]  # a hand-moved clock
    for step in range(10):
        now[0] = 1000.0 + step
        o.tick()
    for back in (500.0, 501.0, 502.0):
        now[0] = back
        o.tick()
    assert isinstance(o.view, views.FullView)
    row, c = o.view.rows[0], o.canvas
    shown = [c.coords(line) for _, line in row.lines if c.itemcget(line, "state") != "hidden"]
    assert len(shown) == 1
    assert len(shown[0]) == 6  # the readings at 500, 501 and 502
