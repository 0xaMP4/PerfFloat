"""Moving the overlay with the mouse.

Purpose: a press on anything tagged "drag" grabs the window, the motion moves it, the release
keeps and saves the place once (R14). Kept out of overlay.py (ISS-081), which only binds it.
"""

import tkinter as tk
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from perffloat.ui.overlay import Overlay


class Drag:
    """Drags the overlay's window by its canvas items tagged "drag"."""

    def __init__(self, o: "Overlay") -> None:
        """Nothing grabbed yet."""
        self.o = o
        self._grab = (0, 0)
        self._to: tuple[int, int] | None = None  # where the current drag sent the window

    def bind(self, c: tk.Canvas) -> None:
        """Make the items tagged "drag" on `c` move the window."""
        c.tag_bind("drag", "<ButtonPress-1>", self._press)
        c.tag_bind("drag", "<B1-Motion>", self._drag)
        c.tag_bind("drag", "<ButtonRelease-1>", self._dropped)

    def _press(self, event: "tk.Event[tk.Canvas]") -> None:
        """Remember where in the window the header was grabbed."""
        win = self.o.win
        self._grab = (event.x_root - win.winfo_x(), event.y_root - win.winfo_y())
        self._to = None

    def _drag(self, event: "tk.Event[tk.Canvas]") -> None:
        """Move the window with the mouse; not while docked (its x/y are the taskbar's, ISS-062)."""
        if self.o.docking.docked:
            return
        dx, dy = self._grab
        self._to = (event.x_root - dx, event.y_root - dy)
        self.o.win.geometry(f"+{self._to[0]}+{self._to[1]}")

    def _dropped(self, _event: "tk.Event[tk.Canvas]") -> None:
        """Keep and save the window's place once a drag ends (R14), not at every pixel.

        The place is the one the last move asked for: Tk moves the window only once idle, so
        a release that comes with that move would still read the old place (S11a audit #1).
        """
        o, place = self.o, self._to
        s = o.settings
        if place is not None and place != (s.x, s.y):
            s.x, s.y = place
            o.save()
            # Destroying the canvas inside its own click binding makes Tcl panic: once idle.
            o.root.after_idle(o._rescale)
