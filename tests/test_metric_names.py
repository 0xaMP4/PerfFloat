"""Tests for the metric names the owner chooses (R24).

Purpose: prove a name is checked, saved and read back by `settings`, typed in the settings
window (and put back to the original by "Default name"), and shown in every view.
"""

import logging
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import settings, texts
from perffloat.history import History
from perffloat.metrics import detect
from perffloat.ui import overlay, settings_window
from test_overlay import item_with_text
from test_settings_metrics import type_in
from test_settings_window import fill

PC = detect(["C:"], [("0x0_0x1", "NVIDIA")])
LABELS = {i.id: i.label for i in PC}
LONG = "GPU 0 NVIDIA GeForce GTX 1070 Founders Edi."  # a long original name


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test."""
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


def gpu(s: settings.Settings) -> settings.MetricSetting:
    """The GPU's setting."""
    return next(m for m in s.metrics if m.id == "gpu0")


def test_name_saved_and_read_back_r24() -> None:
    """R24: a name set on the GPU is saved and read back."""
    s = settings.defaults(PC)
    assert gpu(s).name == ""
    gpu(s).name = "Carte graphique"
    assert gpu(settings.from_dict(settings.to_dict(s), PC)).name == "Carte graphique"


def test_old_file_without_name_keeps_original_names_r24(caplog: pytest.LogCaptureFixture) -> None:
    """A file saved before S14d has no `name`: every metric loads with "", nothing logged."""
    d = settings.to_dict(settings.defaults(PC))
    for entry in d["metrics"]:  # type: ignore[union-attr]
        del entry["name"]
    with caplog.at_level(logging.WARNING):
        s = settings.from_dict(d, PC)
    assert [m.name for m in s.metrics] == ["", "", "", ""]
    assert caplog.text == ""


def test_stored_name_trimmed_r24() -> None:
    """A stored name is trimmed of spaces at both ends."""
    d = settings.to_dict(settings.defaults(PC))
    d["metrics"][1]["name"] = "  Jeu  "  # type: ignore[index]
    assert gpu(settings.from_dict(d, PC)).name == "Jeu"


@pytest.mark.parametrize("bad", ["x" * 41, 5, None])
def test_stored_bad_name_gives_the_original_logged_r24(
    caplog: pytest.LogCaptureFixture, bad: object
) -> None:
    """A stored name longer than 40 characters or not text: "" (the original name), logged."""
    d = settings.to_dict(settings.defaults(PC))
    d["metrics"][1]["name"] = bad  # type: ignore[index]
    with caplog.at_level(logging.WARNING):
        s = settings.from_dict(d, PC)
    assert gpu(s).name == ""
    assert f"settings: metrics gpu0 name is {bad!r}, using ''" in caplog.text


def test_set_name_trims_blank_and_original_give_default_r24() -> None:
    """R24: "  Jeu  " is set as "Jeu"; only spaces, or the original name typed back, give ""."""
    m = gpu(settings.defaults(PC))
    assert settings.set_name(m, "  Jeu  ", "GPU 0 NVIDIA") and m.name == "Jeu"
    assert settings.set_name(m, "   ", "GPU 0 NVIDIA") and m.name == ""
    m.name = "Jeu"
    assert settings.set_name(m, " GPU 0 NVIDIA ", "GPU 0 NVIDIA") and m.name == ""
    assert settings.set_name(m, "x" * 40, "GPU 0 NVIDIA") and m.name == "x" * 40


def test_set_name_too_long_refused_r24(caplog: pytest.LogCaptureFixture) -> None:
    """A name of 41 characters is refused: False, the old name kept, logged."""
    m = gpu(settings.defaults(PC))
    m.name = "Jeu"
    with caplog.at_level(logging.WARNING):
        assert not settings.set_name(m, "x" * 41, "GPU 0 NVIDIA")
    assert m.name == "Jeu"
    assert f"settings: gpu0 name {'x' * 41!r} longer than 40 characters, kept 'Jeu'" in caplog.text


def test_long_original_typed_back_gives_default_iss108_r24(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R24: an original name of 43 characters typed back gives "" (the original), nothing
    logged."""
    m = gpu(settings.defaults(PC))
    m.name = "Jeu"
    with caplog.at_level(logging.WARNING):
        assert settings.set_name(m, f" {LONG} ", LONG)
    assert (m.name, caplog.text) == ("", "")


def window(root: tk.Tk, name: str = "") -> tuple[settings_window.SettingsWindow, list[int]]:
    """A settings window over this PC's defaults, the GPU named `name`, and its change list."""
    calls: list[int] = []
    s = settings.defaults(PC)
    gpu(s).name = name
    return settings_window.SettingsWindow(root, s, LABELS, 1.0, lambda: calls.append(1)), calls


def test_typed_name_taken_on_enter_and_on_leaving_r24(root: tk.Tk) -> None:
    """R24: the field shows the original name; a name typed is taken on Enter and on leaving the
    field, one change each, and the field shows it."""
    w, calls = window(root)
    field = w.rows["gpu0"].name
    assert field.get() == "GPU 0 NVIDIA"
    type_in(w, field, "  Jeu ")
    assert (gpu(w.settings).name, field.get(), calls) == ("Jeu", "Jeu", [1])
    field.delete(0, "end")
    field.insert(0, "Carte")
    field.event_generate("<FocusOut>")
    assert (gpu(w.settings).name, calls) == ("Carte", [1, 1])
    type_in(w, field, "Carte")  # the same name again: no change reported
    assert calls == [1, 1]


def test_default_name_button_brings_back_the_original_r24(root: tk.Tk) -> None:
    """R24: "Default name" sets "" (the original name) and shows it, one change; pressed again,
    nothing changes."""
    w, calls = window(root, "Jeu")
    row = w.rows["gpu0"]
    assert (row.name.get(), row.default.cget("text")) == ("Jeu", "Default name")
    row.default.invoke()
    assert (gpu(w.settings).name, row.name.get(), calls) == ("", "GPU 0 NVIDIA", [1])
    row.default.invoke()
    assert calls == [1]


def test_empty_field_brings_back_the_original_r24(root: tk.Tk) -> None:
    """R24: a field emptied (or only spaces) gives the original name back, shown in the field."""
    w, calls = window(root, "Jeu")
    type_in(w, w.rows["gpu0"].name, "   ")
    assert (gpu(w.settings).name, w.rows["gpu0"].name.get(), calls) == ("", "GPU 0 NVIDIA", [1])


def test_too_long_typed_name_refused_r24(root: tk.Tk, caplog: pytest.LogCaptureFixture) -> None:
    """R24, ISS-108: 45 characters typed: the field keeps the first 40 at once, which are taken,
    one change, nothing logged. Only the characters past 40 are refused (S14d's plan keeps this
    test's name)."""
    w, calls = window(root, "Jeu")
    field = w.rows["gpu0"].name
    typed = "".join(chr(ord("A") + i % 26) for i in range(45))
    with caplog.at_level(logging.WARNING):
        fill(w, field, typed)
        assert field.get() == typed[:40]
        field.event_generate("<Return>")
    assert (gpu(w.settings).name, field.get(), calls) == (typed[:40], typed[:40], [1])
    assert caplog.text == ""


def test_long_original_shown_whole_and_typed_back_iss108_r24(
    root: tk.Tk, caplog: pytest.LogCaptureFixture
) -> None:
    """R24: a GPU with a 43-character original name: shown whole, left as it is logs nothing;
    after a custom name, the original typed back is not cut and gives "" (the original)."""
    assert len(LONG) > settings.NAME_MAX
    calls: list[int] = []
    s = settings.defaults(PC)
    labels = LABELS | {"gpu0": LONG}
    w = settings_window.SettingsWindow(root, s, labels, 1.0, lambda: calls.append(1))
    field = w.rows["gpu0"].name
    with caplog.at_level(logging.WARNING):
        assert field.get() == LONG
        field.event_generate("<FocusOut>")
        assert (gpu(s).name, field.get(), calls) == ("", LONG, [])
        type_in(w, field, "Jeu")
        type_in(w, field, LONG)
    assert (gpu(s).name, field.get(), calls) == ("", LONG, [1, 1])
    assert caplog.text == ""


def test_closing_takes_the_unconfirmed_name_r24(root: tk.Tk) -> None:
    """A name typed without Enter, then the window closed (X or Alt+F4): the name is taken."""
    w, calls = window(root)
    field = w.rows["gpu0"].name
    fill(w, field, "Jeu")
    w.win.tk.call(w.win.protocol("WM_DELETE_WINDOW"))  # what X and Alt+F4 run
    assert (gpu(w.settings).name, calls) == ("Jeu", [1])


def test_default_name_button_in_french_r23(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: the button speaks French when PERFFLOAT_LANG=fr."""
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    texts.language.cache_clear()
    w, _ = window(root)
    assert w.rows["cpu"].default.cget("text") == texts.TEXTS["fr"]["default_name"]
    assert texts.TEXTS["fr"]["default_name"] == "Nom par défaut"


def shown(root: tk.Tk, s: settings.Settings) -> overlay.Overlay:
    """An overlay of `s` over this PC's metrics, one tick run."""
    o = overlay.Overlay(root, s, PC, History(3600), lambda: dict.fromkeys(LABELS, 7.0))
    root.update()
    return o


@pytest.mark.parametrize("mode", settings.MODES)
def test_renamed_gpu_shown_in_every_view_and_after_restart_r24(root: tk.Tk, mode: str) -> None:
    """R24: a GPU named "Jeu", saved and read back as at a restart, shows "Jeu" in full, compact
    and bar, and no longer its original name ("GPU 0 NVIDIA", or "GPU0" in gauges and the bar)."""
    s = settings.defaults(PC)
    gpu(s).name = "Jeu"
    s = settings.from_dict(settings.to_dict(s), PC)
    s.mode = mode
    o = shown(root, s)
    item_with_text(o.canvas, "Jeu")
    texts_shown = [
        o.canvas.itemcget(i, "text") for i in o.canvas.find_all() if o.canvas.type(i) == "text"
    ]
    assert not {"GPU 0 NVIDIA", "GPU0"} & set(texts_shown)


def test_colour_title_uses_the_custom_name_r24(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R24: the colour picker of the GPU named "Jeu" is titled "Colour of Jeu"."""
    titles: list[str] = []

    def pick(colour: str, parent: tk.Misc, title: str) -> tuple[None, None]:
        """Remember the title, then cancel."""
        titles.append(title)
        return None, None

    monkeypatch.setattr(settings_window.colorchooser, "askcolor", pick)
    w, _ = window(root, "Jeu")
    w.rows["gpu0"].colour.invoke()
    assert titles == ["Colour of Jeu"]


def test_long_name_keeps_bar_values_in_the_window_r24(root: tk.Tk) -> None:
    """R24: a 40-character GPU name in the bar: the window grows, every % and mean stays inside."""
    s = settings.defaults(PC)
    gpu(s).name = "W" * settings.NAME_MAX
    s.mode = "bar"
    o = shown(root, s)
    width = o.win.winfo_width()
    for entry in o.view.rows:
        for item in (entry.pct, entry.avg):
            assert o.canvas.bbox(item)[2] <= width
