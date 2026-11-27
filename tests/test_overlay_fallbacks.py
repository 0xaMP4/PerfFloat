"""Tests for the overlay's fallbacks, each one forced (ISS-107).

Purpose: prove the tick loop outlives a failed tick, close gives the taskbar its room back even
when it half fails, a refused always-on-top shows the real state, a new update interval leaves
one tick loop, and an unreadable display scale keeps the current one.
"""

import logging
import time
import tkinter as tk
from types import SimpleNamespace

import pytest

from perffloat import settings, store, winutil
from perffloat.ui import overlay, views
from test_overlay import frame, make, root
from test_overlay_scale import screen_at

__all__ = ["root"]  # the fixture of test_overlay.py


def booked(root: tk.Tk) -> list[str]:
    """The ids of the callbacks Tk has booked."""
    return [str(i) for i in root.tk.splitlist(root.tk.call("after", "info"))]


def messages(caplog: pytest.LogCaptureFixture, logger: str) -> list[str]:
    """The lines `logger` wrote."""
    return [r.getMessage() for r in caplog.records if r.name == logger]


def test_failed_tick_is_followed_by_the_next_one_iss107_r18(
    root: tk.Tk, caplog: pytest.LogCaptureFixture
) -> None:
    """R18, audit #4: one update fails; the overlay's own timer still runs the next ones."""
    o = make(root)
    o.settings.interval_ms = 20
    real, calls = o.view.update, []

    def fails_once(*args: object) -> None:
        """Fail on the first tick, then draw."""
        calls.append(args)
        if len(calls) == 1:
            raise ValueError("bad reading")
        real(*args)  # type: ignore[arg-type]

    o.view.update = fails_once  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR, logger="perffloat.ui.overlay"):
        end = time.monotonic() + 2
        while len(calls) < 2 and time.monotonic() < end:
            root.update()
    assert len(calls) >= 2
    assert o.canvas.itemcget(o.view.rows[0].pct, "text") == "10 %"
    assert messages(caplog, "perffloat.ui.overlay") == [
        "error in a window callback (later repeats not logged): ValueError: bad reading"
    ]


def test_close_during_a_failing_tick_closes_once_iss107(
    root: tk.Tk, caplog: pytest.LogCaptureFixture
) -> None:
    """Two closes while every tick fails: saved once, the program ends."""
    o = make(root)
    saves: list[str] = []
    o.save = lambda: saves.append("save")

    def broken(*_args: object) -> None:
        """Fail every tick."""
        raise ValueError("bad reading")

    o.view.update = broken  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR, logger="perffloat.ui.overlay"):
        root.update()
        o.close()
        o.close()
        root.update()
    assert saves == ["save"]
    with pytest.raises(tk.TclError):
        root.winfo_exists()
    assert len(messages(caplog, "perffloat.ui.overlay")) == 1


def test_close_undocks_when_the_field_take_raises_iss107_r7(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R7, audit #12: the settings window fails to close; the taskbar still gets its room back."""
    o = make(root)
    root.update()
    o.open_settings()
    undocked: list[str] = []

    def broken() -> None:
        """Fail while taking the typed field."""
        raise ValueError("bad field")

    monkeypatch.setattr(o.settings_window, "close", broken)
    monkeypatch.setattr(o.docking, "undock", lambda: undocked.append("undock"))
    with caplog.at_level(logging.ERROR, logger="perffloat.ui.overlay"):
        o.close()
        root.update()
    assert undocked == ["undock"]
    with pytest.raises(tk.TclError):
        root.winfo_exists()
    assert messages(caplog, "perffloat.ui.overlay") == [
        "error in a window callback (later repeats not logged): ValueError: bad field"
    ]


PIN_LOG = "always-on-top refused when the window opened: the pin shows off"


def opened_refused(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> overlay.Overlay:
    """An overlay Windows refused to pin as it opened; later calls work again."""
    monkeypatch.setattr(winutil, "_reported", set())
    with monkeypatch.context() as refusing:
        refusing.setattr(winutil.user32, "SetWindowPos", lambda *_: 0)
        return make(root)


def shows_pin_off(o: overlay.Overlay) -> None:
    """The pin is drawn grey and unpinned."""
    pin = o.buttons["pin"][1]
    assert o.canvas.itemcget(pin, "text") == overlay.PIN
    assert o.canvas.itemcget(pin, "fill") == views.SECONDARY


def test_topmost_refused_at_open_shows_pin_off_iss107_r1(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R1, R14, ISS-114: Windows refuses always-on-top at start: the pin shows off, and the
    next start still finds the pinned wish in settings.json."""
    with caplog.at_level(logging.WARNING):
        o = opened_refused(root, monkeypatch)
        shows_pin_off(o)
    assert messages(caplog, "perffloat.ui.overlay") == [PIN_LOG]
    [refusal] = messages(caplog, "perffloat.winutil")
    assert refusal.startswith("winutil: SetWindowPos failed")
    file = store.JsonFile("settings.json")
    o.save = lambda: file.save(settings.to_dict(o.settings))
    o.close()
    root.update()
    saved = store.JsonFile("settings.json").load()
    assert saved is not None and saved["on_top"] is True


def test_pin_click_after_refusal_pins_iss114_r1(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1: after a refusal at open, one click asks again and pins."""
    o = opened_refused(root, monkeypatch)
    o.toggle_pin()
    pin = o.buttons["pin"][1]
    assert o.settings.on_top
    assert winutil.is_topmost(frame(o))
    assert o.canvas.itemcget(pin, "text") == overlay.PINNED


def test_pin_click_refused_again_is_logged_iss114_r1(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A click Windows refuses again: pin still off, a warning, nothing saved."""
    with caplog.at_level(logging.WARNING, logger="perffloat.ui.overlay"):
        o = opened_refused(root, monkeypatch)
        saves: list[str] = []
        o.save = lambda: saves.append("save")
        monkeypatch.setattr(winutil.user32, "SetWindowPos", lambda *_: 0)
        o.toggle_pin()
        shows_pin_off(o)
    assert o.settings.on_top
    assert saves == []
    assert messages(caplog, "perffloat.ui.overlay") == [
        PIN_LOG,
        "always-on-top refused on a pin click: the pin shows off",
    ]


def test_mode_change_after_refusal_keeps_pin_off_iss114_r1(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The view redrawn after a refusal still shows the real state; the wish is kept."""
    o = opened_refused(root, monkeypatch)
    root.update()
    old = o.canvas
    o.next_mode()
    root.update()
    assert o.canvas is not old
    shows_pin_off(o)
    assert o.settings.on_top


def test_undock_after_refusal_asks_for_the_shown_state_iss114_r1(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Undocking must not pin the window behind a pin that shows off."""
    o = opened_refused(root, monkeypatch)
    asked: list[bool] = []

    def record(_hwnd: int, on: bool) -> bool:
        """Note what Windows is asked, and accept."""
        asked.append(on)
        return True

    monkeypatch.setattr(winutil, "set_topmost", record)
    o.docking.dock = SimpleNamespace(undock=lambda: None)  # type: ignore[assignment]
    assert o.docking.undock()
    assert asked == [False]
    shows_pin_off(o)


def test_apply_leaves_one_booked_tick_iss107(root: tk.Tk) -> None:
    """Audit: a new update interval drops the tick booked at the old one (no second loop)."""
    o = make(root)
    root.update()
    old = o._next
    assert old in booked(root)
    o.settings.interval_ms = 60_000
    o.apply()
    assert old not in booked(root)
    assert o._next in booked(root)


def test_unreadable_scale_keeps_the_current_one_iss107(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Audit: at 125 %, Windows stops telling the scale: 125 % and the drawing are kept."""
    real = winutil.dpi_scale
    screen_at(monkeypatch, 1.25)
    o = make(root)
    root.update()
    canvas = o.canvas
    monkeypatch.setattr(winutil, "dpi_scale", real)
    monkeypatch.setattr(winutil, "_reported", set())
    monkeypatch.setattr(winutil.user32, "GetDpiForWindow", lambda _hwnd: 0)
    with caplog.at_level(logging.INFO):
        o._rescale()
    assert o.scale == 1.25
    assert o.canvas is canvas
    assert messages(caplog, "perffloat.ui.screen") == []
    [failure] = messages(caplog, "perffloat.winutil")
    assert failure.startswith("winutil: GetDpiForWindow failed")
