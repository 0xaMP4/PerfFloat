"""Tests for a docked bar across an Explorer restart (R7, R8).

Purpose: prove a docked bar is checked once a second on its own timer, and that when Windows
destroys its window with the taskbar (an Explorer restart) the overlay gets a new floating
window with the old one's style, place and watch. `dock.Dock` is faked; the window is destroyed
for real with DestroyWindow, as Explorer does it.
"""

import logging
import time
import tkinter as tk
from collections.abc import Iterator
from ctypes import wintypes

import pytest

from perffloat import dock, winutil
from perffloat.ui import docking, overlay
from test_overlay import frame
from test_overlay_dock import FakeDock, bar, press, taskbar

log = logging.getLogger("perffloat.tests")
REAL_DOCK = dock.Dock
dock.user32.DestroyWindow.argtypes = [wintypes.HWND]
dock.user32.DestroyWindow.restype = wintypes.BOOL


@pytest.fixture(scope="module", autouse=True)
def dpi_aware() -> None:
    """Real pixels, as app.py sets before its first window (docking needs them)."""
    winutil.enable_dpi_awareness()


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test unless the test closed it."""
    r = tk.Tk()
    r.withdraw()
    yield r
    try:
        r.destroy()
    except tk.TclError as err:  # already closed by Overlay.close
        log.info("root already destroyed: %s", err)


class WatchedDock(FakeDock):
    """A FakeDock whose check() counts its calls and says what Windows says of the window."""

    checks = 0
    error: Exception | None = None  # raised by check() when set
    strip_lost = False  # check() undocks, as dock.Dock does when the strip is gone

    def __init__(self, win: tk.Toplevel, width: int) -> None:
        """Remember the window's frame, as dock.Dock does."""
        super().__init__(win, width)
        self.frame = int(win.wm_frame(), 16)

    def check(self) -> bool:
        """Count the call; False once the window is gone."""
        WatchedDock.checks += 1
        if WatchedDock.error is not None:
            raise WatchedDock.error
        if WatchedDock.strip_lost:
            self.undock()
        return bool(dock.user32.IsWindow(self.frame))


@pytest.fixture
def watched(monkeypatch: pytest.MonkeyPatch) -> type[WatchedDock]:
    """`dock.Dock` faked (docking allowed, checks counted) on a faked taskbar with room for the
    bar, the watch every 50 ms instead of a second."""
    FakeDock.answer, FakeDock.calls, FakeDock.widths = True, [], []
    WatchedDock.checks, WatchedDock.error, WatchedDock.strip_lost = 0, None, False
    monkeypatch.setattr(dock, "Dock", WatchedDock)
    monkeypatch.setattr(dock, "find_taskbar", taskbar)
    monkeypatch.setattr(docking, "CHECK_MS", 50)
    return WatchedDock


@pytest.fixture
def by_hand(watched: type[WatchedDock], monkeypatch: pytest.MonkeyPatch) -> type[WatchedDock]:
    """`watched`, but the timer never looks: each look is a `watch()` call of the test."""
    monkeypatch.setattr(docking, "CHECK_MS", 600_000)
    return watched


def lost_bar(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> overlay.Overlay:
    """A docked bar at 300,200 whose window Explorer destroyed, seen by one look: a new floating
    bar, no taskbar yet."""
    o = bar(root, x=300, y=200)
    press(root, o, "dock")
    explorer_restart(o, monkeypatch)
    o.docking.watch()
    root.update()
    return o


def run(root: tk.Tk, seconds: float) -> None:
    """Let Tk run its timers for `seconds`."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.01)


def explorer_restart(o: overlay.Overlay, monkeypatch: pytest.MonkeyPatch) -> None:
    """Destroy the docked window as Explorer does when it restarts; no taskbar meanwhile."""
    monkeypatch.setattr(dock, "find_taskbar", lambda: None)
    assert dock.user32.DestroyWindow(frame(o))


def test_docked_bar_checked_on_its_own_timer_r7(root: tk.Tk, watched: type[WatchedDock]) -> None:
    """R7: a docked bar is checked by its own timer, not by the tick (taskbar calls can block
    ~9 s while Explorer starts, TRIALS.md Dock)."""
    o = bar(root)
    press(root, o, "dock")
    checks = watched.checks
    o.tick()
    assert watched.checks == checks
    run(root, 0.3)
    assert watched.checks > checks


def test_floating_bar_never_checked(root: tk.Tk, watched: type[WatchedDock]) -> None:
    """A floating bar has nothing to keep in the taskbar: no check."""
    bar(root)
    run(root, 0.3)
    assert watched.checks == 0


def test_check_error_keeps_watching(
    root: tk.Tk, watched: type[WatchedDock], caplog: pytest.LogCaptureFixture
) -> None:
    """An error in a check is logged once and the next check still runs."""
    caplog.set_level(logging.INFO, "perffloat.ui.overlay")
    o = bar(root)
    press(root, o, "dock")
    watched.error = OSError("taskbar gone")
    run(root, 0.3)
    assert [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.overlay"] == [
        "error in a window callback (later repeats not logged): OSError: taskbar gone"
    ]
    checks = watched.checks
    watched.error = None
    run(root, 0.3)
    assert watched.checks > checks
    assert o.docking.docked


def test_lost_window_gets_new_floating_bar_r8(
    root: tk.Tk,
    watched: type[WatchedDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R8, TRIALS.md Dock: Explorer destroys the docked window with the taskbar: the next check
    gives a new floating bar at the floating place, with no taskbar button, on top, drawing and
    watched for fullscreen apps; logged."""
    caplog.set_level(logging.INFO, "perffloat.ui.docking")
    o = bar(root, x=300, y=200)
    press(root, o, "dock")
    old = o.win
    explorer_restart(o, monkeypatch)
    reads: list[float] = []
    o.sample = lambda: reads.append(1.0) or {"cpu": 10.0, "ram": 50.0}
    o.docking.watch()
    root.update()
    assert o.win is not old
    assert not old.winfo_exists()
    assert not o.docking.docked
    assert dock.user32.IsWindow(frame(o))
    assert (o.win.winfo_x(), o.win.winfo_y()) == (300, 200)
    assert winutil.is_topmost(frame(o))
    style = winutil.user32.GetWindowLongW(frame(o), winutil.GWL_EXSTYLE)
    assert style & winutil.WS_EX_TOOLWINDOW
    assert reads  # the tick runs on the new window
    assert o.fullscreen.win is o.win
    assert not o.fullscreen.paused
    assert "dock: window destroyed with the taskbar, a new floating bar" in [
        r.getMessage() for r in caplog.records if r.name == "perffloat.ui.docking"
    ]


def test_explorer_restart_docks_again_r7(
    root: tk.Tk, by_hand: type[WatchedDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R7, TRIALS.md Dock: after the restart the new bar docks again at the first look that
    finds the new taskbar; until then it floats, still marked docked (a close then docks it at
    the next start)."""
    o = lost_bar(root, monkeypatch)
    o.docking.watch()
    assert not o.docking.docked
    assert o.settings.docked
    saves = o.saves  # type: ignore[attr-defined]
    monkeypatch.setattr(dock, "find_taskbar", taskbar)
    o.docking.watch()
    assert o.docking.docked
    assert o.settings.docked
    assert o.saves == saves + 1  # type: ignore[attr-defined]
    assert by_hand.widths[-1] == o.win.winfo_reqwidth()
    assert o.fullscreen.paused


def test_no_taskbar_after_restart_floats_r8(
    root: tk.Tk,
    by_hand: type[WatchedDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R8: no new taskbar after REDOCK_TRIES looks: the bar stays floating, no longer marked
    docked, saved, logged; later looks try nothing."""
    caplog.set_level(logging.INFO, "perffloat.ui.docking")
    monkeypatch.setattr(docking, "REDOCK_TRIES", 3)
    o = lost_bar(root, monkeypatch)
    saves = o.saves  # type: ignore[attr-defined]
    o.docking.watch()
    o.docking.watch()
    assert o.settings.docked
    o.docking.watch()
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.saves == saves + 1  # type: ignore[attr-defined]
    assert [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.docking"][-1] == (
        "dock: no taskbar came back after the Explorer restart, the bar floats"
    )
    monkeypatch.setattr(dock, "find_taskbar", taskbar)
    o.docking.watch()
    assert not o.docking.docked


def test_restart_onto_side_taskbar_floats_r8(
    root: tk.Tk,
    by_hand: type[WatchedDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R8: the new taskbar is on the left side: the real Dock refuses (logged), a one-line
    floating bar, no longer marked docked."""
    caplog.set_level(logging.INFO, "perffloat.dock")
    o = lost_bar(root, monkeypatch)
    one = o.win.winfo_reqwidth()
    side = dock.Taskbar(0, (0, 0, 62, 1080), 0, (0, 60, 62, 1000), (0, 1000, 62, 1080), 0)
    monkeypatch.setattr(dock, "find_taskbar", lambda: side)
    monkeypatch.setattr(dock, "Dock", REAL_DOCK)
    o.docking.watch()
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.win.winfo_reqwidth() == one
    assert "dock: taskbar on the left or right side, the bar floats" in [
        r.getMessage() for r in caplog.records if r.name == "perffloat.dock"
    ]


def test_dock_button_while_waiting_stops_waiting(
    root: tk.Tk, by_hand: type[WatchedDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dock button pressed on the new bar before the watch docks it: docked once, and the
    watch then only checks it (no second dock)."""
    o = lost_bar(root, monkeypatch)
    monkeypatch.setattr(dock, "find_taskbar", taskbar)
    press(root, o, "dock")
    assert o.docking.docked
    docks = len(by_hand.widths)
    o.docking.watch()
    assert len(by_hand.widths) == docks
    assert o.docking.docked


def test_strip_lost_floats_r8(root: tk.Tk, by_hand: type[WatchedDock]) -> None:
    """R8: the check finds the strip gone and undocks: a floating bar, on top, no taskbar
    button, no longer marked docked, saved."""
    o = bar(root)
    press(root, o, "dock")
    saves = o.saves  # type: ignore[attr-defined]
    by_hand.strip_lost = True
    o.docking.watch()
    root.update()
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.saves == saves + 1  # type: ignore[attr-defined]
    assert winutil.is_topmost(frame(o))
    style = winutil.user32.GetWindowLongW(frame(o), winutil.GWL_EXSTYLE)
    assert style & winutil.WS_EX_TOOLWINDOW
    assert not o.fullscreen.paused
