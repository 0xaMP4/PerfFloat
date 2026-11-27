"""The overlay's dock state: its bar in the taskbar's free space, or floating.

Purpose: the dock button of any view puts the bar into the taskbar and takes it out again,
back in the view it was pressed in (R7, owner S14c2); a taskbar too narrow for the one-line bar
but high enough gets it on two lines (ISS-076); any refusal leaves that view floating where it
was, the reason logged (R8). Kept out of overlay.py, which only calls it.
"""

import logging
from typing import TYPE_CHECKING

from perffloat import dock, winutil

if TYPE_CHECKING:
    from perffloat.ui.overlay import Overlay

log = logging.getLogger(__name__)

CHECK_MS = 1000  # how often a docked bar checks that it still has its strip in the taskbar
REDOCK_TRIES = 60  # looks for a new taskbar after Explorer restarted (it took ~9 s, TRIALS.md)


class Docking:
    """Docks and undocks the overlay's window; `docked` says which it is now, `two_lines` whether
    the bar is on two lines (only while docked)."""

    def __init__(self, o: "Overlay") -> None:
        """Start floating, on one line; the watch runs on the root, so it outlives a window."""
        self.o = o
        self.dock: dock.Dock | None = None
        self.two_lines = False
        self.waiting = 0  # looks left for a new taskbar after Explorer restarted
        self.reopening = 0  # looks left to make a new window after Explorer restarted (ISS-080)
        o.root.after(CHECK_MS, self.watch)

    def watch(self) -> None:
        """Once a second, on its own timer and not in the tick, on the same Tk thread: its
        taskbar calls never wait for Explorer (ISS-079, TRIALS.md Dock). A docked bar keeps
        its strip, one destroyed with the taskbar gets a new window, docked again once a new
        taskbar is there. The next look is booked first.

        Raises what a check raises (Tk logs it); the next look still runs.
        """
        self.o.root.after(CHECK_MS, self.watch)
        d = self.dock
        if self.reopening:
            self._reopen()
        elif self.waiting:
            self._redock()
        elif d is not None and not d.check():
            self._lost()
        elif d is not None and not d.docked:  # check() undocked it: the strip is gone (R8)
            self._float()
            self.o.save()

    def _redock(self) -> None:
        """One look for the new taskbar: dock as at start once it is there and answers (docking
        into it before waits for Explorer, ISS-079); after REDOCK_TRIES looks, float for good
        (logged)."""
        self.waiting -= 1
        bar = dock.find_taskbar()
        found = bar is not None and not dock.busy(bar.hwnd)
        if bar is not None and not found:
            log.info("dock: the new taskbar does not answer yet, looked at again")
        if not found and self.waiting:
            return
        if not found:
            log.warning("dock: no taskbar came back after the Explorer restart, the bar floats")
        self.waiting = 0
        self.again()  # bar mode only; a refusal floats, no longer marked docked
        self.o.save()

    def _lost(self) -> None:
        """Explorer destroyed the docked window with the taskbar: a new floating one in its
        place, as made at start. The tick and fullscreen look booked on the old window would
        die with it: they are cancelled, the new window books its own."""
        self.dock, self.two_lines = None, False
        self._drop()
        log.warning("dock: window destroyed with the taskbar, a new floating bar")
        self.reopening = REDOCK_TRIES
        self._reopen()

    def _drop(self) -> None:
        """Cancel the tick and fullscreen look booked on the window, then destroy it."""
        o = self.o
        o.win.after_cancel(o._next)
        o.win.after_cancel(o.fullscreen.booked)
        o.win.destroy()

    def _reopen(self) -> None:
        """One try at the new floating window. When Tk cannot make it, the half-made one goes
        and the next look tries again; after REDOCK_TRIES tries the program closes, saved,
        rather than run on with no window (ISS-080). Any error counts, not only Tk's (ISS-095)."""
        self.reopening -= 1
        try:
            self.o._open()
        except Exception:  # a frame handle or a settings window failing too: never no window
            log.exception("dock: the new window could not be made, tried again at the next look")
            self._drop()
            if not self.reopening:
                log.error(
                    "dock: no window could be made after the Explorer restart, PerfFloat closes"
                )
                self.o.close()
            return
        self.reopening = 0
        self.waiting = REDOCK_TRIES  # settings.docked stays True meanwhile: a close keeps it

    @property
    def docked(self) -> bool:
        """True while the bar sits in the taskbar."""
        return self.dock is not None

    def toggle(self) -> None:
        """The dock button: dock as the bar (only the bar fits in the taskbar), `settings.view`
        set to the view it was pressed in, which a refusal brings back (R8); float a docked
        bar in `view`. The new state is saved. Pressed while the watch waits for a new
        taskbar, it ends the wait. Runs once idle: it may rebuild."""
        self.waiting = 0
        s = self.o.settings
        if self.docked:
            self.undock()
            s.docked = False
            s.mode = s.view
            self.o._rebuild()
        else:
            s.view = s.mode
            s.docked = True  # before the bar is placed: its place is not kept (ISS-109)
            if s.mode != "bar":
                s.mode = "bar"
                self.o._rebuild()
            s.docked = self.dock_bar()
            if not s.docked and s.view != "bar":
                s.mode = s.view
                self.o._rebuild()
        self.o.save()

    def _float(self) -> None:
        """Undock and stay floating, on one line, no longer marked docked."""
        two = self.two_lines
        self.undock()
        self.o.settings.docked = False
        if two:
            self.o._rebuild()  # one line again

    def again(self) -> None:
        """Dock again at start (closed docked, ISS-062: owner) and after a rebuild while docked;
        only the bar docks. A refusal or another mode floats, no longer marked docked."""
        s = self.o.settings
        s.docked = s.mode == "bar" and self.dock_bar()

    def dock_bar(self) -> bool:
        """Put the bar into the taskbar, on two lines when one is too wide for the free space
        (ISS-076); False (one-line floating bar, reason logged) when it cannot."""
        bar = dock.find_taskbar()  # logs why when it finds none
        if bar is None:
            return False
        if self._size()[0] > dock.room(bar.task_list, bar.tray):
            self.two_lines = True
            self.o._rebuild()
            high, taskbar = self._size()[1], bar.rect[3] - bar.rect[1]
            if high > taskbar:
                log.warning(
                    "dock: the bar needs %d px of height on two lines, the taskbar has %d px, "
                    "the bar floats",
                    high,
                    taskbar,
                )
                return self._one_line()
        d = dock.Dock(self.o.win, self._size()[0])
        if not d.dock():
            return self._one_line()
        self.dock = d
        self.o.fullscreen.paused = True  # the taskbar is behind a fullscreen app (ISS-075)
        self.o._paint("dock", hover=False)
        return True

    def undock(self) -> bool:
        """Float the bar where it was, see-through, on top (as set) and with no taskbar button
        again; True when it was docked. The next build is one line."""
        d, self.dock = self.dock, None
        if d is None:
            return False
        d.undock()
        self.two_lines = False
        o = self.o
        # undock() sized the frame behind Tk's back, which Tk keeps as user-set: drop it, or a
        # full view coming back stays bar-high, an empty window (owner check, F02).
        o.win.geometry("")
        o.fullscreen.paused = False
        o.win.attributes("-alpha", o.settings.opacity)
        winutil.set_tool_window(o.frame())  # -alpha clears the tool-window style (ISS-035)
        winutil.set_topmost(o.frame(), o.pinned)  # a child window cannot be topmost
        o._paint("dock", hover=False)
        return True

    def _size(self) -> tuple[int, int]:
        """The window's width and height as now laid out."""
        win = self.o.win
        win.update_idletasks()
        return win.winfo_reqwidth(), win.winfo_reqheight()

    def _one_line(self) -> bool:
        """Back to the one-line floating bar after a refusal; False."""
        if self.two_lines:
            self.two_lines = False
            self.o._rebuild()
        return False
