"""Tests for the overlay's window state on a real Tk root.

Purpose: prove mode, pin and place are saved as soon as they change (ISS-045, ISS-056), a drag
saves once at its end, closing saves (R14), and the saved place is brought onto a screen at
start (R16).
"""

import logging
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import settings
from perffloat.history import History
from perffloat.ui import overlay
from test_overlay import INFOS, click, item_with_text, make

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


def counted(o: overlay.Overlay) -> list[str]:
    """Record each save of `o`'s settings, with the mode it saved."""
    saves: list[str] = []
    o.save = lambda: saves.append(o.settings.mode)
    return saves


def test_mode_change_saved_at_once_iss056(root: tk.Tk) -> None:
    """ISS-056: switching the mode saves the settings once, with the new mode."""
    o = make(root)
    root.update()
    saves = counted(o)
    click(o, o.buttons["mode"][1])
    root.update()
    assert saves == ["compact"]


def test_pin_change_saved_at_once_r14_iss045(root: tk.Tk) -> None:
    """R14, ISS-045: unpinning saves the settings once, with always-on-top off."""
    o = make(root)
    root.update()
    saves = counted(o)
    click(o, o.buttons["pin"][1])
    assert not o.settings.on_top
    assert saves == ["full"]


def test_pin_refused_not_saved(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """When Windows refuses the pin change, nothing changes and nothing is saved."""
    o = make(root)
    root.update()
    saves = counted(o)
    monkeypatch.setattr(overlay.winutil, "set_topmost", lambda _hwnd, _on: False)
    click(o, o.buttons["pin"][1])
    assert o.settings.on_top
    assert saves == []


def drag(o: overlay.Overlay, dx: int, dy: int, release: bool = True) -> None:
    """Drag the window by its name `dx`, `dy` px, releasing the button at the end or not."""
    x, y = o.win.winfo_x(), o.win.winfo_y()
    x0, y0, x1, y1 = o.canvas.bbox(item_with_text(o.canvas, "PerfFloat"))
    px, py = (x0 + x1) // 2, (y0 + y1) // 2
    o.canvas.event_generate("<Motion>", x=px, y=py)
    o.canvas.event_generate("<ButtonPress-1>", x=px, y=py, rootx=x + px, rooty=y + py)
    to = {"x": px + dx, "y": py + dy, "rootx": x + px + dx, "rooty": y + py + dy}
    if dx or dy:
        o.canvas.event_generate("<B1-Motion>", **to)
    o.root.update()
    if release:
        o.canvas.event_generate("<ButtonRelease-1>", **to)


def test_drag_saves_new_place_once_at_release_r14(root: tk.Tk) -> None:
    """R14: a drag saves nothing while moving, then the new place once when released."""
    o = make(root)
    root.update()
    x, y = o.win.winfo_x(), o.win.winfo_y()
    saves = counted(o)
    drag(o, 40, 10, release=False)
    assert saves == []
    o.canvas.event_generate("<ButtonRelease-1>", x=1, y=1)
    assert (o.settings.x, o.settings.y) == (x + 40, y + 10)
    assert saves == ["full"]


def test_quick_drag_saves_place_of_last_move_r14(root: tk.Tk) -> None:
    """R14 (S11a audit #1): a release that comes with the last move, before Tk has moved the
    window, still saves the place that move asked for, once."""
    o = make(root)
    root.update()
    x, y = o.win.winfo_x(), o.win.winfo_y()
    saves = counted(o)
    x0, y0, x1, y1 = o.canvas.bbox(item_with_text(o.canvas, "PerfFloat"))
    px, py = (x0 + x1) // 2, (y0 + y1) // 2
    o.canvas.event_generate("<Motion>", x=px, y=py)
    o.canvas.event_generate("<ButtonPress-1>", x=px, y=py, rootx=x + px, rooty=y + py)
    to = {"x": px + 30, "y": py + 7, "rootx": x + px + 30, "rooty": y + py + 7}
    o.canvas.event_generate("<B1-Motion>", **to)
    o.canvas.event_generate("<ButtonRelease-1>", **to)  # no update in between
    assert (o.settings.x, o.settings.y) == (x + 30, y + 7)
    assert saves == ["full"]
    root.update()
    assert (o.win.winfo_x(), o.win.winfo_y()) == (x + 30, y + 7)


def test_click_without_moving_not_saved(root: tk.Tk) -> None:
    """Pressing and releasing on the header without moving saves nothing."""
    o = make(root)
    root.update()
    saves = counted(o)
    drag(o, 0, 0)
    assert saves == []


def test_close_saves_r14(root: tk.Tk) -> None:
    """R14: closing saves the settings once."""
    o = make(root)
    root.update()
    saves = counted(o)
    o.close()
    assert saves == ["full"]


def started_at(root: tk.Tk, x: int, y: int) -> overlay.Overlay:
    """An overlay whose saved place is (x, y), shown."""
    s = settings.defaults(INFOS)
    s.x, s.y = x, y
    o = overlay.Overlay(root, s, INFOS, History(3600), lambda: {"cpu": 10.0, "ram": 50.0})
    root.update()
    return o


def test_saved_place_off_screen_opens_on_main_screen_r16(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R16: saved at x=5000 with only a 1536 x 864 screen left, the window opens at its right
    edge, fully on it, and that place is what is kept (logged)."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [(0, 0, 1536, 864)])
    caplog.set_level(logging.INFO, "perffloat.ui.screen")
    o = started_at(root, 5000, 100)
    x = 1536 - o.win.winfo_width()
    assert (o.win.winfo_x(), o.win.winfo_y()) == (x, 100)
    assert (o.settings.x, o.settings.y) == (x, 100)
    assert f"place 5000,100 is not fully on a screen, moved to {x},100" in caplog.messages


def test_wider_mode_at_screen_edge_stays_on_screen_r16(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R16 (S11a review): the bar at the right edge switched to the wider full view is pulled
    back fully onto the screen at once, and that place is kept."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [(0, 0, 1536, 864)])
    s = settings.defaults(INFOS)
    s.mode, s.y = "bar", 100
    s.width = 500  # full clearly wider than the 4-button bar, whatever Tk's scale (S13b, owner)
    o = overlay.Overlay(root, s, INFOS, History(3600), lambda: {"cpu": 10.0, "ram": 50.0})
    root.update()
    o.win.geometry(f"+{1536 - o.win.winfo_width()}+100")
    s.x = 1536 - o.win.winfo_width()
    root.update()
    o.next_mode()  # bar -> full
    root.update()
    assert o.win.winfo_x() + o.win.winfo_width() == 1536
    assert (s.x, s.y) == (o.win.winfo_x(), 100)


def test_saved_place_on_screen_kept(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """A saved place on a screen is where the window opens."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [(0, 0, 1536, 864)])
    o = started_at(root, 300, 200)
    assert (o.win.winfo_x(), o.win.winfo_y()) == (300, 200)


def test_screen_list_refused_uses_tk_main_screen(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When Windows cannot list the screens, the window is still brought onto Tk's main
    screen (winutil logs the refusal, test_winutil)."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [])
    o = started_at(root, 5000, 100)
    assert o.win.winfo_x() + o.win.winfo_width() == root.winfo_screenwidth()


TASKBAR_SCREEN = (0, 0, 1536, 864)
ABOVE_TASKBAR = (0, 0, 1536, 824)  # its work area, the taskbar 40 px high at the bottom


def test_saved_place_off_screen_stays_above_taskbar_r16_iss109(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R16, ISS-109: a place off every screen comes back inside the work area, so the window
    does not cover the taskbar's clock and tray."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [TASKBAR_SCREEN])
    monkeypatch.setattr(overlay.winutil, "work_area", lambda _screen: ABOVE_TASKBAR)
    o = started_at(root, 9000, 5000)
    place = (1536 - o.win.winfo_width(), 824 - o.win.winfo_height())
    assert (o.win.winfo_x(), o.win.winfo_y()) == place
    assert (o.settings.x, o.settings.y) == place


def test_place_over_taskbar_but_on_screen_kept_r14(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R14: a window left fully on a screen, over the taskbar, reopens there."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [TASKBAR_SCREEN])
    monkeypatch.setattr(overlay.winutil, "work_area", lambda _screen: (0, 0, 1536, 120))
    o = started_at(root, 300, 200)
    assert (o.win.winfo_x(), o.win.winfo_y()) == (300, 200)
    assert (o.settings.x, o.settings.y) == (300, 200)
