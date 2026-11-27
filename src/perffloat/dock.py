"""Put the bar window into the free part of the Windows taskbar, and take it out again.

Purpose: dock the bar next to the tray (R7) and say "no", window left floating and the reason
logged, whenever that cannot be done (R8). Method proven by trial S03 (TRIALS.md Dock).
The process must already be per-monitor DPI aware (`winutil.enable_dpi_awareness`).
Imports only winutil from the project.
"""

import ctypes
import logging
import sys
import tkinter as tk
from ctypes import wintypes
from dataclasses import dataclass

from perffloat.winutil import GWL_EXSTYLE, Rect, user32

log = logging.getLogger(__name__)

EDGE_LEFT, EDGE_TOP, EDGE_RIGHT, EDGE_BOTTOM = 0, 1, 2, 3
GWL_STYLE = -16
SM_CXSCREEN, SM_CYSCREEN = 0, 1
WM_NULL, SMTO_ABORTIFHUNG, ERROR_TIMEOUT = 0, 0x0002, 1460
# A taskbar slower than this to answer is still starting (ISS-079). The look runs on the Tk
# thread: 30 ms keeps 100 ms updates under 2 intervals apart (ISS-099, TRIALS.md Dock).
BUSY_MS = 30
WS_CHILD, WS_POPUP, WS_EX_LAYERED = 0x40000000, 0x80000000, 0x00080000
LWA_ALPHA = 2
RDW_REPAINT = 0x0001 | 0x0004 | 0x0080 | 0x0100  # INVALIDATE | ERASE | ALLCHILDREN | UPDATENOW
WINDOWS_11 = 22000  # first Windows 11 build

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
user32.SetParent.restype = wintypes.HWND
user32.MoveWindow.argtypes = [wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.BOOL]
user32.MoveWindow.restype = wintypes.BOOL
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, ctypes.c_ubyte]
user32.SetLayeredWindowAttributes.argtypes += [wintypes.DWORD]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
user32.RedrawWindow.restype = wintypes.BOOL
user32.IsChild.argtypes = [wintypes.HWND, wintypes.HWND]
user32.IsChild.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM]
user32.SendMessageTimeoutW.argtypes += [wintypes.LPARAM, wintypes.UINT, wintypes.UINT]
user32.SendMessageTimeoutW.argtypes += [ctypes.POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = wintypes.LPARAM


@dataclass
class Taskbar:
    """The taskbar windows docking needs, with their screen rectangles."""

    hwnd: int
    rect: Rect
    task_switch: int  # MSTaskSwWClass: the task buttons area that is shrunk to make room
    task_list: Rect
    tray: Rect  # TrayNotifyWnd
    edge: int


def windows_build() -> int:
    """The Windows build number (19044 on Windows 10 21H2, 22000 and up on Windows 11)."""
    return int(sys.getwindowsversion().build)


def window_rect(hwnd: int) -> Rect | None:
    """A window's screen rectangle, or None when the window is gone."""
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return (r.left, r.top, r.right, r.bottom)


def room(task_list: Rect, tray: Rect) -> int:
    """The widest strip the taskbar gives: the task buttons keep at least as much room."""
    return (tray[0] - task_list[0]) // 2


def strip(task_list: Rect, tray: Rect, edge: int, width: int) -> Rect | None:
    """The strip of `width` pixels just left of the tray, full taskbar height, or None (logged).

    The task buttons keep at least as much room as the strip takes.
    shortcut: vertical taskbars are not docked into (the bar floats), add if asked.
    """
    if edge not in {EDGE_TOP, EDGE_BOTTOM}:
        log.warning("dock: taskbar on the left or right side, the bar floats")
        return None
    _, top, _, bottom = task_list
    free = room(task_list, tray)
    if width > free:
        log.warning(
            "dock: the bar needs %d px, the taskbar has room for %d px, the bar floats", width, free
        )
        return None
    return (tray[0] - width, top, tray[0], bottom)


def busy(hwnd: int) -> bool:
    """True when `hwnd`'s thread does not answer a no-op message within BUSY_MS, as Explorer
    while it starts (ISS-079). A bad handle is not busy: the dock steps refuse it themselves."""
    result = ctypes.c_size_t()
    if user32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, BUSY_MS, result):
        return False
    return ctypes.get_last_error() == ERROR_TIMEOUT


def side(rect: Rect, width: int, height: int) -> int:
    """The edge of the `width` x `height` main screen that a taskbar at `rect` sits on, shown or
    auto-hidden: a wide bar is at the top or bottom, a high one left or right, on the half
    holding its middle."""
    if rect[2] - rect[0] >= rect[3] - rect[1]:
        return EDGE_TOP if rect[1] + rect[3] < height else EDGE_BOTTOM
    return EDGE_LEFT if rect[0] + rect[2] < width else EDGE_RIGHT


def find_taskbar() -> Taskbar | None:
    """The main taskbar and its parts, or None (logged) when one is missing. Only reads
    window places: nothing waits for Explorer, which can take seconds to answer while it
    starts (ISS-079, TRIALS.md Dock)."""
    bar = user32.FindWindowW("Shell_TrayWnd", None)
    rebar = bar and user32.FindWindowExW(bar, None, "ReBarWindow32", None)
    switch = rebar and user32.FindWindowExW(rebar, None, "MSTaskSwWClass", None)
    tray = bar and user32.FindWindowExW(bar, None, "TrayNotifyWnd", None)
    rects = [window_rect(h) if h else None for h in (bar, switch, tray)]
    bar_rect, switch_rect, tray_rect = rects
    if bar_rect is None or switch_rect is None or tray_rect is None:
        log.warning("dock: taskbar parts not found (%s), the bar floats", rects)
        return None
    # The main taskbar is on the main screen, whose top-left corner is 0,0.
    edge = side(
        bar_rect, user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN)
    )
    return Taskbar(bar, bar_rect, switch, switch_rect, tray_rect, edge)


def _ok(result: object, what: str) -> bool:
    """Log a failed Win32 call with its error code; return whether it worked."""
    if not result:
        log.warning("dock: %s failed (error %d)", what, ctypes.get_last_error())
    return bool(result)


def _set_long(hwnd: int, index: int, value: int) -> bool:
    """Set a window style; False (logged) when Windows refuses."""
    ctypes.set_last_error(0)
    before = user32.SetWindowLongW(hwnd, index, ctypes.c_long(value & 0xFFFFFFFF).value)
    return _ok(before or not ctypes.get_last_error(), "SetWindowLongW")  # 0 is a valid old style


def _move(hwnd: int, rect: Rect, origin: Rect) -> bool:
    """Move a window to a screen rectangle, given its parent's screen rectangle."""
    left, top, right, bottom = rect
    x, y = left - origin[0], top - origin[1]
    return _ok(user32.MoveWindow(hwnd, x, y, right - left, bottom - top, True), "MoveWindow")


def _fit_buttons(bar: Taskbar, right: int) -> bool:
    """Make the task buttons area end at `right` (screen x); False (logged) when it cannot."""
    parent = user32.GetParent(bar.task_switch)
    rebar = window_rect(parent) if parent else None
    if rebar is None:
        log.warning(
            "dock: the task buttons' parent cannot be read (error %d)", ctypes.get_last_error()
        )
        return False
    left, top, _, bottom = bar.task_list
    return _move(bar.task_switch, (left, top, right, bottom), rebar)


class Dock:
    """Put one borderless Tk window into the taskbar strip, and take it out.

    After `undock()` the window is a plain top-level again: always-on-top is the caller's to
    set back (a child window cannot be topmost).
    """

    def __init__(self, win: tk.Tk | tk.Toplevel, width: int) -> None:
        """Remember the window; `width` is the strip width in screen pixels."""
        self.win = win
        self.width = width
        self.frame = int(win.wm_frame(), 16)  # the Windows top-level window Tk draws in
        self.bar: Taskbar | None = None
        self.floating: Rect | None = None
        self.style = self.ex_style = 0

    @property
    def docked(self) -> bool:
        """True while the window sits in the taskbar."""
        return self.bar is not None

    def dock(self) -> bool:
        """Move the window into the strip; False (window floating, reason logged) when it cannot.

        Already docked: changes nothing (ISS-006: a second dock would save the strip as the
        floating place).
        """
        if self.docked:
            return True
        build = windows_build()
        if build >= WINDOWS_11:
            log.warning("dock: Windows 11 (build %d) is not tried yet, the bar floats", build)
            return False
        bar = find_taskbar()
        slot = bar and strip(bar.task_list, bar.tray, bar.edge, self.width)
        if bar is None or not slot:
            return False
        self.floating = window_rect(self.frame)
        self.style = user32.GetWindowLongW(self.frame, GWL_STYLE)
        self.ex_style = user32.GetWindowLongW(self.frame, GWL_EXSTYLE)
        self.bar = bar
        # Order found by trial: parent, move, then layered; else it shows washed out or not at all.
        if not (
            _set_long(self.frame, GWL_STYLE, (self.style & ~WS_POPUP) | WS_CHILD)
            and _fit_buttons(bar, slot[0])
            and _ok(user32.SetParent(self.frame, bar.hwnd), "SetParent")
            and _move(self.frame, slot, bar.rect)
            and _set_long(self.frame, GWL_EXSTYLE, self.ex_style | WS_EX_LAYERED)
            and _ok(user32.SetLayeredWindowAttributes(self.frame, 0, 255, LWA_ALPHA), "Layered")
        ):
            self.undock()
            log.warning("dock: could not dock, the bar floats")
            return False
        user32.RedrawWindow(self.frame, None, None, RDW_REPAINT)
        log.info("dock: docked at %s", slot)
        return True

    def undock(self) -> None:
        """Give the task buttons their room back and float the window where it was.

        Not docked: does nothing.
        """
        bar, self.bar = self.bar, None
        if bar is None:
            return
        now = find_taskbar()
        if now is not None and now.hwnd == bar.hwnd:
            _fit_buttons(now, now.tray[0])  # the tray may have moved since docking
        _ok(user32.SetParent(self.frame, None), "SetParent")
        _set_long(self.frame, GWL_STYLE, self.style)
        _set_long(self.frame, GWL_EXSTYLE, self.ex_style)
        if self.floating:
            _move(self.frame, self.floating, (0, 0, 0, 0))
        log.info("dock: undocked")

    def check(self) -> bool:
        """Once a second while docked (ui.docking's own timer): keep the strip; False when the
        window was destroyed (Explorer restart). Undocks (logged) when the strip is lost. Not
        docked: does nothing."""
        if not user32.IsWindow(self.frame):
            self.bar = None
            log.warning("dock: window destroyed with the taskbar (Explorer restart?)")
            return False
        if self.bar is None:
            return True
        if not user32.IsChild(self.bar.hwnd, self.frame):
            log.warning("dock: window no longer in the taskbar, the bar floats")
            self.undock()
            return True
        bar = find_taskbar()
        slot = bar and strip(bar.task_list, bar.tray, bar.edge, self.width)
        if bar is None or not slot:
            self.undock()
        elif bar.task_list[2] > slot[0] or window_rect(self.frame) != slot:
            # Explorer re-lays out the buttons when the tray changes width: take the strip back.
            log.info("dock: taskbar layout changed, strip now %s", slot)
            _fit_buttons(bar, slot[0])
            _move(self.frame, slot, bar.rect)
        return True
