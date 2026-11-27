"""Tests for the size of the full and compact views (R25).

Purpose: prove the size setting is checked, saved and read back by `settings`, typed in the
settings window, and draws the full and compact views (not the bar) at that size.
"""

import logging
import tkinter as tk
from collections.abc import Iterator
from tkinter import font

import pytest

from perffloat import settings, texts
from perffloat.history import History
from perffloat.metrics import detect
from perffloat.ui import look, overlay, settings_window, views
from test_overlay import item_with_text
from test_settings_metrics import type_in as type_in_entry
from test_settings_window import type_in

PC = detect(["C:"], [("0x0_0x1", "NVIDIA")])
LABELS = {i.id: i.label for i in PC}


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test; Tk's font scale is put back, as Tk keeps it
    for the whole process, even in later roots."""
    r = tk.Tk()
    r.withdraw()
    before = r.tk.call("tk", "scaling")
    yield r
    r.tk.call("tk", "scaling", before)
    r.destroy()


@pytest.fixture(autouse=True)
def kept_fonts(monkeypatch: pytest.MonkeyPatch) -> list[font.Font]:
    """Every font made is kept: views drop theirs once drawn, and Tk then forgets its name."""
    kept: list[font.Font] = []

    class Kept(font.Font):
        """A font remembered in `kept`."""

        def __init__(self, *args: object, **kwargs: object) -> None:
            """Make the font and keep it."""
            super().__init__(*args, **kwargs)  # type: ignore[arg-type]
            kept.append(self)

    monkeypatch.setattr(font, "Font", Kept)
    return kept


@pytest.fixture(autouse=True)
def screen_100(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows reports a 100 % screen: the real one may be at 125 % once a test made the
    process DPI aware."""
    monkeypatch.setattr(overlay.winutil, "dpi_scale", lambda _f, fallback=1.0: 1.0)


def shown(root: tk.Tk, mode: str = "full", size: int = 100) -> overlay.Overlay:
    """An overlay of this PC's metrics in `mode` at `size`, one tick run."""
    s = settings.defaults(PC)
    s.mode, s.size = mode, size
    o = overlay.Overlay(root, s, PC, History(3600), lambda: dict.fromkeys(LABELS, 7.0))
    root.update()
    return o


def redrawn(o: overlay.Overlay, mode: str, size: int) -> None:
    """Draw `o` again in `mode` at `size`, as a change in the settings window does."""
    o.settings.mode, o.settings.size = mode, size
    o.apply()
    o.root.update()


def font_sizes(o: overlay.Overlay) -> list[int]:
    """The point size of every text item on the canvas (icons included), in drawing order."""
    c = o.canvas
    return [
        int(c.tk.call("font", "actual", c.itemcget(i, "font"), "-size"))
        for i in c.find_all()
        if c.type(i) == "text"
    ]


def boxes(o: overlay.Overlay) -> list[tuple[float, float]]:
    """Width and height of each graph (full) or gauge (compact) box."""
    rows: list[views.Row | views.Gauge] = o.view.rows  # type: ignore[assignment]
    return [(r.box[2] - r.box[0], r.box[3] - r.box[1]) for r in rows]


def width(o: overlay.Overlay) -> int:
    """The drawn width of the window's canvas."""
    return int(o.canvas.cget("width"))


def height(o: overlay.Overlay) -> int:
    """The drawn height of the window's canvas."""
    return int(o.canvas.cget("height"))


def test_size_saved_and_read_back_r25_r14() -> None:
    """R25, R14: size 150 is in the saved data and comes back after a reload."""
    s = settings.defaults(PC)
    assert s.size == 100
    s.size = 150
    d = settings.to_dict(s)
    assert d["size"] == 150
    assert settings.from_dict(d, PC).size == 150


def test_old_file_without_size_loads_100_r25(caplog: pytest.LogCaptureFixture) -> None:
    """R25: a settings file saved before S14e (no `size`) loads at 100, nothing logged."""
    d = settings.to_dict(settings.defaults(PC))
    del d["size"]
    with caplog.at_level(logging.WARNING):
        assert settings.from_dict(d, PC).size == 100
    assert caplog.records == []


def test_stored_size_out_of_range_clamped_r25(caplog: pytest.LogCaptureFixture) -> None:
    """R25: a stored size of 300 loads as 200, 10 as 50, each logged."""
    d = settings.to_dict(settings.defaults(PC))
    for stored, loaded in ((300, 200), (10, 50)):
        d["size"] = stored
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            assert settings.from_dict(d, PC).size == loaded
        assert f"settings: size {stored} out of 50-200, using {loaded}" in caplog.text


def test_set_value_size_out_of_range_refused_r25(caplog: pytest.LogCaptureFixture) -> None:
    """R25: set_value refuses a size out of 50-200 (False, kept, logged); 50 and 200 are taken."""
    s = settings.defaults(PC)
    with caplog.at_level(logging.WARNING):
        assert not settings.set_value(s, "size", 201)
        assert not settings.set_value(s, "size", 49.5)
    assert s.size == 100
    assert "settings: size 201 out of 50-200, kept 100" in caplog.text
    assert settings.set_value(s, "size", 200) and s.size == 200
    assert settings.set_value(s, "size", 50) and s.size == 50


@pytest.mark.parametrize("mode", ["full", "compact"])
def test_size_150_grows_full_and_compact_not_the_bar_r25(root: tk.Tk, mode: str) -> None:
    """R25: at size 150 the view's fonts (header and buttons included), graph or gauge boxes and
    width are 1.5 times those at 100: exact where pixels set them (gauges, graph widths, the
    full view's width), within 6 % where text sets them (a graph's height under its text line,
    the compact width from "100 %"), as fonts go in whole points (9 x 1.5 = 13.5 -> 14, R22).
    The bar keeps its fonts and size; Tk's own font scale never moves."""
    scaling = root.tk.call("tk", "scaling")
    o = shown(root, mode)
    fonts, box, wide = font_sizes(o), boxes(o), width(o)
    redrawn(o, "bar", 100)
    bar = font_sizes(o), width(o), height(o)
    redrawn(o, mode, 150)
    assert font_sizes(o) == [look.scaled(f, 1.5) for f in fonts]
    for (w1, h1), (w2, h2) in zip(box, boxes(o), strict=True):
        assert w2 == look.scaled(int(w1), 1.5)
        if mode == "compact":
            assert h2 == look.scaled(int(h1), 1.5)
        else:
            assert h2 == pytest.approx(1.5 * h1, rel=0.06)
    if mode == "full":
        assert width(o) == look.scaled(260, 1.5) == look.scaled(wide, 1.5)
    else:
        assert width(o) == pytest.approx(1.5 * wide, rel=0.06)
    redrawn(o, "bar", 150)
    assert (font_sizes(o), width(o), height(o)) == bar
    assert root.tk.call("tk", "scaling") == scaling


def test_new_screen_scale_keeps_the_size_r25_r22(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R25, R22: size 150 on a screen that becomes 150 %: the full view is drawn at 2.25 times
    its 100 % size (width 585 px, buttons 45 px), the bar at 1.5 times (33 px high)."""
    scale = [1.0]
    monkeypatch.setattr(overlay.winutil, "dpi_scale", lambda _f, fallback=1.0: scale[0])
    o = shown(root, size=150)
    scale[0] = 1.5
    o._rescale()
    root.update()
    assert width(o) == look.scaled(260, 2.25) == 585
    x0, _, x1, _ = o.canvas.coords(o.buttons["close"][0])
    assert x1 - x0 == look.scaled(overlay.BUTTON, 2.25) == 45
    redrawn(o, "bar", 150)
    assert height(o) == look.scaled(views.BAR, 1.5) == 33


def test_mode_switch_gives_each_its_size_r25(root: tk.Tk) -> None:
    """R25: at size 150, full -> compact -> bar -> full with the mode button: the bar has its
    100 % size, full its 150 % width each time."""
    o = shown(root, "bar")
    bar = width(o), height(o)
    redrawn(o, "full", 150)
    assert width(o) == look.scaled(260, 1.5)
    for _ in range(2):
        o.next_mode()
        root.update()
    assert o.settings.mode == "bar"
    assert (width(o), height(o)) == bar
    o.next_mode()
    root.update()
    assert width(o) == look.scaled(260, 1.5)


def test_typed_name_and_size_redraw_and_save_r10_r24_r25(root: tk.Tk) -> None:
    """R10 for R24 and R25: a name and a size typed in the settings window of a running overlay
    are drawn at once and are in the settings saved at once."""
    o = shown(root)
    saved: list[dict[str, object]] = []
    o.save = lambda: saved.append(settings.to_dict(o.settings))
    o.open_settings()
    w = o.settings_window
    assert w is not None
    type_in(w, "size", "150")
    root.update()
    assert width(o) == look.scaled(260, 1.5)
    assert saved[-1]["size"] == 150
    type_in_entry(w, w.rows["gpu0"].name, "Jeu")
    root.update()
    item_with_text(o.canvas, "Jeu")
    metrics: list[dict[str, object]] = saved[-1]["metrics"]  # type: ignore[assignment]
    assert [m["name"] for m in metrics if m["id"] == "gpu0"] == ["Jeu"]
    assert saved[-1]["size"] == 150


def window(root: tk.Tk) -> tuple[settings_window.SettingsWindow, list[int]]:
    """A settings window over this PC's defaults, and its change list."""
    calls: list[int] = []
    s = settings.defaults(PC)
    return settings_window.SettingsWindow(root, s, LABELS, 1.0, lambda: calls.append(1)), calls


def test_typed_size_out_of_range_refused_r25(root: tk.Tk, caplog: pytest.LogCaptureFixture) -> None:
    """R25: 300 typed as the size is refused: logged, field back to 100, no change reported;
    75 is then taken."""
    w, calls = window(root)
    assert w.entries["size"].get() == "100"
    with caplog.at_level(logging.WARNING):
        type_in(w, "size", "300")
    assert (w.settings.size, w.entries["size"].get(), calls) == (100, "100", [])
    assert "settings: size 300.0 out of 50-200, kept 100" in caplog.text
    type_in(w, "size", "75")
    assert (w.settings.size, calls) == (75, [1])


def test_typed_size_not_a_number_refused_r25(root: tk.Tk, caplog: pytest.LogCaptureFixture) -> None:
    """R25: "big" typed as the size is refused: logged, field back to 100, no change reported."""
    w, calls = window(root)
    with caplog.at_level(logging.WARNING):
        type_in(w, "size", "big")
    assert (w.settings.size, w.entries["size"].get(), calls) == (100, "100", [])
    assert "settings window: size 'big' is not a number, kept 100" in caplog.text


def test_size_label_in_french_r23(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: the size field's label is "Taille (%)" when PERFFLOAT_LANG=fr, "Size (%)" in English."""
    assert texts.TEXTS["en"]["size"] == "Size (%)"
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    texts.language.cache_clear()
    w, _ = window(root)
    row = w.entries["size"].grid_info()["row"]
    assert w.win.grid_slaves(row=row, column=0)[0].cget("text") == "Taille (%)"


def test_long_name_cut_in_compact_at_200_iss090(root: tk.Tk) -> None:
    """ISS-090 (owner: cut it): a 40-character GPU name in compact widens nothing at 100 and is
    cut with "…" to its gauge column; at size 200 the window stays narrower than the laptop's
    1536 px screen."""
    o = shown(root, "compact")
    narrow = width(o)
    o.settings.metrics[1].name = "W" * settings.NAME_MAX
    redrawn(o, "compact", 100)
    assert width(o) == narrow
    redrawn(o, "compact", 200)
    assert width(o) < 1536
    gauges: list[views.Gauge] = o.view.rows  # type: ignore[assignment]
    label = o.canvas.itemcget(gauges[1].label, "text")
    assert label.startswith("W") and label.endswith("…")


def test_bigger_size_at_screen_edge_pulled_back_r25_r16(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R25, R16: a full view touching the right edge of a 1536 px screen, set to size 150, is
    moved left so all of it stays on the screen (logged)."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [(0, 0, 1536, 864)])
    o = shown(root)
    o.settings.x = 1536 - o.win.winfo_reqwidth()
    o.apply()
    root.update()
    with caplog.at_level(logging.INFO):
        redrawn(o, "full", 150)
    assert o.settings.x + o.win.winfo_reqwidth() == 1536
    assert "is not fully on a screen, moved to" in caplog.text
