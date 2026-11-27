"""Hide a window while a fullscreen app is in front on its screen (R13).

Purpose: look once a second whether the window in front fills the window's screen (a video,
a game); withdraw the window while it does and show it again after. Each change is logged.
The next look is booked before this one runs, so an error in a look cannot stop the watch.
"""

import logging
import tkinter as tk
from collections.abc import Callable

from perffloat import winutil

log = logging.getLogger(__name__)

WATCH_MS = 1000  # how often to look for a fullscreen app in front (R13)


class FullscreenWatch:
    """Withdraws `win` while a fullscreen app is in front on its screen, shows it after."""

    def __init__(self, win: tk.Toplevel, frame: Callable[[], int]) -> None:
        """Start looking in WATCH_MS; `frame` gives the window's current Win32 frame."""
        self.win, self.frame = win, frame
        self.hidden = False
        self.paused = False  # set while the window is docked in the taskbar (ISS-075)
        self.booked = win.after(WATCH_MS, self.look)

    def look(self) -> None:
        """Hide or show the window for what is in front now, unless paused; the next look is
        booked first.

        Raises what the check raises (Tk logs it); the next look still runs.
        """
        self.booked = self.win.after(WATCH_MS, self.look)
        if self.paused:
            return
        full = winutil.fullscreen_app_on_screen(self.frame())
        if full == self.hidden:
            return
        self.hidden = full
        if full:
            log.info("fullscreen app on this screen, hidden")
            self.win.withdraw()
        else:
            log.info("fullscreen app gone, shown again")
            self.win.deiconify()
