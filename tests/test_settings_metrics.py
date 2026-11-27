"""Tests for the metrics section of the settings window on a real Tk root.

Purpose: prove each metric can be shown or hidden (R3), moved up and down, recoloured and given
its thresholds (R10), each change reported once, refused values put back, and French (R23).
"""

import ctypes
import logging
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import settings, texts, winutil
from perffloat.history import History
from perffloat.metrics import detect
from perffloat.ui import look, overlay, settings_window, views
from test_settings_window import fill

PC = detect(["C:", "D:"], [("0x0_0x1", "NVIDIA")])
LABELS = {i.id: i.label for i in PC}


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test."""
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


def make(root: tk.Tk) -> tuple[settings_window.SettingsWindow, list[int]]:
    """A settings window over this PC's default settings, and the list its changes go in."""
    calls: list[int] = []
    s = settings.defaults(PC)
    return settings_window.SettingsWindow(root, s, LABELS, 1.0, lambda: calls.append(1)), calls


def ids(w: settings_window.SettingsWindow) -> list[str]:
    """Metric ids in display order."""
    return [m.id for m in w.settings.metrics]


def metric(w: settings_window.SettingsWindow, metric_id: str) -> settings.MetricSetting:
    """The setting of `metric_id`."""
    return next(m for m in w.settings.metrics if m.id == metric_id)


def type_in(w: settings_window.SettingsWindow, entry: tk.Entry, text: str) -> None:
    """Replace the text of `entry` and press Enter in it."""
    fill(w, entry, text)
    entry.event_generate("<Return>")


def test_ticking_d_shows_it_r3(root: tk.Tk) -> None:
    """R3: D: starts hidden and unticked; ticking it shows it and reports one change."""
    w, calls = make(root)
    check = w.rows["disk_D"].check
    assert check.cget("text") == "D:"
    assert not metric(w, "disk_D").visible
    check.invoke()
    assert (metric(w, "disk_D").visible, calls) == (True, [1])
    check.invoke()
    assert (metric(w, "disk_D").visible, calls) == (False, [1, 1])


def test_ram_moved_to_the_top_r10(root: tk.Tk) -> None:
    """R10: RAM, last, goes up one place per click to the top; its row moves with it; one more
    click at the top changes nothing."""
    w, calls = make(root)
    assert ids(w)[-1] == "ram"
    for _ in range(len(ids(w)) - 1):
        w.rows["ram"].up.invoke()
    assert ids(w) == ["ram", "cpu", "gpu0", "disk_C", "disk_D"]
    assert len(calls) == 4
    first_row = w.rows["ram"].check.grid_info()["row"]
    assert first_row < w.rows["cpu"].check.grid_info()["row"]
    w.rows["ram"].up.invoke()
    assert (ids(w)[0], len(calls)) == ("ram", 4)


def test_down_at_the_bottom_changes_nothing(root: tk.Tk) -> None:
    """The last metric cannot go further down; CPU goes down one place."""
    w, calls = make(root)
    w.rows["ram"].down.invoke()
    assert (ids(w)[-1], calls) == ("ram", [])
    w.rows["cpu"].down.invoke()
    assert (ids(w)[:2], calls) == (["gpu0", "cpu"], [1])


def test_colour_picked_r10(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """R10: the colour picked is set, shown on the button, one change; the picker opens on the
    metric's colour with its name in the title."""
    asked: list[tuple[object, ...]] = []

    def pick(colour: str, parent: tk.Misc, title: str) -> tuple[object, str]:
        """Answer as the dialog does when a colour is chosen."""
        asked.append((colour, title))
        return (1, 2, 3), "#010203"

    monkeypatch.setattr(settings_window.colorchooser, "askcolor", pick)
    w, calls = make(root)
    w.rows["cpu"].colour.invoke()
    assert asked == [("#3794FF", "Colour of CPU")]
    assert (metric(w, "cpu").colour, w.rows["cpu"].colour.cget("bg"), calls) == (
        "#010203",
        "#010203",
        [1],
    )


def test_colour_picker_cancelled_changes_nothing(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling the picker leaves the colour and reports no change."""
    monkeypatch.setattr(settings_window.colorchooser, "askcolor", lambda *a, **k: (None, None))
    w, calls = make(root)
    w.rows["cpu"].colour.invoke()
    assert (metric(w, "cpu").colour, calls) == ("#3794FF", [])


def test_threshold_typed_r10(root: tk.Tk) -> None:
    """R10: a warning level typed and confirmed is set, one change; the fields show the levels."""
    w, calls = make(root)
    assert (w.rows["cpu"].warn.get(), w.rows["cpu"].crit.get()) == ("80", "95")
    type_in(w, w.rows["cpu"].warn, "70")
    assert (metric(w, "cpu").warn, calls) == (70.0, [1])


def test_warning_above_critical_reverts(root: tk.Tk, caplog: pytest.LogCaptureFixture) -> None:
    """Warning above critical: refused (logged by settings), the field shows 80 again."""
    w, calls = make(root)
    with caplog.at_level(logging.WARNING):
        type_in(w, w.rows["cpu"].warn, "99")
    assert (w.rows["cpu"].warn.get(), metric(w, "cpu").warn, calls) == ("80", 80.0, [])
    assert "settings: cpu warn 99.0 above crit 95.0, kept 80.0-95.0" in caplog.text


def test_threshold_nonsense_reverts(root: tk.Tk, caplog: pytest.LogCaptureFixture) -> None:
    """Typed nonsense in a level: the field shows the old value, nothing changes, logged."""
    w, calls = make(root)
    with caplog.at_level(logging.WARNING):
        type_in(w, w.rows["ram"].crit, "x")
    assert (w.rows["ram"].crit.get(), calls) == ("95", [])
    assert "settings window: ram crit 'x' is not a number, kept 95.0" in caplog.text


def test_start_with_windows_ticked_r10(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """R10: ticking the box turns start with Windows on, sets the setting, one change; unticking
    turns it off."""
    asked: list[bool] = []
    monkeypatch.setattr(settings_window.autostart, "enable", lambda on: asked.append(on) or True)
    w, calls = make(root)
    assert w.autostart.cget("text") == "Start with Windows"
    w.autostart.invoke()
    assert (asked, w.settings.start_with_windows, calls) == ([True], True, [1])
    w.autostart.invoke()
    assert (asked, w.settings.start_with_windows, calls) == ([True, False], False, [1, 1])
    assert w.autostart_error.winfo_manager() == ""


def test_start_with_windows_refused_reverts_r10(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R10: Windows refuses: the box goes back off, a red line says so, nothing changes; a later
    success hides the line."""
    monkeypatch.setattr(settings_window.autostart, "enable", lambda on: False)
    w, calls = make(root)
    w.autostart.invoke()
    assert (w.autostart_var.get(), w.settings.start_with_windows, calls) == (False, False, [])
    assert w.autostart_error.winfo_manager() == "grid"
    assert (w.autostart_error.cget("text"), w.autostart_error.cget("fg")) == (
        "Windows refused the change.",
        look.CRITICAL,
    )
    monkeypatch.setattr(settings_window.autostart, "enable", lambda on: True)
    w.autostart.invoke()
    assert w.autostart_error.winfo_manager() == ""


def test_closing_takes_the_unconfirmed_field_iss053(root: tk.Tk) -> None:
    """ISS-053: 500 typed in the interval without Enter, then the window closed (X or Alt+F4):
    500 is set, one change, the window is gone."""
    w, calls = make(root)
    entry = w.entries["interval_ms"]
    fill(w, entry, "500")
    w.win.tk.call(w.win.protocol("WM_DELETE_WINDOW"))  # what X and Alt+F4 run
    assert (w.settings.interval_ms, calls) == (500, [1])
    assert not w.win.winfo_exists()


def test_title_bar_is_dark_iss054(root: tk.Tk) -> None:
    """ISS-054: Windows reads the settings window's title bar back as dark."""
    w, _ = make(root)
    w.win.update()
    value = ctypes.c_int(0)
    hwnd = int(w.win.wm_frame(), 16)
    winutil.dwmapi.DwmGetWindowAttribute(
        hwnd, winutil.DARK_TITLE, ctypes.byref(value), ctypes.sizeof(value)
    )
    assert value.value == 1


def live(root: tk.Tk) -> tuple[overlay.Overlay, settings_window.SettingsWindow]:
    """An overlay of this PC's metrics, one tick run, and its settings window open."""
    readings: dict[str, float | None] = {i.id: 7.0 for i in PC}
    o = overlay.Overlay(root, settings.defaults(PC), PC, History(3600), lambda: dict(readings))
    root.update()
    o.open_settings()
    assert o.settings_window is not None
    return o, o.settings_window


def test_ticking_d_adds_its_row_at_once_r3(root: tk.Tk) -> None:
    """R3: ticking D: in the open settings window adds its row to the overlay at once, with
    its last reading."""
    o, w = live(root)
    assert "disk_D" not in [r.metric.id for r in o.view.rows]
    w.rows["disk_D"].check.invoke()
    row = next(r for r in o.view.rows if r.metric.id == "disk_D")
    assert isinstance(row, views.Row)
    assert o.canvas.itemcget(row.pct, "text") == look.fmt_pct(7.0)


def test_warning_level_typed_colours_the_overlay_at_once_r12(root: tk.Tk) -> None:
    """R12: CPU reads 7 %; a warning level of 5 typed in the settings window draws its % in the
    warning colour at once."""
    o, w = live(root)
    row = next(r for r in o.view.rows if r.metric.id == "cpu")
    assert isinstance(row, views.Row)
    assert o.canvas.itemcget(row.pct, "fill") != look.WARNING
    type_in(w, w.rows["cpu"].warn, "5")
    row = next(r for r in o.view.rows if r.metric.id == "cpu")
    assert isinstance(row, views.Row)
    assert o.canvas.itemcget(row.pct, "fill") == look.WARNING


@pytest.mark.parametrize("mode", settings.MODES)
def test_ram_moved_to_the_top_in_every_mode_r10(root: tk.Tk, mode: str) -> None:
    """R10: RAM moved to the top in the settings window comes first in full, compact and bar."""
    o, w = live(root)
    o.settings.mode = mode
    o._rebuild()
    for _ in range(len(o.settings.metrics) - 1):
        w.rows["ram"].up.invoke()
    assert o.view.rows[0].metric.id == "ram"


def test_metrics_section_in_french_r23(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: the section title and column titles are French when PERFFLOAT_LANG=fr."""
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    texts.language.cache_clear()
    w, _ = make(root)
    shown = {
        child.cget("text")
        for parent in (w.win, w.metrics_frame)
        for child in parent.winfo_children()
        if isinstance(child, tk.Label)
    }
    assert {texts.TEXTS["fr"][k] for k in ("metrics", "warn_col", "crit_col")} <= shown
