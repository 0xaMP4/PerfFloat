"""Where the overlay sits on the screens, and at which display scale.

Purpose: keep the overlay fully on a screen (R16) and lay it out again, text included, when it
lies on a screen with another display scale (R22). Kept out of overlay.py (ISS-081), which
calls `place` at start and after each rebuild, `rescale` once placed.
"""

import logging
from typing import TYPE_CHECKING

from perffloat import winutil

if TYPE_CHECKING:
    from perffloat.ui.overlay import Overlay

log = logging.getLogger(__name__)


class Screen:
    """Places the overlay's window and follows the display scale of the screen it is on."""

    def __init__(self, o: "Overlay") -> None:
        """Nothing to do until the window exists."""
        self.o = o

    def place(self) -> None:
        """Put the window at its kept place, brought fully onto a screen: one unplugged since
        the last run sends it to the main screen (R16). The new place is kept, except for a bar
        about to dock. Runs at start and after each rebuild."""
        s, win = self.o.settings, self.o.win
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        rects = winutil.screens() or [(0, 0, win.winfo_screenwidth(), win.winfo_screenheight())]
        x, y = winutil.clamp_to_screens(s.x, s.y, w, h, rects)
        if (x, y) != (s.x, s.y):
            # Moved by us, so clear of the taskbar too; a place the user chose over it stays.
            areas = [winutil.work_area(r) for r in rects]
            x, y = winutil.clamp_to_screens(x, y, w, h, areas)
            # A bar on its way to the taskbar only borrows a place: the floating one stays
            # as it is, so undocking reopens the view where it was (ISS-109).
            if not (s.docked and s.mode == "bar"):
                log.info("place %s,%s is not fully on a screen, moved to %s,%s", s.x, s.y, x, y)
                s.x, s.y = x, y
        win.geometry(f"+{x}+{y}")

    def rescale(self) -> None:
        """Lay the window out again, text included, when it now lies on a screen with another
        display scale (R22, ISS-046), and read the scale once more: the place of the new size
        may have moved it onto another screen (ISS-074). An open settings window is made again
        at the new scale (ISS-071). Unreadable scale: the current one is kept."""
        if not self._new_scale():
            return
        self._new_scale()
        self.remake_settings()

    def remake_settings(self) -> None:
        """Make an open settings window again at its place: its sizes (ISS-071) and texts
        (ADR 0005) are read when it is built."""
        w = self.o.settings_window
        if w is None or not w.win.winfo_exists():
            return
        place = w.win.geometry().partition("+")[2]
        w.close()  # takes a field typed but not confirmed first
        self.o.open_settings()
        new = self.o.settings_window
        if new is not None:
            new.win.geometry(f"+{place}")

    def _new_scale(self) -> bool:
        """Lay the window out at the scale of the screen it lies on; False when that is the
        current one."""
        o = self.o
        scale = winutil.dpi_scale(o.frame(), fallback=o.scale)
        if scale == o.scale:
            return False
        log.info("display scale %s -> %s, laid out again", o.scale, scale)
        o.scale = scale
        # Tk sizes text in points from its own pixels per point, read once from the main screen.
        o.root.tk.call("tk", "scaling", scale * winutil.BASE_DPI / 72)
        o._rebuild()
        return True
