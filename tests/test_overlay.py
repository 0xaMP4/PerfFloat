"""Tests for the overlay window on a real Tk root.

Purpose: prove the shown window is on top and has no taskbar button (R1, R9, ISS-035), the
header and its pin and close buttons, dragging, the tick loop (ISS-023, ISS-024) and that
callback errors and failing samples are logged once with their traceback (ISS-018).
"""

import ctypes
import logging
import time
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import settings, winutil
from perffloat.history import History, Point
from perffloat.metrics import MetricInfo
from perffloat.ui import overlay, views

log = logging.getLogger("perffloat.tests")
INFOS = [MetricInfo("cpu", "CPU", "cpu", ""), MetricInfo("ram", "RAM", "ram", "")]


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test unless the test closed it."""
    r = tk.Tk()
    r.withdraw()
    yield r
    try:
        r.destroy()
    except tk.TclError as err:  # already closed by the close button
        log.info("root already destroyed: %s", err)


class Clock:
    """A clock the test moves by hand."""

    def __init__(self, now: float = 1000.0) -> None:
        """Start at `now`."""
        self.now = now

    def __call__(self) -> float:
        """The current time."""
        return self.now


def make(
    root: tk.Tk,
    sample: overlay.Sample | None = None,
    clock: Clock | None = None,
    history: History | None = None,
) -> overlay.Overlay:
    """An overlay of CPU and RAM at 10 % and 50 %, unless another sample is given."""
    o = overlay.Overlay(
        root,
        settings.defaults(INFOS),
        INFOS,
        history or History(3600),
        sample or (lambda: {"cpu": 10.0, "ram": 50.0}),
    )
    o.clock = clock or Clock()  # type: ignore[method-assign]  # a hand-moved clock in tests
    return o


def frame(o: overlay.Overlay) -> int:
    """The overlay's current frame handle."""
    return int(o.win.wm_frame(), 16)


def item_with_text(c: tk.Canvas, text: str) -> int:
    """The canvas item showing `text`."""
    found = [i for i in c.find_all() if c.type(i) == "text" and c.itemcget(i, "text") == text]
    assert len(found) == 1, text
    return found[0]


def click(o: overlay.Overlay, item: int) -> None:
    """Move the mouse onto a canvas item and press the left button there."""
    x0, y0, x1, y1 = o.canvas.bbox(item)
    x, y = (x0 + x1) // 2, (y0 + y1) // 2
    o.canvas.event_generate("<Motion>", x=x, y=y)
    o.canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    o.canvas.event_generate("<ButtonRelease-1>", x=x, y=y)


def test_shown_overlay_is_on_top_with_no_taskbar_button_r1_r9(root: tk.Tk) -> None:
    """R1, R9, ISS-035: the shown window's current frame is topmost and a tool window."""
    o = make(root)
    root.update()
    assert o.win.winfo_viewable()
    style = winutil._ex_style(frame(o))
    assert style is not None
    assert winutil.is_topmost(frame(o))
    assert style & winutil.WS_EX_TOOLWINDOW
    assert not style & winutil.WS_EX_APPWINDOW
    assert o.win.title() == "PerfFloat"


def test_header_has_name_pin_and_close_r9(root: tk.Tk) -> None:
    """R9: the header shows "PerfFloat" in grey, the pin (blue: on top) and close buttons."""
    o = make(root)
    c = o.canvas
    assert c.itemcget(item_with_text(c, "PerfFloat"), "fill") == views.SECONDARY
    assert c.itemcget(item_with_text(c, overlay.PINNED), "fill") == overlay.ACTIVE
    assert c.itemcget(item_with_text(c, overlay.CLOSE), "fill") == views.SECONDARY


def test_pin_click_turns_on_top_off_and_on_r1(root: tk.Tk) -> None:
    """R1: a click on the pin ends always-on-top (grey pin), a second click brings it back."""
    o = make(root)
    root.update()
    click(o, o.buttons["pin"][1])
    assert not o.settings.on_top
    assert not winutil.is_topmost(frame(o))
    assert o.canvas.itemcget(o.buttons["pin"][1], "text") == overlay.PIN
    o.canvas.event_generate("<Leave>")
    assert o.canvas.itemcget(o.buttons["pin"][1], "fill") == views.SECONDARY
    click(o, o.buttons["pin"][1])
    assert winutil.is_topmost(frame(o))
    assert o.canvas.itemcget(o.buttons["pin"][1], "fill") == overlay.ACTIVE


def test_pin_starts_unpinned_when_not_on_top_r1(root: tk.Tk) -> None:
    """R1, S08b audit #1: a window started with always-on-top off shows the grey unpinned pin."""
    s = settings.defaults(INFOS)
    s.on_top = False
    o = overlay.Overlay(root, s, INFOS, History(3600), lambda: {})
    root.update()
    pin = o.buttons["pin"][1]
    assert o.canvas.itemcget(pin, "text") == overlay.PIN
    assert o.canvas.itemcget(pin, "fill") == views.SECONDARY
    assert not winutil.is_topmost(frame(o))


def test_pin_refused_by_windows_keeps_shown_state(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Windows refuses the change (bad handle): the pin keeps showing the real state; logged."""
    o = make(root)
    root.update()
    monkeypatch.setattr(o, "frame", lambda: 0)
    with caplog.at_level(logging.WARNING, logger="perffloat.winutil"):
        o.toggle_pin()
    assert o.settings.on_top
    assert o.canvas.itemcget(o.buttons["pin"][1], "text") == overlay.PINNED
    assert [r.getMessage() for r in caplog.records] == [
        "winutil: SetWindowPos failed (error 1400), using the safe default"
    ]


def test_close_request_alt_f4_ends_the_program(root: tk.Tk) -> None:
    """S08b audit #2: a WM_CLOSE to the window (Alt+F4) ends the program, no hidden process."""
    o = make(root)
    root.update()
    assert ctypes.windll.user32.PostMessageW(frame(o), 0x0010, 0, 0)  # WM_CLOSE
    with pytest.raises(tk.TclError):
        for _ in range(10):
            root.update()
        root.winfo_exists()


def test_button_hover_colours(root: tk.Tk) -> None:
    """The mouse over a button lightens it on a darker square; leaving gives the rest colours."""
    o = make(root)
    root.update()
    rect, glyph = o.buttons["close"]
    x0, y0, x1, y1 = o.canvas.bbox(glyph)
    o.canvas.event_generate("<Motion>", x=(x0 + x1) // 2, y=(y0 + y1) // 2)
    assert o.canvas.itemcget(glyph, "fill") == views.TEXT
    assert o.canvas.itemcget(rect, "fill") == overlay.HOVER_BG
    o.canvas.event_generate("<Motion>", x=5, y=60)
    assert o.canvas.itemcget(glyph, "fill") == views.SECONDARY
    assert o.canvas.itemcget(rect, "fill") == overlay.BACKGROUND


def test_close_click_ends_the_program(root: tk.Tk) -> None:
    """The close button destroys the root, which ends mainloop."""
    o = make(root)
    root.update()
    click(o, o.buttons["close"][1])
    root.update()
    with pytest.raises(tk.TclError):
        root.winfo_exists()


def test_drag_by_header_moves_window(root: tk.Tk) -> None:
    """Dragging the header 100 px right and 50 px down moves the window as much."""
    o = make(root)
    root.update()
    x, y = o.win.winfo_x(), o.win.winfo_y()
    assert (x, y) == (o.settings.x, o.settings.y)
    name = item_with_text(o.canvas, "PerfFloat")
    press = {"x": 20, "y": 10, "rootx": x + 20, "rooty": y + 10}
    o.canvas.event_generate("<Motion>", x=20, y=10)
    o.canvas.event_generate("<ButtonPress-1>", **press)
    o.canvas.event_generate("<B1-Motion>", x=120, y=60, rootx=x + 120, rooty=y + 60)
    root.update()
    assert (o.win.winfo_x(), o.win.winfo_y()) == (x + 100, y + 50)
    assert "drag" in o.canvas.gettags(name)


def test_tick_adds_one_point_at_the_clock_time(root: tk.Tk) -> None:
    """Each tick stores the sample at the clock's time and shows it."""
    clock = Clock(1000.0)
    o = make(root, clock=clock)
    o.tick()
    clock.now = 1001.0
    o.tick()
    assert o.history.series("cpu", 0) == [(1000.0, 10.0), (1001.0, 10.0)]
    assert o.canvas.itemcget(o.view.rows[0].pct, "text") == "10 %"
    assert o.canvas.itemcget(o.view.rows[0].avg, "text") == "avg 10 %"


def test_default_clock_is_wall_clock_iss023() -> None:
    """ISS-023: the tick loop's clock is time.time (monotonic restarts at boot)."""
    assert overlay.Overlay.clock is time.time


class SpyHistory(History):
    """A History that records the calls of mean and series."""

    def __init__(self, keep: float) -> None:
        """Record nothing yet."""
        super().__init__(keep)
        self.means: list[float] = []
        self.since: list[float] = []

    def mean(self, metric_id: str, window: float, now: float) -> float | None:
        """Record `now`, then average."""
        self.means.append(now)
        return super().mean(metric_id, window, now)

    def series(self, metric_id: str, since: float) -> list[Point]:
        """Record `since`, then give the points."""
        self.since.append(since)
        return super().series(metric_id, since)


def test_means_at_most_once_a_second_series_only_shown_range_iss024(root: tk.Tk) -> None:
    """ISS-024: ticks at 0, 0.4, 0.9, 1.0 s work out means twice; the first series start at
    now - range, later ones at the last reading kept (ISS-043, owner's OK in S10)."""
    clock, spy = Clock(1000.0), SpyHistory(3600)
    o = make(root, clock=clock, history=spy)
    for now in (1000.0, 1000.4, 1000.9, 1001.0):
        clock.now = now
        o.tick()
    assert spy.means == [1000.0, 1000.0, 1001.0, 1001.0]  # two metrics
    assert spy.since[:2] == [1000.0 - o.settings.x_range_s] * 2
    assert spy.since[-2:] == [1000.9] * 2


def test_means_worked_out_again_when_clock_goes_back(root: tk.Tk) -> None:
    """A clock set back (time change) does not freeze the means for the hour it went back."""
    clock, spy = Clock(5000.0), SpyHistory(3600)
    o = make(root, clock=clock, history=spy)
    o.tick()
    clock.now = 1400.0
    o.tick()
    assert spy.means[-2:] == [1400.0, 1400.0]


def ticks_through_tk(root: tk.Tk, o: overlay.Overlay, count: int) -> None:
    """Run the tick `count` times as Tk callbacks (as mainloop does)."""
    for _ in range(count):
        root.after_idle(o.tick)
        root.update()


def test_tick_error_logged_with_traceback_once_and_loop_goes_on(
    root: tk.Tk, caplog: pytest.LogCaptureFixture
) -> None:
    """A tick raising ValueError is logged once with its traceback; the next tick is scheduled."""

    def broken(*_args: object) -> None:
        """Fail like a bug would (in the drawing: a failed sample shows n/a, ISS-044)."""
        raise ValueError("bad reading")

    o = make(root)
    o.view.update = broken  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR, logger="perffloat.ui.overlay"):
        ticks_through_tk(root, o, 3)
    records = [r for r in caplog.records if r.name == "perffloat.ui.overlay"]
    assert [r.getMessage() for r in records] == [
        "error in a window callback (later repeats not logged): ValueError: bad reading"
    ]
    assert records[0].exc_info is not None
    assert root.tk.call("after", "info")


def test_other_callback_error_logged_with_traceback(
    root: tk.Tk, caplog: pytest.LogCaptureFixture
) -> None:
    """Any error in a Tk callback (here an idle callback) reaches the log with its traceback."""
    make(root)
    root.after_idle(lambda: 1 / 0)
    with caplog.at_level(logging.ERROR, logger="perffloat.ui.overlay"):
        root.update()
    records = [r for r in caplog.records if r.name == "perffloat.ui.overlay"]
    assert [r.getMessage() for r in records] == [
        "error in a window callback (later repeats not logged): ZeroDivisionError: division by zero"
    ]
    assert records[0].exc_info is not None


def test_failing_sample_shows_na_logged_once_then_works_again_iss018(
    root: tk.Tk, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-018: a sample raising OSError each second is logged once; n/a shown; recovery logged."""
    failing = [True]

    def sample() -> dict[str, float | None]:
        """Fail like PDH can, until told to work."""
        if failing[0]:
            raise OSError("PdhCollectQueryData failed")
        return {"cpu": 30.0, "ram": 60.0}

    clock = Clock(1000.0)
    o = make(root, sample=sample, clock=clock)
    with caplog.at_level(logging.INFO, logger="perffloat.ui.overlay"):
        for _ in range(3):
            o.tick()
            clock.now += 1
        assert o.canvas.itemcget(o.view.rows[0].pct, "text") == "n/a"
        assert o.history.series("cpu", 0)[-1] == (1002.0, None)
        failing[0] = False
        o.tick()
    records = [r for r in caplog.records if r.name == "perffloat.ui.overlay"]
    assert [r.getMessage() for r in records] == [
        "sample failed, showing n/a until it works again",
        "sample works again",
    ]
    assert records[0].exc_info is not None
    assert o.canvas.itemcget(o.view.rows[0].pct, "text") == "30 %"


def test_fullscreen_app_in_front_keeps_test_overlay_iss060(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-060: whatever is in front on the PC running the tests (here every front window counts
    as fullscreen), an overlay under test stays shown."""
    monkeypatch.setattr(winutil, "fills_screen", lambda *_: True)
    o = make(root)
    root.update()
    o.fullscreen.look()
    root.update()
    assert o.win.winfo_viewable()
