"""Tests for the settings window on a real Tk root.

Purpose: prove the form shows the settings, takes a typed value on Enter or when leaving the
field (R10), reverts typed nonsense, shows a clamped value (R11), and speaks French (R23);
and that the overlay's gear opens it and applies each change at once (R10).
"""

import logging
import time
import tkinter as tk
from collections.abc import Iterator
from tkinter import font

import pytest

from perffloat import settings, texts, winutil
from perffloat.history import History
from perffloat.ui import look, overlay, settings_window
from test_overlay import INFOS, click, frame, item_with_text
from test_overlay import make as make_overlay

log = logging.getLogger("perffloat.tests")
FOCUS_WAIT_S = 1.0  # how long Windows is given to hand a test field the keyboard focus


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test."""
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


def make(
    root: tk.Tk, s: settings.Settings | None = None
) -> tuple[settings_window.SettingsWindow, list[int]]:
    """A settings window over default settings, and the list its changes are counted in."""
    calls: list[int] = []
    w = settings_window.SettingsWindow(
        root, s or settings.defaults(INFOS), {}, 1.0, lambda: calls.append(1)
    )
    return w, calls


def fill(w: settings_window.SettingsWindow, entry: tk.Entry, text: str) -> None:
    """Give `entry` the keyboard focus and replace its text.

    Tk delivers key events only to the field that has the focus: when Windows gives it none
    within FOCUS_WAIT_S, the test fails saying so, not on a value never taken (ISS-060).
    """
    deadline = time.monotonic() + FOCUS_WAIT_S
    entry.focus_force()
    w.win.update()
    while entry.focus_get() is not entry:
        if time.monotonic() > deadline:
            pytest.fail("keyboard focus refused: another window holds it (ISS-060)")
        time.sleep(0.05)
        entry.focus_force()
        w.win.update()
    entry.delete(0, "end")
    entry.insert(0, text)


def type_in(
    w: settings_window.SettingsWindow, key: str, text: str, event: str = "<Return>"
) -> None:
    """Replace the text of the field of `key` and send `event` to it."""
    entry = w.entries[key]
    fill(w, entry, text)
    entry.event_generate(event)


def test_form_shows_the_settings_r10(root: tk.Tk) -> None:
    """R10: the seven fields show the current values; opacity in percent (size: S14e, R25)."""
    w, _ = make(root)
    shown = {key: entry.get() for key, entry in w.entries.items()}
    assert shown == {
        "interval_ms": "1000",
        "x_range_s": "60",
        "y_min": "0",
        "y_max": "100",
        "mean_window_s": "300",
        "opacity": "90",
        "size": "100",
    }
    assert w.win.title() == "PerfFloat - Settings"


def test_typed_value_taken_on_enter_and_on_leaving_r10(root: tk.Tk) -> None:
    """R10: Enter or leaving the field sets the value and reports one change each."""
    w, calls = make(root)
    type_in(w, "interval_ms", "250")
    assert (w.settings.interval_ms, calls) == (250, [1])
    type_in(w, "opacity", "50", "<FocusOut>")
    assert (w.settings.opacity, calls) == (0.5, [1, 1])
    type_in(w, "opacity", "50")  # the same value again: no change reported
    assert calls == [1, 1]


def test_decimal_comma_accepted(root: tk.Tk) -> None:
    """A French decimal comma is read as a point."""
    w, _ = make(root)
    type_in(w, "y_max", "80,5")
    assert w.settings.y_max == 80.5
    assert w.entries["y_max"].get() == "80.5"


def test_nonsense_reverts_the_field(root: tk.Tk, caplog: pytest.LogCaptureFixture) -> None:
    """Typed nonsense: the field shows the old value again, nothing changes, logged."""
    w, calls = make(root)
    with caplog.at_level(logging.WARNING):
        type_in(w, "x_range_s", "abc")
    assert w.entries["x_range_s"].get() == "60"
    assert (w.settings.x_range_s, calls) == (60, [])
    assert "settings window: x_range_s 'abc' is not a number, kept 60" in caplog.text


def test_refused_value_reverts_the_field(root: tk.Tk, caplog: pytest.LogCaptureFixture) -> None:
    """y min above y max: refused by settings (logged there), the field shows the old value."""
    w, calls = make(root)
    with caplog.at_level(logging.WARNING):
        type_in(w, "y_min", "100")
    assert (w.entries["y_min"].get(), w.settings.y_min, calls) == ("0", 0.0, [])
    assert "not below y_max" in caplog.text


def test_out_of_range_shows_the_clamped_value_r11(root: tk.Tk) -> None:
    """R11: 20000 ms is set and shown as 10000."""
    w, calls = make(root)
    type_in(w, "interval_ms", "20000")
    assert (w.entries["interval_ms"].get(), w.settings.interval_ms, calls) == ("10000", 10000, [1])


def test_labels_in_french_r23(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: the window speaks French when PERFFLOAT_LANG=fr."""
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    texts.language.cache_clear()
    w, _ = make(root)
    labels = {child.cget("text") for child in w.win.winfo_children() if isinstance(child, tk.Label)}
    assert {texts.TEXTS["fr"][k] for k in ("graph", "window", "interval", "opacity")} <= labels
    assert w.win.title() == texts.TEXTS["fr"]["settings_title"]


def pump(root: tk.Tk, seconds: float) -> None:
    """Let Tk run its timers for `seconds`."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.01)


def test_gear_opens_one_settings_window_r10(root: tk.Tk) -> None:
    """R10: the gear opens the settings window; a second click brings the same one forward;
    once it is closed the gear opens a new one."""
    o = make_overlay(root)
    root.update()
    assert list(o.buttons) == ["mode", "pin", "dock", "settings", "close"]
    assert o.canvas.itemcget(o.buttons["settings"][1], "text") == overlay.GEAR
    click(o, o.buttons["settings"][1])
    first = o.settings_window
    assert first is not None and first.win.winfo_exists()
    click(o, o.buttons["settings"][1])
    assert o.settings_window is first
    assert [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)] == [o.win, first.win]
    first.win.destroy()
    click(o, o.buttons["settings"][1])
    assert o.settings_window is not first and o.settings_window.win.winfo_exists()


def test_gear_in_compact_header(root: tk.Tk) -> None:
    """The compact header has the gear too, and room for its five buttons."""
    o = make_overlay(root)
    o.settings.mode = "compact"
    o._rebuild()
    assert list(o.buttons) == ["mode", "pin", "dock", "settings", "close"]
    mode_left = o.canvas.bbox(o.buttons["mode"][0])[0]
    assert o.canvas.bbox(item_with_text(o.canvas, "PerfFloat"))[2] < mode_left


def test_opacity_applied_still_a_tool_window_and_saved_r10(root: tk.Tk) -> None:
    """R10, ISS-035: opacity 50 % shows at once; -alpha clears the tool-window style, so it is
    set again: still no taskbar button, still on top; the change is saved once."""
    o = make_overlay(root)
    saves: list[int] = []
    o.save = lambda: saves.append(1)
    root.update()
    o.open_settings()
    assert o.settings_window is not None
    type_in(o.settings_window, "opacity", "50")
    root.update()
    assert float(o.win.attributes("-alpha")) == 0.5
    style = winutil._ex_style(frame(o))
    assert style is not None
    assert style & winutil.WS_EX_TOOLWINDOW and not style & winutil.WS_EX_APPWINDOW
    assert winutil.is_topmost(frame(o))
    assert saves == [1]


def test_longer_range_and_mean_window_keep_more_history_r10(root: tk.Tk) -> None:
    """R10: the history keeps the longer of the time shown and the average window."""
    o = make_overlay(root, history=History(300))
    root.update()
    o.open_settings()
    assert o.settings_window is not None
    type_in(o.settings_window, "x_range_s", "600")
    assert o.history.keep == 600
    type_in(o.settings_window, "mean_window_s", "3600")
    assert o.history.keep == 3600


def test_faster_interval_takes_effect_at_once_r10(root: tk.Tk) -> None:
    """R10: from 10 s to 100 ms, the tick booked 10 s ahead is replaced at once."""
    calls: list[int] = []

    def sample() -> dict[str, float | None]:
        """Count the readings."""
        calls.append(1)
        return {"cpu": 10.0, "ram": 50.0}

    o = make_overlay(root, sample=sample)
    o.settings.interval_ms = 10000
    root.update()  # the first tick runs and books the next one 10 s ahead
    assert calls == [1]
    o.open_settings()
    assert o.settings_window is not None
    type_in(o.settings_window, "interval_ms", "100")
    pump(root, 0.6)
    assert len(calls) >= 4


def test_fast_interval_shows_the_orange_warning_r11(root: tk.Tk) -> None:
    """R11: below 1 s the orange CPU warning shows under the interval; at 1 s it goes."""
    w, _ = make(root)
    assert w.warning.winfo_manager() == ""
    assert (w.warning.cget("text"), w.warning.cget("fg")) == (
        "Faster than 1 s uses more CPU.",
        look.WARNING,
    )
    type_in(w, "interval_ms", "250")
    assert w.warning.winfo_manager() == "grid"
    assert w.warning.grid_info()["row"] == w.entries["interval_ms"].grid_info()["row"] + 1
    type_in(w, "interval_ms", "1000")
    assert w.warning.winfo_manager() == ""


def test_warning_shown_at_open_when_already_fast_r11(root: tk.Tk) -> None:
    """R11: a saved 500 ms interval shows the warning as soon as the window opens."""
    s = settings.defaults(INFOS)
    s.interval_ms = 500
    w, _ = make(root, s)
    assert w.warning.winfo_manager() == "grid"


def test_250_ms_gives_16_new_points_in_5_s_r11(root: tk.Tk) -> None:
    """R11: set to 250 ms in the window, the history holds at least 16 new points 5 s later."""
    o = make_overlay(root)
    o.clock = time.time  # type: ignore[method-assign]  # real time: the real loop runs
    root.update()
    o.open_settings()
    assert o.settings_window is not None
    type_in(o.settings_window, "interval_ms", "250")
    start = time.time()
    pump(root, 5.0)
    new = len(o.history.series("cpu", start))
    log.info("250 ms: %d new points in 5 s", new)
    assert new >= 16


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_window_wide_enough_for_its_title_r23(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, lang: str
) -> None:
    """R23: the window is wide enough for its whole title next to the caption buttons."""
    monkeypatch.setenv("PERFFLOAT_LANG", lang)
    texts.language.cache_clear()
    w, _ = make(root)
    w.win.update()
    title_w = font.Font(root, family="Segoe UI", size=9).measure(w.win.title())
    assert w.win.winfo_width() >= title_w + settings_window.TITLE_ROOM


def test_refused_focus_fails_with_its_name_iss060(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-060: Windows refuses the keyboard focus (focus_force does nothing): the typing helper
    fails saying so, before it touches the field."""
    w, calls = make(root)
    entry = w.entries["interval_ms"]
    monkeypatch.setattr(entry, "focus_force", lambda: None)
    with pytest.raises(pytest.fail.Exception, match="keyboard focus refused"):
        type_in(w, "interval_ms", "250")
    assert (entry.get(), calls) == ("1000", [])
