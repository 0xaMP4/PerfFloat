"""Tests for dock.py: the bar in the taskbar's free strip, and out again.

Purpose: prove where the strip is (R7), that every refusal or failed step leaves the window
floating where it was with the reason logged (R8), and, live on this PC, that the window docks,
undocks and always gives the task buttons their room back (ISS-006, ISS-008).
"""

import ctypes
import logging
import threading
import time
import tkinter as tk
from collections.abc import Iterator
from ctypes import wintypes

import pytest

from perffloat import dock, winutil

# Rectangles as this PC reports them at 125 % (left, top, right, bottom).
TASK_LIST = (60, 1030, 1702, 1080)
TRAY = (1702, 1030, 1920, 1080)


@pytest.fixture(scope="module", autouse=True)
def dpi_aware() -> None:
    """Real pixels, as app.py sets before its first window (docking needs them, TRIALS.md Dock).

    It stays for the rest of the test run (ISS-008: winutil's own test runs in a child process).
    """
    winutil.enable_dpi_awareness()


@pytest.fixture(autouse=True)
def dock_log(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    """Catch everything dock.py logs."""
    caplog.set_level(logging.INFO, logger="perffloat.dock")
    return caplog


@pytest.fixture(scope="module")
def tk_root() -> Iterator[tk.Tk]:
    """One hidden Tk per file (conftest.py retries a Tk start that fails reading its own files)."""
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def window(tk_root: tk.Tk) -> Iterator[tk.Toplevel]:
    """A small borderless window like the bar, floating at (100, 100)."""
    top = tk.Toplevel(tk_root)
    top.title("PerfFloat dock test")
    top.overrideredirect(True)
    tk.Label(top, text="RAM 55%", background="#1E1E1E", foreground="#D4D4D4").pack(
        expand=True, fill="both"
    )
    top.geometry("120x40+100+100")
    top.update()
    yield top
    if top.winfo_exists():
        top.destroy()


def test_strip_ends_at_tray_on_bottom_taskbar_r7() -> None:
    """R7: the strip is just left of the tray and as high as the taskbar."""
    assert dock.strip(TASK_LIST, TRAY, dock.EDGE_BOTTOM, 120) == (1582, 1030, 1702, 1080)


def test_strip_on_top_taskbar_r7() -> None:
    """R7: a taskbar at the top of the screen gives the same kind of strip."""
    strip = dock.strip((60, 0, 1702, 50), (1702, 0, 1920, 50), dock.EDGE_TOP, 120)
    assert strip == (1582, 0, 1702, 50)


def test_strip_as_wide_as_the_free_space_fits() -> None:
    """The task buttons keep as much room as the strip takes: exactly half still fits."""
    assert dock.strip((1100, 1030, 1702, 1080), TRAY, dock.EDGE_BOTTOM, 301) == (
        1401,
        1030,
        1702,
        1080,
    )


def test_vertical_taskbar_floats_r8(dock_log: pytest.LogCaptureFixture) -> None:
    """R8: a taskbar on the left or right side is not docked into: the bar floats."""
    assert dock.strip((0, 60, 62, 1000), (0, 1000, 62, 1080), dock.EDGE_LEFT, 120) is None
    assert dock.strip((0, 60, 62, 1000), (0, 1000, 62, 1080), dock.EDGE_RIGHT, 120) is None
    assert dock_log.messages == ["dock: taskbar on the left or right side, the bar floats"] * 2


def test_bar_wider_than_free_space_floats_r8(dock_log: pytest.LogCaptureFixture) -> None:
    """R8, ISS-076: 6 metrics with means make a bar of about 643 px at 100 %; 602 px of task
    buttons leave it only 301 px, so it floats and says why."""
    assert dock.strip((1100, 1030, 1702, 1080), TRAY, dock.EDGE_BOTTOM, 643) is None
    assert dock_log.messages == [
        "dock: the bar needs 643 px, the taskbar has room for 301 px, the bar floats"
    ]


def test_windows_11_floats_r8(
    monkeypatch: pytest.MonkeyPatch, window: tk.Toplevel, dock_log: pytest.LogCaptureFixture
) -> None:
    """R8: Windows 11 is not docked into (its taskbar was never tried): the bar floats."""
    monkeypatch.setattr(dock, "windows_build", lambda: 22631)
    d = dock.Dock(window, 120)
    before = dock.window_rect(d.frame)
    assert d.dock() is False
    assert not d.docked
    assert dock.window_rect(d.frame) == before
    assert dock_log.messages == ["dock: Windows 11 (build 22631) is not tried yet, the bar floats"]


def test_no_taskbar_floats_r8(
    monkeypatch: pytest.MonkeyPatch, window: tk.Toplevel, dock_log: pytest.LogCaptureFixture
) -> None:
    """R8: when the taskbar cannot be found, dock() says no and the window floats."""
    monkeypatch.setattr(dock.user32, "FindWindowW", lambda *_: None)
    d = dock.Dock(window, 120)
    before = dock.window_rect(d.frame)
    assert d.dock() is False
    assert not d.docked
    assert dock.window_rect(d.frame) == before
    assert dock_log.messages == [
        "dock: taskbar parts not found ([None, None, None]), the bar floats"
    ]


def test_failed_fit_buttons_undoes_dock_r8(
    monkeypatch: pytest.MonkeyPatch, window: tk.Toplevel, dock_log: pytest.LogCaptureFixture
) -> None:
    """R8: when the task buttons cannot be shrunk, the step is logged, the dock is undone
    (window floating where it was, its styles back) and dock() says no."""
    fake = dock.Taskbar(0, (0, 1030, 1920, 1080), 0, TASK_LIST, TRAY, dock.EDGE_BOTTOM)
    monkeypatch.setattr(dock, "find_taskbar", lambda: fake)  # its buttons area has no parent
    d = dock.Dock(window, 120)
    before = dock.window_rect(d.frame)
    style = dock.user32.GetWindowLongW(d.frame, dock.GWL_STYLE)
    assert d.dock() is False
    assert not d.docked
    assert dock.window_rect(d.frame) == before
    assert dock.user32.GetWindowLongW(d.frame, dock.GWL_STYLE) == style
    assert dock_log.messages[0].startswith("dock: the task buttons' parent cannot be read")
    assert dock_log.messages[-1] == "dock: could not dock, the bar floats"


# Live tests: they move the real taskbar's buttons on this PC (Windows 10, taskbar at the bottom).


@pytest.fixture
def live(window: tk.Toplevel) -> Iterator[tuple[dock.Dock, dock.Taskbar]]:
    """A Dock on the real taskbar; afterwards the task buttons always get their room back,
    even when an assert failed (ISS-008)."""
    bar = dock.find_taskbar()
    assert bar is not None
    d = dock.Dock(window, 120)
    try:
        yield d, bar
    finally:
        d.undock()
        now = dock.find_taskbar()
        if now is not None:
            dock._fit_buttons(now, now.tray[0])


dock.user32.WindowFromPoint.argtypes = [wintypes.POINT]
dock.user32.WindowFromPoint.restype = wintypes.HWND


def shows_at(d: dock.Dock, rect: tuple[int, int, int, int]) -> bool:
    """True when the docked window is what the user sees (and clicks) in the middle of `rect`."""
    hit = dock.user32.WindowFromPoint(
        wintypes.POINT((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
    )
    return bool(hit == d.frame or dock.user32.IsChild(d.frame, hit))


def test_live_taskbar_found_and_strip_inside_it_r7() -> None:
    """R7: on this PC the taskbar is found and the strip lies inside it."""
    bar = dock.find_taskbar()
    assert bar is not None
    slot = dock.strip(bar.task_list, bar.tray, bar.edge, 120)
    assert slot is not None
    left, top, right, bottom = bar.rect
    assert left <= slot[0] < slot[2] <= right
    assert top <= slot[1] < slot[3] <= bottom


def test_live_dock_then_undock_r7(live: tuple[dock.Dock, dock.Taskbar]) -> None:
    """R7: the window goes into the strip, is what shows there, then comes back out."""
    d, bar = live
    slot = dock.strip(bar.task_list, bar.tray, bar.edge, 120)
    assert slot is not None
    before = dock.window_rect(d.frame)
    assert d.dock() is True
    d.win.update()
    assert d.docked
    assert dock.user32.IsChild(bar.hwnd, d.frame)
    assert dock.window_rect(d.frame) == slot
    assert dock.window_rect(bar.task_switch)[2] <= slot[0]
    assert shows_at(d, slot)
    d.undock()
    assert not d.docked
    assert not dock.user32.IsChild(bar.hwnd, d.frame)
    assert dock.window_rect(d.frame) == before
    assert dock.window_rect(bar.task_switch) == bar.task_list


def test_live_dock_twice_keeps_floating_position(live: tuple[dock.Dock, dock.Taskbar]) -> None:
    """ISS-006: a second dock() while docked changes nothing: undock() still goes back to
    (100, 100)."""
    d, _ = live
    before = dock.window_rect(d.frame)
    assert d.dock() is True
    assert d.dock() is True
    d.undock()
    assert dock.window_rect(d.frame) == before


def test_window_destroyed_is_reported_lost_r8(
    window: tk.Toplevel, dock_log: pytest.LogCaptureFixture
) -> None:
    """R8: when Explorer restarts it destroys the docked window; check() says so, no crash."""
    d = dock.Dock(window, 120)
    d.bar = dock.find_taskbar()  # as if docked
    window.destroy()
    assert d.check() is False
    assert not d.docked
    assert dock_log.messages == ["dock: window destroyed with the taskbar (Explorer restart?)"]


def test_live_check_follows_layout_r8(
    live: tuple[dock.Dock, dock.Taskbar], dock_log: pytest.LogCaptureFixture
) -> None:
    """R8: when Explorer re-lays out the buttons over the strip, check() takes the strip back."""
    d, bar = live
    assert d.dock() is True
    slot = dock.window_rect(d.frame)
    assert slot is not None
    assert dock._fit_buttons(bar, bar.tray[0])  # buttons over the strip again, as Explorer does
    assert d.check() is True
    assert d.docked
    assert dock.window_rect(bar.task_switch)[2] <= slot[0]
    assert dock.window_rect(d.frame) == slot
    assert dock_log.messages[-1] == f"dock: taskbar layout changed, strip now {slot}"


def test_live_failed_last_step_gives_room_back_r8(
    monkeypatch: pytest.MonkeyPatch,
    live: tuple[dock.Dock, dock.Taskbar],
    dock_log: pytest.LogCaptureFixture,
) -> None:
    """R8: a step failing after the buttons were shrunk undoes it all: buttons and window back."""
    d, bar = live
    monkeypatch.setattr(dock.user32, "SetLayeredWindowAttributes", lambda *_: 0)
    before = dock.window_rect(d.frame)
    assert d.dock() is False
    assert not d.docked
    assert not dock.user32.IsChild(bar.hwnd, d.frame)
    assert dock.window_rect(d.frame) == before
    assert dock.window_rect(bar.task_switch) == bar.task_list
    assert any(m.startswith("dock: Layered failed (error") for m in dock_log.messages)
    assert dock_log.messages[-1] == "dock: could not dock, the bar floats"


def test_live_strip_lost_while_docked_undocks_r8(
    live: tuple[dock.Dock, dock.Taskbar], dock_log: pytest.LogCaptureFixture
) -> None:
    """R8: when the strip no longer fits (bar grown, tray widened), check() floats the bar
    where it was and gives the buttons their room back."""
    d, bar = live
    before = dock.window_rect(d.frame)
    assert d.dock() is True
    d.width = 5000
    assert d.check() is True
    assert not d.docked
    assert dock.window_rect(d.frame) == before
    assert dock.window_rect(bar.task_switch) == bar.task_list
    assert any(m.startswith("dock: the bar needs 5000 px") for m in dock_log.messages)


def test_live_window_out_of_taskbar_undocks_r8(
    live: tuple[dock.Dock, dock.Taskbar], dock_log: pytest.LogCaptureFixture
) -> None:
    """R8: a window that is no longer the taskbar's child is undocked by check(), logged."""
    d, bar = live
    before = dock.window_rect(d.frame)
    assert d.dock() is True
    dock.user32.SetParent(d.frame, None)
    assert d.check() is True
    assert not d.docked
    assert dock.window_rect(d.frame) == before
    assert dock.window_rect(bar.task_switch) == bar.task_list
    assert "dock: window no longer in the taskbar, the bar floats" in dock_log.messages


@pytest.mark.parametrize(
    ("rect", "edge"),
    [
        ((0, 1030, 1920, 1080), dock.EDGE_BOTTOM),
        ((0, 0, 1920, 50), dock.EDGE_TOP),
        ((0, 0, 62, 1080), dock.EDGE_LEFT),
        ((1858, 0, 1920, 1080), dock.EDGE_RIGHT),
        ((0, 1078, 1920, 1128), dock.EDGE_BOTTOM),  # auto-hidden: 2 px left on the screen
        ((-60, 0, 2, 1080), dock.EDGE_LEFT),
    ],
)
def test_side_read_from_place_iss079(rect: winutil.Rect, edge: int) -> None:
    """ISS-079: the taskbar's side comes from its place on the 1920x1080 main screen, shown or
    auto-hidden, so nothing has to ask Explorer."""
    assert dock.side(rect, 1920, 1080) == edge


class Busy:
    """Stands in for shell32 while Explorer starts: any call would wait for the taskbar."""

    def __getattr__(self, name: str) -> object:
        """Fail: find_taskbar must not ask the taskbar anything."""
        raise AssertionError(f"asked the taskbar: {name}")


def test_busy_taskbar_never_asked_iss079(monkeypatch: pytest.MonkeyPatch) -> None:
    """ISS-079: asking the starting taskbar its side blocked the drawing 0.8-1.3 s (TRIALS.md
    Dock): find_taskbar asks shell32 nothing and still finds this PC's taskbar and its side,
    whichever side that is (ISS-098)."""
    monkeypatch.setattr(dock, "shell32", Busy(), raising=False)
    bar = dock.find_taskbar()
    assert bar is not None
    width, height = (dock.user32.GetSystemMetrics(i) for i in (dock.SM_CXSCREEN, dock.SM_CYSCREEN))
    assert bar.edge == dock.side(bar.rect, width, height)


def test_busy_only_when_window_does_not_answer_iss079() -> None:
    """ISS-079: a window whose thread pumps no messages (as Explorer starting) is busy after
    BUSY_MS; the real taskbar, answering, and a bad handle are not busy."""
    u = ctypes.WinDLL("user32")  # its own copy: argtypes here change nothing for the program
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.CreateWindowExW.argtypes += [wintypes.DWORD] + [ctypes.c_int] * 4
    u.CreateWindowExW.argtypes += [wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE]
    u.CreateWindowExW.argtypes += [wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.DestroyWindow.argtypes = [wintypes.HWND]
    made, hwnd = threading.Event(), []

    def sleeper() -> None:
        """Make a window, then answer nothing for 1 s."""
        hwnd.append(u.CreateWindowExW(0, "STATIC", "busy", 0, 0, 0, 10, 10, None, None, None, None))
        made.set()
        time.sleep(1.0)
        u.DestroyWindow(hwnd[0])

    thread = threading.Thread(target=sleeper)
    thread.start()
    try:
        assert made.wait(5)
        assert hwnd[0]
        start = time.monotonic()
        assert dock.busy(hwnd[0])
        assert time.monotonic() - start < 0.5
    finally:
        thread.join()
    bar = dock.find_taskbar()
    assert bar is not None
    assert not dock.busy(bar.hwnd)
    assert not dock.busy(0)
