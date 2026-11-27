"""The floating overlay: window, modes, header with mode, pin, dock, settings, close, drag, ticks.

Purpose: a borderless always-on-top window with no taskbar button (R1, R9), a `tk.Toplevel` of a
hidden root so it can be rebuilt (TRIALS.md Dock), refreshed each update interval, showing the
full, compact or bar view (R4-R6); the bar has no header and shows its buttons (no gear) under
the mouse. The gear opens the settings window, whose changes apply at once (R10). Errors in any
Tk callback are logged once with their traceback; the tick loop always reschedules itself.
"""

import logging
import math
import time
import tkinter as tk
from collections.abc import Callable
from tkinter import font

from perffloat import winutil
from perffloat.history import History, Point
from perffloat.metrics import MetricInfo
from perffloat.settings import MODES, Settings, history_keep
from perffloat.texts import t
from perffloat.ui.callback_errors import OnceLog
from perffloat.ui.docking import Docking
from perffloat.ui.drag import Drag
from perffloat.ui.fullscreen import FullscreenWatch
from perffloat.ui.look import Box, Thinned, column_s, scaled, zoom
from perffloat.ui.screen import Screen
from perffloat.ui.settings_window import SettingsWindow
from perffloat.ui.views import (
    ACTIVE,
    BACKGROUND,
    BORDER,
    SECONDARY,
    TEXT,
    BarView,
    CompactView,
    FullView,
    TwoLineBar,
)

log = logging.getLogger(__name__)

# DESIGN.md colours and sizes (px at 100 %)
HOVER_BG = "#2D2D2D"
HEADER = BUTTON = 20
NAME_X = 8
# shortcut: Segoe MDL2 Assets is on Win10 and Win11; use Segoe Fluent Icons if Win11 drops it.
ICONS = ("Segoe MDL2 Assets", 8)
PIN, PINNED, CLOSE = "", "", ""
MODE = ""  # Segoe MDL2 "Switch": two arrows
GEAR = ""  # Segoe MDL2 "Setting"
DOCK = ""  # Segoe MDL2 "DockBottom"
HEADER_BUTTONS = ("mode", "pin", "dock", "settings", "close")
BAR_BUTTONS = ("mode", "pin", "dock", "close")  # no gear in the bar (owner, S10a)
MEANS_EVERY_S = 1.0  # means over a 1 h window are slow: work them out at most this often (ISS-024)

Sample = Callable[[], dict[str, float | None]]
View = FullView | CompactView | BarView


class Overlay:
    """The overlay window in the mode of `settings.mode`, refreshed every `settings.interval_ms`."""

    clock = staticmethod(time.time)  # wall clock: saved history survives a reboot (ISS-023)

    def __init__(
        self, root: tk.Tk, s: Settings, infos: list[MetricInfo], history: History, sample: Sample
    ) -> None:
        """Build and show the window over the hidden `root`; the first tick runs when Tk is idle.
        Raises tk.TclError when Tk cannot make the window."""
        self.root, self.settings, self.history, self.sample = root, s, history, sample
        self.save: Callable[[], None] = lambda: None  # after each settings change; app sets it
        self.save_history: Callable[[], None] = lambda: None  # on close; app sets it
        self._closing = False
        self.settings_window: SettingsWindow | None = None
        self._failing = False
        self._means: dict[str, float | None] = {}
        self._means_at = -math.inf
        self._thinned: dict[str, Thinned] = {}  # per metric, kept from tick to tick (ISS-043)
        self.drag = Drag(self)
        self.docking = Docking(self)
        self._screen = screen = Screen(self)
        self._place, self._rescale = screen.place, screen.rescale  # docking, drag, tests call these
        root.report_callback_exception = OnceLog()
        self.labels = {i.id: i.label for i in infos}
        self._last: dict[str, float | None] = {}  # the last sample, shown at once after a rebuild
        self._open()
        if s.docked:
            self.docking.again()

    def _open(self) -> None:
        """Make and show the window, at start and for one Explorer destroyed (TRIALS.md Dock)."""
        s = self.settings
        self.win = win = tk.Toplevel(self.root, background=BACKGROUND, highlightthickness=1)
        win.configure(highlightbackground=BORDER, highlightcolor=BORDER)
        win.withdraw()
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.title(t("title"))
        # Order matters: overrideredirect makes a new frame and -alpha clears its tool-window
        # style, so the frame is taken and styled after both (ISS-035).
        win.overrideredirect(True)
        win.attributes("-alpha", s.opacity)
        win.update_idletasks()
        winutil.set_tool_window(self.frame())
        self.scale = winutil.dpi_scale(self.frame())
        self.pinned = s.on_top  # the real state this run, as the pin shows it; asked below
        self._build()
        self._place()
        win.deiconify()
        win.update_idletasks()
        self._rescale()  # the kept place may be on a screen with another scale
        if not winutil.set_topmost(self.frame(), s.on_top) and s.on_top:
            log.warning("always-on-top refused when the window opened: the pin shows off")
            self.pinned = False  # the saved wish stays for the next start (ISS-114)
            self._show_pin()
        self._next = win.after_idle(self.tick)  # the booked tick, rebooked on a new interval
        self.fullscreen = FullscreenWatch(win, self.frame)  # hidden while one is in front (R13)

    def frame(self) -> int:
        """The window's current Win32 frame handle (it changes when Tk rebuilds the wrapper)."""
        return int(self.win.wm_frame(), 16)

    def _build(self) -> None:
        """Draw the current mode on a new canvas sized to it: header (not in bar mode), view,
        buttons. Everything tagged "drag" moves the window."""
        s, scale = self.settings, self.scale
        self.canvas = c = tk.Canvas(self.win, background=BACKGROUND, highlightthickness=0)
        self.buttons: dict[str, tuple[int, int]] = {}
        self.icons = ICONS  # the bar at the screen scale alone (R25)
        if s.mode == "bar":
            back = c.create_rectangle(0, 0, 0, 0, fill=BACKGROUND, width=0)  # empty spots drag
            kind = TwoLineBar if self.docking.two_lines else BarView
            self.view: View = kind(c, s, self.labels, scale, top=0)
            size, height = self.view.line, self.view.height  # buttons on the first line
            names: tuple[str, ...] = BAR_BUTTONS
            width = self.view.width + len(names) * size  # the buttons never cover an entry
            c.coords(back, 0, 0, width, height)
            c.addtag_all("drag")
        else:
            # Header and buttons at the view's size (R25): pixels x scale x size, points x size.
            size, header, name_x = (scaled(px, scale * zoom(s)) for px in (BUTTON, HEADER, NAME_X))
            name_font = font.Font(c, family="Segoe UI", size=scaled(9, zoom(s)))
            self.icons = (ICONS[0], scaled(ICONS[1], zoom(s)))
            names = HEADER_BUTTONS
            # The header: name, a gap as wide as its margin, the buttons.
            header_w = 2 * name_x + name_font.measure(t("title")) + len(names) * size
            if s.mode == "compact":
                self.view = CompactView(c, s, self.labels, scale, top=header)
                width = max(self.view.width, header_w)  # at least as wide as the header
            else:
                self.view = FullView(c, s, self.labels, scale, top=header)
                width = self.view.width
            height = header + self.view.height
            c.create_rectangle(0, 0, width, header, fill=BACKGROUND, width=0, tags="drag")
            c.create_text(
                name_x,
                header / 2,
                text=t("title"),
                anchor="w",
                fill=SECONDARY,
                font=name_font,
                tags="drag",
                # A narrow full view: hidden rather than half under the buttons (ISS-048).
                state="normal" if header_w <= width else "hidden",
            )
        self.drag.bind(c)
        actions = {
            "mode": self.next_mode,
            "pin": self.toggle_pin,
            "settings": self.open_settings,
            "dock": lambda: self.root.after_idle(self.docking.toggle),  # may rebuild: once idle
            "close": self.close,
        }
        for i, name in enumerate(names):
            self._button(name, width - (len(names) - i) * size, size, actions[name])
        self._paint("pin", hover=False)
        if s.mode == "bar":
            self._show_buttons(False)
            c.bind("<Enter>", lambda _e: self._show_buttons(True))
            c.bind("<Leave>", lambda _e: self._show_buttons(False))
        c.configure(width=width, height=height)
        c.pack(expand=True)  # centred in a docked window as high as the taskbar

    def _show_buttons(self, shown: bool) -> None:
        """Show or hide the buttons (the bar shows them only under the mouse, R6)."""
        for name in self.buttons:
            self.canvas.itemconfigure(name, state="normal" if shown else "hidden")

    def next_mode(self) -> None:
        """Switch full -> compact -> bar -> full; the window takes the new mode's size."""
        s = self.settings
        s.mode = MODES[(MODES.index(s.mode) + 1) % len(MODES)]
        # Destroying the canvas inside its own click binding makes Tcl panic: rebuild once idle.
        self.root.after_idle(self._rebuild)
        self.save()  # at once, not only with a later settings change (ISS-056)

    def _rebuild(self) -> None:
        """Replace the canvas with one drawn for the current mode, showing the last sample; a
        wider mode at a screen edge is pulled back onto the screen (R16). A docked bar is
        undocked first, so a taskbar place is never placed as a screen one (ISS-062)."""
        docked = self.docking.undock()
        self.canvas.destroy()
        self._build()
        self._place()
        self._show(self.clock(), self._last)
        if docked:
            self.docking.again()

    def open_settings(self) -> None:
        """Open the settings window, or bring it forward when it is already open (R10)."""
        w = self.settings_window
        if w is not None and w.win.winfo_exists():
            w.win.deiconify()  # it may be minimised
            w.win.lift()
            w.read_autostart()  # Task Manager may have changed it meanwhile (ISS-082)
            return
        self.settings_window = w = SettingsWindow(
            self.root, self.settings, self.labels, self.scale, self.apply
        )
        # Once idle: the window is not destroyed inside its own button's command.
        w.remake = lambda: self.root.after_idle(self._screen.remake_settings)

    def apply(self) -> None:
        """Show the settings as they are now, at once, and save them (R10)."""
        s = self.settings
        self.win.attributes("-alpha", s.opacity)
        winutil.set_tool_window(self.frame())  # -alpha clears the tool-window style (ISS-035)
        self.history.keep = history_keep(s)
        self._means_at = -math.inf  # the average window may have changed
        self.win.after_cancel(self._next)  # a tick booked at the old interval
        self._next = self.win.after(s.interval_ms, self.tick)
        self._rebuild()
        self.save()

    def close(self) -> None:
        """End the program (close button, Alt+F4), saving the settings and the history first
        (R14, R15): the hidden root goes too, or it keeps running. A second close before then
        does nothing (ISS-063).

        Raises what a save raises; the other save still runs and the window still closes.
        """
        if self._closing:
            return
        self._closing = True
        try:
            try:
                self.save()
            finally:
                self.save_history()  # even when the settings save raised (S11b audit #4)
        finally:
            # Destroying the canvas inside its own click binding makes Tcl panic: end once idle.
            self.root.after_idle(self._end)

    def _end(self) -> None:
        """Take a field typed in an open settings window (it rebuilds the canvas and saves,
        ISS-063), undock (the task buttons get their room back), even if that take fails, then
        destroy the root, even if the undock fails."""
        try:
            try:
                w = self.settings_window
                if w is not None and w.win.winfo_exists():
                    w.close()
            finally:
                self.docking.undock()  # after the take: its rebuild docks again
        finally:
            self.root.destroy()

    def _button(self, name: str, x: float, size: float, action: Callable[[], object]) -> None:
        """An icon button `size` px square at `x`, calling `action` when a click is released
        over it (ISS-049: sliding off before releasing cancels)."""
        c = self.canvas
        glyph = {"close": CLOSE, "mode": MODE, "settings": GEAR, "dock": DOCK}.get(
            name, PINNED if self.pinned else PIN
        )
        self.buttons[name] = (
            c.create_rectangle(x, 0, x + size, size, fill=BACKGROUND, width=0, tags=name),
            c.create_text(
                x + size / 2, size / 2, text=glyph, fill=SECONDARY, font=self.icons, tags=name
            ),
        )

        def release(event: "tk.Event[tk.Canvas]") -> None:
            """Act only when the mouse is still over the button."""
            if x <= event.x < x + size and 0 <= event.y < size:
                action()

        c.tag_bind(name, "<Enter>", lambda _e: self._paint(name, hover=True))
        c.tag_bind(name, "<Leave>", lambda _e: self._paint(name, hover=False))
        c.tag_bind(name, "<ButtonRelease-1>", release)

    def _paint(self, name: str, hover: bool) -> None:
        """Colour a button for the mouse over it or not; an active pin or dock is blue."""
        rect, glyph = self.buttons[name]
        on = {"pin": self.pinned, "dock": self.docking.docked}.get(name, False)
        rest = ACTIVE if on else SECONDARY
        self.canvas.itemconfigure(rect, fill=HOVER_BG if hover else BACKGROUND)
        self.canvas.itemconfigure(glyph, fill=TEXT if hover else rest)

    def toggle_pin(self) -> None:
        """Turn always-on-top off or on (R1); the pin shows the new state at once, and it is
        saved (R14, ISS-045).

        When Windows refuses, nothing changes.
        """
        wanted = not self.pinned
        if not winutil.set_topmost(self.frame(), wanted):
            if wanted:  # winutil logs a failing call only once a run
                log.warning("always-on-top refused on a pin click: the pin shows off")
            return
        self.pinned = self.settings.on_top = wanted
        self._show_pin()
        self.save()

    def _show_pin(self) -> None:
        """Draw the pin as `pinned` says."""
        glyph = self.buttons["pin"][1]
        self.canvas.itemconfigure(glyph, text=PINNED if self.pinned else PIN)
        self._paint("pin", hover=False)

    def tick(self) -> None:
        """Read a sample, store it, and show it; the next tick is booked first."""
        s = self.settings
        self._next = self.win.after(s.interval_ms, self.tick)  # first: errors below cannot stop it
        now = self.clock()
        self._last = self._read()
        self.history.add(now, self._last)
        self._show(now, self._last)

    def _show(self, now: float, sample: dict[str, float | None]) -> None:
        """Show `sample` with the means and, in full mode, the graphs at `now`."""
        s = self.settings
        ids = [row.metric.id for row in self.view.rows]
        if not self._means_at <= now < self._means_at + MEANS_EVERY_S:  # also a clock set back
            self._means = {i: self.history.mean(i, s.mean_window_s, now) for i in ids}
            self._means_at = now
        series: dict[str, list[Point]] = {}
        if isinstance(self.view, FullView) and self.view.rows:  # only full mode draws graphs
            box = self.view.rows[0].box
            series = {i: self._graph(i, now, box) for i in ids}
        self.view.update(now, sample, self._means, series)

    def _graph(self, metric_id: str, now: float, box: Box) -> list[Point]:
        """The thinned readings of `metric_id` in the graph range; a tick reads only the new
        ones from the history, so it costs per pixel, not per point (ISS-043)."""
        s = self.settings
        column = column_s(s, box)
        kept = self._thinned.get(metric_id)
        if kept is None or kept.column != column or (kept.points and kept.points[-1][0] > now):
            kept = self._thinned[metric_id] = Thinned(column)  # new range or width, clock set back
        start = now - s.x_range_s
        kept.add(self.history.series(metric_id, kept.points[-1][0] if kept.points else start))
        return kept.since(start)

    def _read(self) -> dict[str, float | None]:
        """The sample, or all n/a when it fails (logged once until it works again)."""
        try:
            sample = self.sample()
        except Exception:  # a bug too (ISS-044): frozen numbers must never look live
            if not self._failing:
                log.exception("sample failed, showing n/a until it works again")
            self._failing = True
            return dict.fromkeys((m.id for m in self.settings.metrics), None)
        if self._failing:
            log.info("sample works again")
            self._failing = False
        return sample
