"""The settings window: graph, metrics and window settings, applied at once (R3, R10, R11, R24).

Purpose: a normal small dark window (DESIGN.md) with one field per number setting and one row
per metric (show, name and its default, colour, up/down, warning and critical levels). A typed
value is taken on Enter or when its field loses focus, checked by `settings` and reported
through `changed()`; typed nonsense or a refused value puts the field back as it was.
"""

import functools
import logging
import tkinter as tk
from collections.abc import Callable
from tkinter import colorchooser, font
from typing import NamedTuple

from perffloat import autostart, settings, texts, winutil
from perffloat.settings import MetricSetting, Settings
from perffloat.texts import t
from perffloat.ui import widgets
from perffloat.ui.look import CRITICAL, WARNING, scaled
from perffloat.ui.views import BACKGROUND, GRAPH_BG, SECONDARY, TEXT, name_of

log = logging.getLogger(__name__)

PAD, GAP = 8, 6  # px at 100 %: window padding and space between rows, as the overlay's
FIELD_CHARS = 7  # field width in characters: "10000" with room
LEVEL_CHARS = 4  # a threshold field: "100" with room
NAME_CHARS = 16  # a metric name field: "GPU 0 NVIDIA" with room; longer names scroll
TITLE_ROOM = 200  # px at 100 % beside the title (Segoe UI 9, as labels): icon, 3 x 46 px buttons
UP, DOWN = "", ""  # Segoe MDL2 "ChevronUp", "ChevronDown"
ICONS = ("Segoe MDL2 Assets", 8)  # as the overlay's buttons
HOVER = "#2D2D2D"  # DESIGN.md button hover background
# (group text, fields), each field (setting, text, shown value = stored value x factor):
# opacity is stored as 0.3-1 and shown in percent (DESIGN.md "30-100 %"). The metrics group
# has no number fields: it is the list of metric rows.
GROUPS = (
    (
        "graph",
        (
            ("interval_ms", "interval", 1),
            ("x_range_s", "x_range", 1),
            ("y_min", "y_min", 1),
            ("y_max", "y_max", 1),
            ("mean_window_s", "mean_window", 1),
        ),
    ),
    ("metrics", ()),
    ("window", (("opacity", "opacity", 100), ("size", "size", 1))),
)


class MetricRow(NamedTuple):
    """The widgets of one metric's row, in their column order."""

    check: tk.Checkbutton
    name: tk.Entry
    default: tk.Button
    colour: tk.Button
    up: tk.Button
    down: tk.Button
    warn: tk.Entry
    crit: tk.Entry


class SettingsWindow:
    """The settings window over `root`, editing `s` in place and calling `changed()` after each
    change."""

    def __init__(
        self,
        root: tk.Misc,
        s: Settings,
        labels: dict[str, str],
        scale: float,
        changed: Callable[[], None],
    ) -> None:
        """Build and show the window; `labels` maps metric ids to names, sizes are DESIGN.md
        pixels times `scale`.

        Raises tk.TclError when Tk cannot make the window.
        """
        self.settings, self.labels, self.changed = s, labels, changed
        # Makes this window again, in a new language; the overlay sets it.
        self.remake: Callable[[], object] = lambda: None
        self.win = win = tk.Toplevel(root, background=BACKGROUND)
        win.withdraw()  # shown once built, with its title bar already dark (ISS-054)
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.title(t("settings_title"))
        win.resizable(False, False)
        win.attributes("-topmost", True)  # the overlay is on top: do not open under it
        self.pad, self.gap = pad, gap = scaled(PAD, scale), scaled(GAP, scale)
        win.configure(padx=pad, pady=pad)
        self.label_font = label_font = font.Font(win, family="Segoe UI", size=9)
        head_font = font.Font(win, family="Segoe UI Semibold", size=9)
        # Windows cuts a title wider than its bar: leave room for all of it (R23).
        win.minsize(label_font.measure(t("settings_title")) + scaled(TITLE_ROOM, scale), 1)
        win.grid_columnconfigure(0, weight=1)  # the room left goes between labels and fields
        self.entries: dict[str, tk.Entry] = {}
        self.factors: dict[str, int] = {}
        row = 0
        for group, fields in GROUPS:
            head = tk.Label(win, text=t(group), font=head_font, fg=SECONDARY, bg=BACKGROUND)
            head.grid(row=row, column=0, columnspan=2, sticky="w", pady=(2 * gap if row else 0, 0))
            row += 1
            if group == "metrics":
                self._metrics_section(row)
                row += 1
            for key, text, factor in fields:
                label = tk.Label(win, text=t(text), font=label_font, fg=TEXT, bg=BACKGROUND)
                label.grid(row=row, column=0, sticky="w", pady=(gap, 0))
                take = functools.partial(self._take, key)
                entry = widgets.entry(win, label_font, FIELD_CHARS, take)
                entry.grid(row=row, column=1, sticky="e", padx=(2 * gap, 0), pady=(gap, 0))
                self.entries[key], self.factors[key] = entry, factor
                self._show(key)
                row += 1
                if key == "interval_ms":  # the CPU warning goes right under it (R11)
                    self.warning = tk.Label(
                        win, text=t("fast_warning"), font=label_font, fg=WARNING, bg=BACKGROUND
                    )
                    self.warning.grid(row=row, column=0, columnspan=2, sticky="w")
                    row += 1
            if group == "window":
                row = self._autostart_row(self._language_row(row))
        self._warn()
        win.update_idletasks()
        winutil.set_dark_title(int(win.wm_frame(), 16))
        win.deiconify()

    def close(self) -> None:
        """Close the window (X, Alt+F4), first taking a field typed but not confirmed (ISS-053)."""
        focused = self.win.focus_get()
        if isinstance(focused, tk.Entry):
            focused.event_generate("<FocusOut>")  # runs the field's own take
        self.win.destroy()

    def _language_row(self, row: int) -> int:
        """The language choice at grid `row` (R23, ADR 0005); returns the next free row."""
        label = tk.Label(self.win, text=t("language"), font=self.label_font, fg=TEXT, bg=BACKGROUND)
        label.grid(row=row, column=0, sticky="w", pady=(self.gap, 0))
        box = tk.Frame(self.win, background=BACKGROUND)
        box.grid(row=row, column=1, sticky="e", padx=(2 * self.gap, 0), pady=(self.gap, 0))
        self.language_var = tk.StringVar(self.win, value=self.settings.language)
        shown = {choice: t(f"language_{choice}") for choice in settings.LANGUAGES}
        self.language_buttons = widgets.choices(
            box, self.label_font, shown, self.language_var, self._take_language
        )
        return row + 1

    def _take_language(self) -> None:
        """Apply a newly picked language at once: the overlay redrawn and saved, then this
        window made again in it (R10, R23)."""
        choice = self.language_var.get()
        if choice == self.settings.language:
            return
        self.settings.language = choice
        texts.choose(choice)
        self.changed()
        self.remake()

    def _autostart_row(self, row: int) -> int:
        """The start with Windows box at grid `row`, as Windows will really do it, its refusal
        and "cannot start" lines under it (R10, ISS-058); returns the next free row."""
        self.autostart_var = tk.BooleanVar(self.win)
        self.autostart = widgets.check(
            self.win,
            self.label_font,
            t("start_with_windows"),
            self.autostart_var,
            self._toggle_autostart,
        )
        self.autostart.grid(row=row, column=0, columnspan=2, sticky="w", pady=(self.gap, 0))
        self.autostart_error = tk.Label(
            self.win, text=t("autostart_failed"), font=self.label_font, fg=CRITICAL, bg=BACKGROUND
        )
        self.autostart_error.grid(row=row + 1, column=0, columnspan=2, sticky="w")
        self.autostart_error.grid_remove()
        self.autostart_broken = tk.Label(
            self.win, text=t("autostart_broken"), font=self.label_font, fg=WARNING, bg=BACKGROUND
        )
        self.autostart_broken.grid(row=row + 2, column=0, columnspan=2, sticky="w")
        self.read_autostart()
        return row + 3

    def read_autostart(self) -> None:
        """Tick the box as Windows will really do it, with the "cannot start" line: Task
        Manager may change it while the window is open (ISS-082), and the file may differ."""
        on = autostart.is_enabled()
        self.autostart_var.set(on)
        self._show_broken(on and not autostart.can_start(autostart.stored() or ""))

    def _show_broken(self, broken: bool) -> None:
        """Show the orange line only while the entry Windows has cannot start (ISS-058)."""
        if broken:
            self.autostart_broken.grid()
        else:
            self.autostart_broken.grid_remove()

    def _toggle_autostart(self) -> None:
        """Turn start with Windows on or off as the box says; when Windows refuses, the box goes
        back and the red line shows (R10)."""
        on = self.autostart_var.get()
        if not autostart.enable(on):
            self.autostart_var.set(not on)
            self.autostart_error.grid()
            return
        self.autostart_error.grid_remove()
        self._show_broken(on and not autostart.can_start(autostart.command()))
        self.settings.start_with_windows = on
        self.changed()

    def _metrics_section(self, row: int) -> None:
        """One row per metric in a frame at grid `row`: show, name, default name, colour, up, down,
        levels (R3, R10, R24)."""
        self.metrics_frame = frame = tk.Frame(self.win, background=BACKGROUND)
        frame.grid(row=row, column=0, columnspan=2, sticky="ew")
        frame.grid_columnconfigure(0, weight=1)
        for key in ("warn", "crit"):
            tk.Label(
                frame, text=t(f"{key}_col"), font=self.label_font, fg=SECONDARY, bg=BACKGROUND
            ).grid(
                row=0,
                column=MetricRow._fields.index(key),
                sticky="e",
                padx=(self.gap, 0),
                pady=(self.gap, 0),
            )
        self.rows: dict[str, MetricRow] = {}
        for m in self.settings.metrics:
            self.rows[m.id] = self._metric_row(frame, m)
            self.rows[m.id].name.configure(justify="left")
            widgets.cap(self.rows[m.id].name, self.labels.get(m.id, m.id))
            self._show_name(m)
            self._show_level(m, "warn")
            self._show_level(m, "crit")
        self._place()

    def _metric_row(self, frame: tk.Frame, m: MetricSetting) -> MetricRow:
        """The widgets of `m`'s row, not yet placed."""
        icon = {"font": ICONS, "fg": SECONDARY, "bg": BACKGROUND}
        icon |= {"activebackground": HOVER, "activeforeground": TEXT}
        shown = tk.BooleanVar(frame, value=m.visible)
        return MetricRow(
            widgets.check(
                frame,
                self.label_font,
                self.labels.get(m.id, m.id),
                shown,
                functools.partial(self._toggle, m, shown),
            ),
            widgets.entry(
                frame, self.label_font, NAME_CHARS, functools.partial(self._take_name, m)
            ),
            widgets.button(
                frame,
                functools.partial(self._default_name, m),
                text=t("default_name"),
                font=self.label_font,
                fg=TEXT,
                bg=GRAPH_BG,
                activebackground=HOVER,
                activeforeground=TEXT,
                padx=self.gap,
            ),
            widgets.button(
                frame,
                functools.partial(self._pick, m),
                width=2,
                bg=m.colour,
                activebackground=m.colour,
            ),
            widgets.button(frame, functools.partial(self._move, m, -1), text=UP, **icon),
            widgets.button(frame, functools.partial(self._move, m, 1), text=DOWN, **icon),
            widgets.entry(
                frame,
                self.label_font,
                LEVEL_CHARS,
                functools.partial(self._take_level, m, "warn"),
            ),
            widgets.entry(
                frame,
                self.label_font,
                LEVEL_CHARS,
                functools.partial(self._take_level, m, "crit"),
            ),
        )

    def _place(self) -> None:
        """Grid the metric rows in the order of the settings; Tab follows that order too."""
        for i, m in enumerate(self.settings.metrics):
            for column, widget in enumerate(self.rows[m.id]):
                widget.grid(
                    row=i + 1,
                    column=column,
                    sticky="w" if column == 0 else "e",
                    padx=(0 if column == 0 else self.gap, 0),
                    pady=(self.gap, 0),
                )
                widget.lift()  # keyboard focus moves in stacking order

    def _toggle(self, m: MetricSetting, shown: tk.BooleanVar) -> None:
        """Show or hide `m` as its box says (R3)."""
        m.visible = shown.get()
        self.changed()

    def _move(self, m: MetricSetting, step: int) -> None:
        """Move `m` one place up (-1) or down (1); nothing at either end."""
        metrics = self.settings.metrics
        i = metrics.index(m)
        if not 0 <= i + step < len(metrics):
            return
        metrics[i], metrics[i + step] = metrics[i + step], metrics[i]
        self._place()
        self.changed()

    def _pick(self, m: MetricSetting) -> None:
        """Ask for a new colour of `m`; cancelling changes nothing."""
        title = t("colour_title", name=name_of(m, self.labels))
        colour = colorchooser.askcolor(m.colour, parent=self.win, title=title)[1]
        if colour is None or colour.lower() == m.colour.lower():
            return
        m.colour = colour
        self.rows[m.id].colour.configure(bg=colour, activebackground=colour)
        self.changed()

    def _number(self, entry: tk.Entry, what: str, old: object) -> float | None:
        """The number typed in `entry`, or None (logged) when it is not one."""
        text = entry.get().strip()
        try:
            return float(text.replace(",", "."))  # a French decimal comma too
        except ValueError:
            log.warning("settings window: %s %r is not a number, kept %s", what, text, old)
            return None

    def _warn(self) -> None:
        """Show the CPU warning only while the interval is below 1 s (R11)."""
        if settings.is_fast(self.settings):
            self.warning.grid()
        else:
            self.warning.grid_remove()

    def _show(self, key: str) -> None:
        """Put the current value of `key` in its field."""
        entry = self.entries[key]
        entry.delete(0, "end")
        entry.insert(0, f"{getattr(self.settings, key) * self.factors[key]:g}")

    def _take(self, key: str, _event: object = None) -> None:
        """Set `key` from its field and report a change; the field then shows what is set."""
        old = getattr(self.settings, key)
        value = self._number(self.entries[key], key, old)
        if value is not None:
            taken = settings.set_value(self.settings, key, value / self.factors[key])
            if taken and getattr(self.settings, key) != old:
                self.changed()
        self._show(key)
        self._warn()

    def _show_level(self, m: MetricSetting, key: str) -> None:
        """Put the level `key` ("warn" or "crit") of `m` in its field."""
        entry = getattr(self.rows[m.id], key)
        entry.delete(0, "end")
        entry.insert(0, f"{getattr(m, key):g}")

    def _take_level(self, m: MetricSetting, key: str, _event: object = None) -> None:
        """Set the level `key` of `m` from its field and report a change (R10)."""
        old = getattr(m, key)
        value = self._number(getattr(self.rows[m.id], key), f"{m.id} {key}", old)
        if value is not None and settings.set_threshold(m, key, value) and getattr(m, key) != old:
            self.changed()
        self._show_level(m, key)

    def _show_name(self, m: MetricSetting) -> None:
        """Put the name `m` is shown with in its field: the owner's, else the original (R24)."""
        entry = self.rows[m.id].name
        entry.delete(0, "end")
        entry.insert(0, name_of(m, self.labels))

    def _take_name(self, m: MetricSetting, _event: object = None) -> None:
        """Set the name of `m` from its field and report a change (R24); a refused one is put
        back."""
        old = m.name
        original = self.labels.get(m.id, m.id)
        typed = self.rows[m.id].name.get().strip()
        if typed != original:  # a long original with its end deleted (ISS-117)
            typed = typed[: settings.NAME_MAX]
        if settings.set_name(m, typed, original) and m.name != old:
            self.changed()
        self._show_name(m)

    def _default_name(self, m: MetricSetting) -> None:
        """Give `m` its original name back (R24); nothing when it already has it."""
        if m.name:
            m.name = ""
            self.changed()
        self._show_name(m)
