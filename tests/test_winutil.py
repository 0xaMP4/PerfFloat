"""Tests for winutil on a real hidden Tk window, and DPI awareness in a child process.

Purpose: prove topmost on/off, the tool-window style (no taskbar button), the DPI
scale and per-monitor awareness, and the safe default + single log line when a call fails.
"""

import ctypes
import os
import subprocess
import sys
import tkinter as tk
from collections.abc import Callable, Iterator
from ctypes import wintypes
from pathlib import Path

import pytest

from perffloat import winutil

SRC = Path(__file__).resolve().parents[1] / "src"

# A fresh process: test_dock_trial has already made this one DPI aware (ISS-008).
DPI_CHILD = """
import ctypes, logging, sys
logging.basicConfig(stream=sys.stdout, level=logging.WARNING, format="%(message)s")
from perffloat import winutil
first = winutil.enable_dpi_awareness()
aware = ctypes.c_int(-1)
ctypes.windll.shcore.GetProcessDpiAwareness(None, ctypes.byref(aware))
second = winutil.enable_dpi_awareness()
print(first, aware.value, second)
"""


@pytest.fixture(autouse=True)
def fresh_reports() -> Iterator[None]:
    """Each test starts with no failure reported yet."""
    winutil._reported.clear()
    yield
    winutil._reported.clear()


@pytest.fixture
def frame() -> Iterator[int]:
    """The Windows frame of a real, hidden Tk window."""
    root = tk.Tk()
    root.withdraw()
    root.update_idletasks()
    try:
        yield int(root.wm_frame(), 16)
    finally:
        root.destroy()


def ex_style(hwnd: int) -> int:
    """The window's extended style bits."""
    return int(winutil.user32.GetWindowLongW(hwnd, winutil.GWL_EXSTYLE))


def test_topmost_on_then_off_r1(frame: int) -> None:
    """R1: the always-on-top flag is set, then cleared."""
    assert winutil.set_topmost(frame, True)
    assert winutil.is_topmost(frame)
    assert winutil.set_topmost(frame, False)
    assert not winutil.is_topmost(frame)


def test_tool_window_style_r9(frame: int) -> None:
    """R9: the tool-window style is set and the app-window style cleared (no taskbar button)."""
    winutil.user32.SetWindowLongW(
        frame, winutil.GWL_EXSTYLE, ex_style(frame) | winutil.WS_EX_APPWINDOW
    )
    assert winutil.set_tool_window(frame)
    assert ex_style(frame) & winutil.WS_EX_TOOLWINDOW
    assert not ex_style(frame) & winutil.WS_EX_APPWINDOW


def test_dpi_scale_of_window_r22(frame: int) -> None:
    """R22: a real window has a scale of at least 100 %."""
    assert winutil.dpi_scale(frame) >= 1.0


def test_dpi_scale_is_window_dpi_over_96_r22_iss037(
    frame: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R22, ISS-037: the scale is GetDpiForWindow / 96; a window at 120 dpi (125 %) gives 1.25."""
    assert winutil.dpi_scale(frame) == winutil.user32.GetDpiForWindow(frame) / 96
    monkeypatch.setattr(winutil.user32, "GetDpiForWindow", lambda _hwnd: 120)
    assert winutil.dpi_scale(frame) == 1.25


def test_dpi_scale_failed_returns_fallback(caplog: pytest.LogCaptureFixture) -> None:
    """ISS-046: when the scale cannot be read after a move, the caller's current scale comes
    back (not 100 %), logged once."""
    assert winutil.dpi_scale(0, fallback=1.25) == 1.25
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.winutil"]
    assert lines == ["winutil: GetDpiForWindow failed (error 87), using the safe default"]


def test_enable_dpi_awareness_per_monitor_r22() -> None:
    """R22: the process becomes per-monitor aware (2); a second call fails, safe and logged."""
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    command = [sys.executable, "-c", DPI_CHILD]
    out = subprocess.run(command, check=False, capture_output=True, text=True, env=env, timeout=30)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.splitlines()
    assert lines[-1] == "True 2 False"
    assert lines[0].startswith("winutil: SetProcessDpiAwareness failed (error 0x80070005)")


def test_dark_title_bar_set_and_read_back_iss054(frame: int) -> None:
    """ISS-054: the window asks for the dark title bar; Windows reads it back as on."""
    assert winutil.set_dark_title(frame)
    value = ctypes.c_int(0)
    result = winutil.dwmapi.DwmGetWindowAttribute(
        frame, winutil.DARK_TITLE, ctypes.byref(value), ctypes.sizeof(value)
    )
    assert (result, value.value) == (0, 1)


def test_dark_title_bar_refused_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    """ISS-054: no window: False (the bar stays light), logged once with the first error."""
    assert not winutil.set_dark_title(0)
    assert not winutil.set_dark_title(0)
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.winutil"]
    assert lines == [
        "winutil: DwmSetWindowAttribute failed (error 0x80070006), using the safe default"
    ]


@pytest.mark.parametrize(
    ("call", "result", "what"),
    [
        (lambda: winutil.set_topmost(0, True), False, "SetWindowPos (error 1400)"),
        (lambda: winutil.is_topmost(0), False, "GetWindowLongW (error 1400)"),
        (lambda: winutil.set_tool_window(0), False, "GetWindowLongW (error 1400)"),
        (lambda: winutil.dpi_scale(0), 1.0, "GetDpiForWindow (error 87)"),
    ],
)
def test_failed_call_safe_default_logged_once(
    caplog: pytest.LogCaptureFixture, call: object, result: object, what: str
) -> None:
    """A call on a window that does not exist gives the safe default, logged once."""
    assert callable(call)
    assert call() == result
    assert call() == result
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.winutil"]
    name, code = what.split(" ", 1)
    assert lines == [f"winutil: {name} failed {code}, using the safe default"]


LAPTOP = (0, 0, 1536, 864)  # the owner's laptop screen at 125 %
RIGHT = (1536, 0, 3456, 1080)  # a second screen to its right


@pytest.mark.parametrize(
    ("x", "y", "screens", "expected"),
    [
        (100, 100, [LAPTOP], (100, 100)),  # inside: unchanged
        (1400, 800, [LAPTOP], (1276, 564)),  # half off the bottom-right corner: pulled in
        (2000, 300, [LAPTOP, RIGHT], (2000, 300)),  # on the second screen: stays there
        (1500, 300, [LAPTOP, RIGHT], (1536, 300)),  # mostly on the second screen: onto it
        (5000, 100, [LAPTOP], (1276, 100)),  # off every screen: onto the main screen (R16)
        (-4000, -4000, [LAPTOP, RIGHT], (0, 0)),  # a screen unplugged on the left (R16)
        (100, 100, [], (100, 100)),  # no screen known: unchanged
    ],
)
def test_clamp_to_screens_r16(
    x: int, y: int, screens: list[winutil.Rect], expected: tuple[int, int]
) -> None:
    """R16: a 260 x 300 window ends fully on the screen it overlaps most, or on the main one."""
    assert winutil.clamp_to_screens(x, y, 260, 300, screens) == expected


ABOVE_TASKBAR = (0, 0, 1536, 824)  # LAPTOP's work area


def test_work_area_of_main_screen_lies_inside_it() -> None:
    """The real main screen's work area is not empty and lies inside the screen."""
    main = winutil.screens()[0]
    left, top, right, bottom = winutil.work_area(main)
    assert main[0] <= left < right <= main[2] and main[1] <= top < bottom <= main[3]


def test_work_area_refused_uses_whole_screen_r16(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R16: when Windows refuses the work area, the whole screen is used, logged once."""
    main = winutil.screens()[0]
    monkeypatch.setattr(winutil.user32, "GetMonitorInfoW", lambda *_a: 0)
    monkeypatch.setattr(winutil.ctypes, "get_last_error", lambda: 0)
    assert winutil.work_area(main) == main
    assert winutil.work_area(main) == main
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.winutil"]
    assert lines == ["winutil: GetMonitorInfoW failed (error 0), using the safe default"]


def test_clamp_window_wider_than_screen_keeps_left_edge() -> None:
    """A window wider or taller than its screen starts at the screen's top-left corner."""
    assert winutil.clamp_to_screens(500, 500, 2000, 1000, [LAPTOP]) == (0, 0)


def test_screens_of_this_pc_main_first() -> None:
    """This PC has at least one screen; the first one is the main screen, holding (0, 0)."""
    found = winutil.screens()
    assert found
    left, top, right, bottom = found[0]
    assert left <= 0 < right and top <= 0 < bottom


def test_screens_main_first_when_listed_second_r16(monkeypatch: pytest.MonkeyPatch) -> None:
    """R16 (S11a audit #2): Windows listing a second screen before the main one, the main
    screen (holding (0, 0)) still comes first."""

    def listed(_dc: object, _clip: object, proc: Callable[..., int], _data: int) -> int:
        """Call back with the right-hand screen, then the main one."""
        for r in (RIGHT, LAPTOP):
            proc(0, 0, ctypes.pointer(wintypes.RECT(*r)), 0)
        return 1

    monkeypatch.setattr(winutil.user32, "EnumDisplayMonitors", listed)
    assert winutil.screens() == [LAPTOP, RIGHT]


def test_screens_refused_empty_logged_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """When Windows refuses to list the screens: an empty list, logged once."""
    monkeypatch.setattr(winutil.user32, "EnumDisplayMonitors", lambda *_a: 0)
    assert winutil.screens() == []
    assert winutil.screens() == []
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.winutil"]
    assert lines == ["winutil: EnumDisplayMonitors failed (error 0), using the safe default"]


SCREEN = (0, 0, 1920, 1080)


@pytest.mark.parametrize(
    ("window_class", "window", "screen", "expected"),
    [
        ("Chrome_WidgetWin_1", SCREEN, SCREEN, True),  # a fullscreen browser video
        ("Chrome_WidgetWin_1", (0, 0, 1920, 1040), SCREEN, False),  # maximised: taskbar stays
        ("Chrome_WidgetWin_1", (-8, -8, 1928, 1088), SCREEN, False),  # maximised, hidden taskbar
        ("Progman", SCREEN, SCREEN, False),  # the desktop
        ("WorkerW", SCREEN, SCREEN, False),  # the desktop behind its wallpaper
        ("Shell_TrayWnd", SCREEN, SCREEN, False),  # the taskbar
        ("Shell_SecondaryTrayWnd", RIGHT, RIGHT, False),  # the taskbar of a second screen
        ("Chrome_WidgetWin_1", RIGHT, LAPTOP, False),  # fullscreen on the other screen
    ],
)
def test_fills_screen_r13(
    window_class: str, window: winutil.Rect, screen: winutil.Rect, expected: bool
) -> None:
    """R13: only an app window exactly the size of its screen is fullscreen; the desktop, the
    taskbar and a maximised window are not (card S12 "must handle")."""
    assert winutil.fills_screen(window_class, window, screen) is expected


def place(hwnd: int, rect: winutil.Rect) -> None:
    """Move and size a window to `rect`, in physical pixels."""
    left, top, right, bottom = rect
    flags = winutil.SWP_NOACTIVATE
    assert winutil.user32.SetWindowPos(hwnd, None, left, top, right - left, bottom - top, flags)


def test_fullscreen_window_on_this_screen_r13(frame: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """R13: a real window the size of the main screen, in front, is a fullscreen app on the
    screen of a small window there; the small window in front is not."""
    main = winutil.screens()[0]
    place(frame, (main[0] + 100, main[1] + 100, main[0] + 360, main[1] + 400))
    big = tk.Tk()
    try:
        big.overrideredirect(True)
        big.withdraw()
        big.update_idletasks()
        big_frame = int(big.wm_frame(), 16)
        place(big_frame, main)
        monkeypatch.setattr(winutil.user32, "GetForegroundWindow", lambda: big_frame)
        assert winutil.fullscreen_app_on_screen(frame)
        monkeypatch.setattr(winutil.user32, "GetForegroundWindow", lambda: frame)
        assert not winutil.fullscreen_app_on_screen(frame)
    finally:
        big.destroy()


def test_no_foreground_not_fullscreen_r13(
    frame: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R13: with no window in front (locked screen, a switch going on): not fullscreen, quietly."""
    monkeypatch.setattr(winutil.user32, "GetForegroundWindow", lambda: 0)
    assert not winutil.fullscreen_app_on_screen(frame)
    assert not [r for r in caplog.records if r.name == "perffloat.winutil"]


def test_window_rect_refused_logged_once(
    frame: int, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The front window's rectangle cannot be read (it just closed): not fullscreen, logged
    once."""
    monkeypatch.setattr(winutil.user32, "GetForegroundWindow", lambda: 0x7FFFFFF0)
    assert not winutil.fullscreen_app_on_screen(frame)
    assert not winutil.fullscreen_app_on_screen(frame)
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.winutil"]
    assert lines == ["winutil: GetWindowRect failed (error 1400), using the safe default"]
