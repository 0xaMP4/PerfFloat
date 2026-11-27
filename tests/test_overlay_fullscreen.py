"""Tests for the overlay hiding while a fullscreen app is in front on its screen (R13).

Purpose: prove a fullscreen app hides the overlay, its end brings it back still on top with no
taskbar button (R1, R9), each change is logged once, and a failing check keeps watching.
"""

import logging
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import winutil
from perffloat.ui import fullscreen, overlay
from test_overlay import frame, make


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test."""
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


def shown(o: overlay.Overlay) -> bool:
    """True when Windows shows the overlay's window."""
    return bool(winutil.user32.IsWindowVisible(frame(o)))


def test_fullscreen_app_hides_then_shows_r13_r1(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R13, R1: a fullscreen app in front hides the overlay; once it is gone the overlay is
    back, still on top and with no taskbar button. Each change is logged once."""
    caplog.set_level(logging.INFO, "perffloat.ui.fullscreen")
    front = {"full": True}
    monkeypatch.setattr(fullscreen.winutil, "fullscreen_app_on_screen", lambda _h: front["full"])
    o = make(root)
    root.update()
    assert shown(o)
    o.fullscreen.look()
    o.fullscreen.look()
    root.update()
    assert not shown(o)
    front["full"] = False
    o.fullscreen.look()
    o.fullscreen.look()
    root.update()
    assert shown(o)
    assert winutil.is_topmost(frame(o))
    style = winutil.user32.GetWindowLongW(frame(o), winutil.GWL_EXSTYLE)
    assert style & winutil.WS_EX_TOOLWINDOW
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.fullscreen"]
    assert lines == ["fullscreen app on this screen, hidden", "fullscreen app gone, shown again"]


def test_overlay_watches_once_a_second_r13(root: tk.Tk) -> None:
    """R13: from the start, the next look for a fullscreen app is booked 1 s ahead."""
    o = make(root)
    assert fullscreen.WATCH_MS == 1000
    assert o.fullscreen.booked in root.tk.call("after", "info")


def test_watch_error_keeps_watching(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """A check that raises (Tk logs it) still leaves the next check booked."""

    def refused(_hwnd: int) -> bool:
        """A check that fails."""
        raise OSError("refused")

    o = make(root)
    monkeypatch.setattr(fullscreen.winutil, "fullscreen_app_on_screen", refused)
    root.tk.call("after", "cancel", o.fullscreen.booked)
    with pytest.raises(OSError):
        o.fullscreen.look()
    assert o.fullscreen.booked in root.tk.call("after", "info")
