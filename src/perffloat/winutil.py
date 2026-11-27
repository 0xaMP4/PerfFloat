"""Win32 window helpers tkinter does not have.

Purpose: per-monitor DPI awareness and scale, no taskbar button (tool window), and the
always-on-top flag, dark title bar, the screens a window must stay on, and whether a
fullscreen app is in front on a window's screen; a lock so only one copy runs.
`hwnd` is a Tk window's frame: `int(root.wm_frame(), 16)`.
A failed call returns a safe default and is logged once per call name.
Imports nothing from the project.
"""

import ctypes
import logging
from ctypes import wintypes

log = logging.getLogger(__name__)

PER_MONITOR_AWARE = 2  # the only DPI setting that docks correctly (TRIALS.md Dock)
BASE_DPI = 96  # 100 % scaling
GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x8, 0x80, 0x40000
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x1, 0x2, 0x10
# DWMWA_USE_IMMERSIVE_DARK_MODE: 20 since Windows 10 20H1, 19 before (undocumented on Windows 10).
DARK_TITLE, DARK_TITLE_OLD = 20, 19
MB_ICONERROR, MB_TOPMOST = 0x10, 0x40000

ERROR_ALREADY_EXISTS = 183

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shcore = ctypes.WinDLL("shcore")
dwmapi = ctypes.WinDLL("dwmapi")

user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowLongW.restype = ctypes.c_long
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4
user32.SetWindowPos.argtypes += [wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetDpiForWindow.argtypes = [wintypes.HWND]
user32.GetDpiForWindow.restype = wintypes.UINT
user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
user32.MessageBoxW.restype = ctypes.c_int
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
shcore.SetProcessDpiAwareness.restype = ctypes.c_long  # HRESULT, 0 = done
for _call in (dwmapi.DwmSetWindowAttribute, dwmapi.DwmGetWindowAttribute):
    _call.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    _call.restype = ctypes.c_long  # HRESULT, 0 = done
_MONITOR_PROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
)
user32.EnumDisplayMonitors.argtypes = [
    wintypes.HDC,
    ctypes.c_void_p,
    _MONITOR_PROC,
    wintypes.LPARAM,
]
user32.EnumDisplayMonitors.restype = wintypes.BOOL
MONITOR_DEFAULTTONEAREST = 2
# The desktop and the taskbars fill or span a screen but are not fullscreen apps (R13).
SHELL_CLASSES = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"})


class _MonitorInfo(ctypes.Structure):
    """MONITORINFO: a screen's whole rectangle and its work area."""

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
user32.MonitorFromRect.restype = wintypes.HMONITOR

Rect = tuple[int, int, int, int]  # left, top, right, bottom, in physical pixels

_reported: set[str] = set()


def enable_dpi_awareness() -> bool:
    """Make the process per-monitor DPI aware, for sharp text; call before any window exists."""
    result = int(shcore.SetProcessDpiAwareness(PER_MONITOR_AWARE))
    if result != 0:  # E_ACCESSDENIED when already set for this process
        _failed("SetProcessDpiAwareness", f"0x{result & 0xFFFFFFFF:08X}")
    return result == 0


def dpi_scale(hwnd: int, fallback: float = 1.0) -> float:
    """The window's display scale (1.25 at 125 %), or `fallback` when it cannot be read."""
    dpi = user32.GetDpiForWindow(hwnd)
    if not dpi:
        _failed("GetDpiForWindow", ctypes.get_last_error())
        return fallback
    return float(dpi / BASE_DPI)


def set_tool_window(hwnd: int) -> bool:
    """Give the window no taskbar button (R9); call before it is first shown."""
    style = _ex_style(hwnd)
    if style is None:
        return False
    ctypes.set_last_error(0)
    before = user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)
    error = ctypes.get_last_error()
    if before == 0 and error:  # 0 is also a valid old style: only the error code tells
        _failed("SetWindowLongW", error)
        return False
    return True


def set_topmost(hwnd: int, on: bool) -> bool:
    """Keep the window above all others, or not (R1); False when Windows refuses."""
    flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
    if user32.SetWindowPos(hwnd, HWND_TOPMOST if on else HWND_NOTOPMOST, 0, 0, 0, 0, flags):
        return True
    _failed("SetWindowPos", ctypes.get_last_error())
    return False


def set_dark_title(hwnd: int) -> bool:
    """Ask for the dark title bar (DESIGN.md "same dark colours"); False, light, when refused."""
    on, size = wintypes.BOOL(1), ctypes.sizeof(wintypes.BOOL)
    result = int(dwmapi.DwmSetWindowAttribute(hwnd, DARK_TITLE, ctypes.byref(on), size))
    if result and dwmapi.DwmSetWindowAttribute(hwnd, DARK_TITLE_OLD, ctypes.byref(on), size):
        _failed("DwmSetWindowAttribute", f"0x{result & 0xFFFFFFFF:08X}")
        return False
    return True


def is_topmost(hwnd: int) -> bool:
    """True when the window is always on top; False when it cannot be read."""
    style = _ex_style(hwnd)
    return style is not None and bool(style & WS_EX_TOPMOST)


def message_box(title: str, text: str) -> None:
    """Windows' own error box, for when Tk cannot start; returns once it is closed."""
    if not user32.MessageBoxW(None, text, title, MB_ICONERROR | MB_TOPMOST):
        log.warning("MessageBoxW failed (error %d)", ctypes.get_last_error())


def screens() -> list[Rect]:
    """Every screen's whole rectangle, the main screen first; [] (logged once) when refused.

    Whole screens, not the work area: a window left over the taskbar stays where it is.
    """
    found: list[Rect] = []

    def add(_monitor: int, _dc: int, rect: "ctypes._Pointer[wintypes.RECT]", _data: int) -> bool:
        """Keep one screen's rectangle and go on to the next."""
        r = rect.contents
        found.append((r.left, r.top, r.right, r.bottom))
        return True

    ctypes.set_last_error(0)
    if not user32.EnumDisplayMonitors(None, None, _MONITOR_PROC(add), 0):
        _failed("EnumDisplayMonitors", ctypes.get_last_error())
        return []
    # Windows puts the main screen's top-left corner at (0, 0).
    found.sort(key=lambda r: not (r[0] <= 0 < r[2] and r[1] <= 0 < r[3]))
    return found


def work_area(screen: Rect) -> Rect:
    """The part of `screen` without its taskbar; the whole screen when Windows cannot say
    (logged once when refused)."""
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    monitor = user32.MonitorFromRect(ctypes.byref(wintypes.RECT(*screen)), MONITOR_DEFAULTTONEAREST)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        _failed("GetMonitorInfoW", ctypes.get_last_error())
        return screen
    m, a = info.rcMonitor, info.rcWork
    if (m.left, m.top, m.right, m.bottom) != screen:  # unplugged since it was listed
        return screen
    return a.left, a.top, a.right, a.bottom


def clamp_to_screens(x: int, y: int, width: int, height: int, rects: list[Rect]) -> tuple[int, int]:
    """Where a window at (x, y) must go to lie fully on the screen it overlaps most, or on the
    first (main) screen when it overlaps none (R16). Unchanged when `rects` is empty."""
    if not rects:
        return x, y

    def overlap(r: Rect) -> int:
        """The area the window shares with screen `r`."""
        w = min(x + width, r[2]) - max(x, r[0])
        h = min(y + height, r[3]) - max(y, r[1])
        return max(w, 0) * max(h, 0)

    best = max(rects, key=overlap)  # max keeps the first of equals: the main screen
    left, top, right, bottom = best if overlap(best) else rects[0]
    # Too wide or too tall for the screen: its top-left corner stays on it.
    return max(left, min(x, right - width)), max(top, min(y, bottom - height))


def fills_screen(window_class: str, window: Rect, screen: Rect) -> bool:
    """True when the window is exactly its screen, as a fullscreen video or game is, and is not
    the desktop or a taskbar (R13). A maximised window is not: its invisible frame makes it
    bigger than the screen, or the taskbar keeps it smaller."""
    return window == screen and window_class not in SHELL_CLASSES


def fullscreen_app_on_screen(hwnd: int) -> bool:
    """True when the window in front is a fullscreen app on the screen holding `hwnd` (R13);
    False when there is none or it cannot be read (logged once)."""
    front = user32.GetForegroundWindow()
    if not front:
        return False
    r = wintypes.RECT()
    if not user32.GetWindowRect(front, ctypes.byref(r)):
        _failed("GetWindowRect", ctypes.get_last_error())
        return False
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        _failed("GetMonitorInfoW", ctypes.get_last_error())
        return False
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(front, name, len(name))  # "" when refused: the rectangle still decides
    m = info.rcMonitor
    screen = (m.left, m.top, m.right, m.bottom)
    return fills_screen(name.value, (r.left, r.top, r.right, r.bottom), screen)


def first_copy(name: str) -> int | None:
    """Take the Windows lock `name`, held until `release` or the end of the process (ISS-069).

    Its handle; 0 when Windows refused it (logged: the program runs anyway); None when another
    process holds it.
    """
    handle = kernel32.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        log.warning("winutil: one-copy lock refused (error %s), running anyway", error)
        return 0
    if error == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def release(handle: int) -> None:
    """Give back a lock taken by `first_copy` (0: nothing was taken)."""
    if handle:
        kernel32.CloseHandle(handle)


def _ex_style(hwnd: int) -> int | None:
    """The window's extended style, or None (logged once) when it cannot be read."""
    ctypes.set_last_error(0)
    style = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
    error = ctypes.get_last_error()
    if style == 0 and error:
        _failed("GetWindowLongW", error)
        return None
    return style


def _failed(what: str, error: object) -> None:
    """Log a failed Win32 call, once per call name."""
    if what not in _reported:
        _reported.add(what)
        log.warning("winutil: %s failed (error %s), using the safe default", what, error)
