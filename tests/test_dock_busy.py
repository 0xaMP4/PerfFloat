"""Tests of how long the look for a new taskbar holds the Tk thread.

Purpose: prove the busy look keeps 100 ms updates on pace (ISS-099, TRIALS.md Dock).
"""

import ctypes
import threading
import time
from ctypes import wintypes

from perffloat import dock, settings


def test_busy_look_under_half_the_fastest_update_iss099() -> None:
    """ISS-099: the look at a taskbar that does not answer (Explorer starting) runs on the Tk
    thread, so it gives up before half the fastest update; the tick keeps its pace. The
    quickest of 3 looks is timed, so a busy PC does not fail it."""
    u = ctypes.WinDLL("user32")  # its own copy: argtypes here change nothing for the program
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.CreateWindowExW.argtypes += [wintypes.DWORD] + [ctypes.c_int] * 4
    u.CreateWindowExW.argtypes += [wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE]
    u.CreateWindowExW.argtypes += [wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.DestroyWindow.argtypes = [wintypes.HWND]
    made, hwnd = threading.Event(), []

    def sleeper() -> None:
        """Make a window, then answer nothing for 2 s."""
        hwnd.append(u.CreateWindowExW(0, "STATIC", "busy", 0, 0, 0, 10, 10, None, None, None, None))
        made.set()
        time.sleep(2.0)
        u.DestroyWindow(hwnd[0])

    thread = threading.Thread(target=sleeper)
    thread.start()
    try:
        assert made.wait(5)
        assert hwnd[0]
        took = []
        for _ in range(3):
            start = time.perf_counter()
            assert dock.busy(hwnd[0])
            took.append((time.perf_counter() - start) * 1000)
    finally:
        thread.join()
    fastest_update_ms = settings._RANGES["interval_ms"][0]
    assert min(took) < fastest_update_ms / 2, took
