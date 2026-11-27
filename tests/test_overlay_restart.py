"""Tests for an Explorer restart that goes wrong on the way (R8, ISS-079, ISS-080).

Purpose: prove that a new window Tk cannot make is tried again or the program closes saved,
that a new taskbar is docked into only once it answers, and the whole restart end to end on the
real timers. Fixtures and helpers of test_overlay_explorer.py.
"""

import logging
import time
import tkinter as tk

import pytest

from perffloat import dock
from perffloat.ui import docking, overlay
from test_overlay import frame
from test_overlay_dock import bar, press, taskbar
from test_overlay_explorer import (
    WatchedDock,
    by_hand,
    dpi_aware,
    explorer_restart,
    lost_bar,
    root,
    run,
    watched,
)

__all__ = ["by_hand", "dpi_aware", "root", "watched"]  # pytest fixtures used by name


def open_fails(
    o: overlay.Overlay,
    monkeypatch: pytest.MonkeyPatch,
    times: int,
    error: Exception | None = None,
) -> list[int]:
    """Make `o._open` raise `error` (default TclError) its first `times` calls, after starting a
    window as Tk does before it fails; returns the list the calls are counted in."""
    calls: list[int] = []
    real = o._open

    def failing() -> None:
        """Fail, half-made, while `times` is not reached."""
        calls.append(1)
        if len(calls) > times:
            real()
            return
        o.win = tk.Toplevel(o.root)  # half-made: must not stay behind
        raise error or tk.TclError("cannot make the window")

    monkeypatch.setattr(o, "_open", failing)
    return calls


def test_open_fails_once_tried_again_iss080(
    root: tk.Tk,
    by_hand: type[WatchedDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ISS-080: after an Explorer restart Tk cannot make the new window once: logged, the half-
    made one destroyed; the next look makes it, and it docks once the taskbar is back."""
    caplog.set_level(logging.INFO, "perffloat.ui.docking")
    o = bar(root, x=300, y=200)
    press(root, o, "dock")
    calls = open_fails(o, monkeypatch, times=1)
    explorer_restart(o, monkeypatch)
    o.docking.watch()
    root.update()
    assert calls == [1]
    assert not o.win.winfo_exists()
    assert [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.docking"][-1] == (
        "dock: the new window could not be made, tried again at the next look"
    )
    o.docking.watch()
    root.update()
    assert calls == [1, 1]
    assert o.win.winfo_exists()
    assert dock.user32.IsWindow(frame(o))
    assert (o.win.winfo_x(), o.win.winfo_y()) == (300, 200)
    monkeypatch.setattr(dock, "find_taskbar", taskbar)
    o.docking.watch()
    assert o.docking.docked
    assert o.settings.docked


def test_open_keeps_failing_closes_iss080(
    root: tk.Tk,
    by_hand: type[WatchedDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ISS-080: Tk never makes the new window: after REDOCK_TRIES looks the program closes, its
    settings and history saved, logged; it never runs on with no window."""
    caplog.set_level(logging.INFO, "perffloat.ui.docking")
    monkeypatch.setattr(docking, "REDOCK_TRIES", 3)
    o = bar(root)
    press(root, o, "dock")
    histories: list[int] = []
    o.save_history = lambda: histories.append(1)
    saves = o.saves  # type: ignore[attr-defined]
    calls = open_fails(o, monkeypatch, times=99)
    explorer_restart(o, monkeypatch)
    o.docking.watch()
    o.docking.watch()
    root.update()
    assert root.winfo_exists()
    assert o.saves == saves  # type: ignore[attr-defined]
    o.docking.watch()
    assert calls == [1, 1, 1]
    assert o.saves == saves + 1  # type: ignore[attr-defined]
    assert histories == [1]
    assert [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.docking"][-1] == (
        "dock: no window could be made after the Explorer restart, PerfFloat closes"
    )
    root.update()
    with pytest.raises(tk.TclError):
        root.winfo_exists()


def test_open_other_error_closes_saved_iss095(
    root: tk.Tk,
    by_hand: type[WatchedDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ISS-095: an error other than TclError while making the new window (a bad frame handle)
    is a failed try too: logged, the half-made window dropped; after the last try the program
    closes, saved, never runs on with no window."""
    caplog.set_level(logging.INFO, "perffloat.ui.docking")
    monkeypatch.setattr(docking, "REDOCK_TRIES", 2)
    o = bar(root)
    press(root, o, "dock")
    histories: list[int] = []
    o.save_history = lambda: histories.append(1)
    saves = o.saves  # type: ignore[attr-defined]
    calls = open_fails(o, monkeypatch, times=99, error=ValueError("invalid literal for int()"))
    explorer_restart(o, monkeypatch)
    o.docking.watch()
    root.update()
    assert not o.win.winfo_exists()
    assert root.winfo_exists()
    lines = [r for r in caplog.records if r.name == "perffloat.ui.docking"]
    assert lines[-1].getMessage() == (
        "dock: the new window could not be made, tried again at the next look"
    )
    assert lines[-1].exc_info is not None
    o.docking.watch()
    assert calls == [1, 1]
    assert o.saves == saves + 1  # type: ignore[attr-defined]
    assert histories == [1]
    assert [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.docking"][-1] == (
        "dock: no window could be made after the Explorer restart, PerfFloat closes"
    )


def test_explorer_restart_end_to_end_r8(
    root: tk.Tk, watched: type[WatchedDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R8 end to end, on the real timers: a docked bar, Explorer destroys its window, Tk fails
    the new window once, the taskbar comes back: a docked bar again, and the overlay never stops
    drawing for more than 2 update intervals."""
    o = bar(root, x=300, y=200, interval_ms=200)
    press(root, o, "dock")
    assert o.docking.docked
    ticks: list[float] = []
    o.sample = lambda: ticks.append(time.monotonic()) or {"cpu": 10.0, "ram": 50.0}
    run(root, 0.5)
    calls = open_fails(o, monkeypatch, times=1)
    explorer_restart(o, monkeypatch)
    run(root, 0.6)
    assert calls == [1, 1]
    assert o.win.winfo_exists()
    assert not o.docking.docked
    assert o.settings.docked
    monkeypatch.setattr(dock, "find_taskbar", taskbar)
    run(root, 0.6)
    assert o.docking.docked
    assert o.settings.docked
    assert (o.settings.x, o.settings.y) == (300, 200)
    gaps = [b - a for a, b in zip(ticks, ticks[1:], strict=False)]
    assert len(ticks) >= 7
    assert max(gaps) <= 2 * 0.2


def test_busy_new_taskbar_waited_for_iss079(
    root: tk.Tk,
    by_hand: type[WatchedDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ISS-079: the new taskbar is there but Explorer does not answer yet: no docking into it
    (that waited ~0.7 s, TRIALS.md Dock), logged; the next look, answered, docks."""
    caplog.set_level(logging.INFO, "perffloat.ui.docking")
    o = lost_bar(root, monkeypatch)
    monkeypatch.setattr(dock, "find_taskbar", taskbar)
    monkeypatch.setattr(dock, "busy", lambda _hwnd: True)
    docks = len(by_hand.widths)
    o.docking.watch()
    assert not o.docking.docked
    assert o.settings.docked
    assert len(by_hand.widths) == docks
    assert [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.docking"][-1] == (
        "dock: the new taskbar does not answer yet, looked at again"
    )
    monkeypatch.setattr(dock, "busy", lambda _hwnd: False)
    o.docking.watch()
    assert o.docking.docked
