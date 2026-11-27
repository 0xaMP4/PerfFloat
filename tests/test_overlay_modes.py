"""Tests for the overlay's modes and buttons on a real Tk root.

Purpose: prove the mode button cycles full, compact and bar (R5, R6, R9), the bar's hover
buttons and drag (R6), and that a button acts only when released over it (ISS-049).
"""

import logging
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import settings
from perffloat.history import History
from perffloat.ui import look, overlay, views
from test_overlay import INFOS, Clock, click, item_with_text, make

log = logging.getLogger("perffloat.tests")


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


def test_close_pressed_then_released_off_it_does_nothing_iss049(root: tk.Tk) -> None:
    """ISS-049: pressing close and sliding off before releasing leaves the program open."""
    o = make(root)
    root.update()
    x0, y0, x1, y1 = o.canvas.bbox(o.buttons["close"][1])
    x, y = (x0 + x1) // 2, (y0 + y1) // 2
    o.canvas.event_generate("<Motion>", x=x, y=y)
    o.canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    o.canvas.event_generate("<B1-Motion>", x=5, y=60)
    o.canvas.event_generate("<ButtonRelease-1>", x=5, y=60)
    root.update()
    assert root.winfo_exists()


def test_pin_released_off_it_does_nothing_iss049(root: tk.Tk) -> None:
    """ISS-049: the same for the pin: always-on-top stays as it was."""
    o = make(root)
    root.update()
    x0, y0, x1, y1 = o.canvas.bbox(o.buttons["pin"][1])
    o.canvas.event_generate("<Motion>", x=(x0 + x1) // 2, y=(y0 + y1) // 2)
    o.canvas.event_generate("<ButtonPress-1>", x=(x0 + x1) // 2, y=(y0 + y1) // 2)
    o.canvas.event_generate("<ButtonRelease-1>", x=x1 + 30, y=y1 + 30)
    assert o.settings.on_top


def switch_mode(root: tk.Tk, o: overlay.Overlay) -> None:
    """Show the buttons (bar mode hides them), click the mode button, let the window rebuild."""
    o.canvas.event_generate("<Enter>", x=1, y=1)
    click(o, o.buttons["mode"][1])
    root.update()


def test_mode_button_cycles_full_compact_bar_full_r9(root: tk.Tk) -> None:
    """R5, R6, R9: each click on the mode button shows the next mode; the window takes its size;
    the bar has no header."""
    clock = Clock(1000.0)
    o = make(root, clock=clock)
    o.tick()
    root.update()
    c = o.canvas
    assert c.itemcget(item_with_text(c, overlay.MODE), "fill") == views.SECONDARY
    assert isinstance(o.view, views.FullView)
    full_height = o.win.winfo_height()
    switch_mode(root, o)
    assert o.settings.mode == "compact"
    assert isinstance(o.view, views.CompactView)
    assert o.canvas.itemcget(o.view.rows[0].pct, "text") == "10 %"  # shown at once, no tick wait
    item_with_text(o.canvas, "PerfFloat")
    header = look.scaled(overlay.HEADER, o.scale)
    assert o.canvas.winfo_reqheight() == header + o.view.height
    assert o.win.winfo_height() == header + o.view.height + 2  # 1 px border
    assert o.win.winfo_height() != full_height
    switch_mode(root, o)
    assert o.settings.mode == "bar"
    assert isinstance(o.view, views.BarView)
    assert o.canvas.itemcget(o.view.rows[1].pct, "text") == "50 %"
    c = o.canvas
    assert "PerfFloat" not in [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"]
    assert o.win.winfo_height() == o.view.height + 2
    switch_mode(root, o)
    assert o.settings.mode == "full"
    assert isinstance(o.view, views.FullView)
    assert o.win.winfo_height() == full_height


def bar_overlay(root: tk.Tk) -> overlay.Overlay:
    """An overlay started in bar mode, away from the real mouse pointer: a window opening under
    it gets a real Enter and shows its buttons (ISS-060)."""
    s = settings.defaults(INFOS)
    s.mode = "bar"
    s.y = 100 if root.winfo_pointery() > 300 else 400
    o = overlay.Overlay(root, s, INFOS, History(3600), lambda: {"cpu": 10.0, "ram": 50.0})
    root.update()
    return o


def test_bar_buttons_show_only_while_mouse_is_over_r6_r9(root: tk.Tk) -> None:
    """R6, R9: in bar mode mode, pin and close are hidden until the mouse is over the bar."""
    o = bar_overlay(root)

    def states() -> set[str]:
        """The states of every button item."""
        return {o.canvas.itemcget(i, "state") for b in o.buttons.values() for i in b}

    assert set(o.buttons) == {"mode", "pin", "dock", "close"}  # dock added in S13b (owner)
    assert states() == {"hidden"}
    o.canvas.event_generate("<Enter>", x=1, y=1)
    assert states() == {"normal"}
    o.canvas.event_generate("<Leave>", x=1, y=1)
    assert states() == {"hidden"}


def test_bar_buttons_right_of_the_entries(root: tk.Tk) -> None:
    """Shown buttons sit at the right end of the bar and cover no entry."""
    o = bar_overlay(root)
    o.canvas.event_generate("<Enter>", x=1, y=1)
    mode_left = o.canvas.bbox(o.buttons["mode"][0])[0]
    assert all(o.canvas.bbox(e.pct)[2] <= mode_left for e in o.view.rows)
    assert o.canvas.bbox(o.buttons["close"][0])[2] <= o.canvas.winfo_reqwidth() + 1


def test_bar_drags_from_a_label_r6(root: tk.Tk) -> None:
    """R6: dragging the bar by a label 40 px right and 10 px down moves the window as much."""
    o = bar_overlay(root)
    x, y = o.win.winfo_x(), o.win.winfo_y()
    x0, y0, x1, y1 = o.canvas.bbox(item_with_text(o.canvas, "CPU"))
    px, py = (x0 + x1) // 2, (y0 + y1) // 2
    o.canvas.event_generate("<Motion>", x=px, y=py)
    o.canvas.event_generate("<ButtonPress-1>", x=px, y=py, rootx=x + px, rooty=y + py)
    to = {"x": px + 40, "y": py + 10, "rootx": x + px + 40, "rooty": y + py + 10}
    o.canvas.event_generate("<B1-Motion>", **to)
    root.update()
    assert (o.win.winfo_x(), o.win.winfo_y()) == (x + 40, y + 10)


def test_narrow_full_hides_title_under_buttons_iss048(root: tk.Tk) -> None:
    """ISS-048: at width 100 the title does not fit left of the four buttons and is hidden,
    not half covered; back at 260 it shows again."""
    o = make(root)
    o.settings.width = 100
    o.apply()
    root.update()
    assert o.canvas.itemcget(item_with_text(o.canvas, "PerfFloat"), "state") == "hidden"
    o.settings.width = 260
    o.apply()
    root.update()
    title = item_with_text(o.canvas, "PerfFloat")
    assert o.canvas.itemcget(title, "state") != "hidden"
    assert o.canvas.bbox(title)[2] <= o.canvas.coords(o.buttons["mode"][0])[0]
