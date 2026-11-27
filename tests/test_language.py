"""Tests for the language choice (R23, ADR 0005).

Purpose: prove the choice is saved and read back, "auto" follows Windows, a pick in the
settings window redraws the overlay and that window at once (R10, R14), and the failure
cases of S17, ISS-117 included.
"""

import json
import logging
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import app, dock, settings, store, texts
from perffloat.metrics import MetricInfo, detect
from perffloat.ui import overlay, settings_window
from test_overlay_dock import FakeDock, bar, fake, press, root, taskbar
from test_settings_window import fill

__all__ = ["fake", "root"]  # fixtures of test_overlay_dock.py

INFOS = [MetricInfo("cpu", "CPU", "cpu", ""), MetricInfo("ram", "RAM", "ram", "")]
LONG = "GPU 0 NVIDIA GeForce GTX 1070 Founders Edi."  # 43 characters
FRENCH_ID, ENGLISH_ID = 0x040C, 0x0409


@pytest.fixture(autouse=True)
def no_choice_left() -> Iterator[None]:
    """The choice lives in `texts` for the whole run: each test leaves it on "auto"."""
    yield
    texts.choose("auto")


def english_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """No forced language, on an English Windows."""
    monkeypatch.delenv("PERFFLOAT_LANG")
    monkeypatch.setattr(texts, "_ui_language_id", lambda: ENGLISH_ID)
    texts.language.cache_clear()


def canvas_texts(o: overlay.Overlay) -> list[str]:
    """Every text drawn on the overlay."""
    c = o.canvas
    return [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"]


def opened(root: tk.Tk, o: overlay.Overlay) -> settings_window.SettingsWindow:
    """The overlay's settings window, opened and shown."""
    o.open_settings()
    root.update()
    assert o.settings_window is not None
    return o.settings_window


def pick(root: tk.Tk, w: settings_window.SettingsWindow, choice: str) -> None:
    """Click the radio button of `choice` and let Tk run what it booked."""
    w.language_buttons[choice].invoke()
    root.update()


def test_language_saved_and_read_back_r14() -> None:
    """R14: "auto" by default; a chosen language is saved and read back."""
    s = settings.defaults(INFOS)
    assert s.language == "auto"
    s.language = "fr"
    assert settings.from_dict(settings.to_dict(s), INFOS).language == "fr"


def test_old_file_without_language_is_auto(caplog: pytest.LogCaptureFixture) -> None:
    """A file saved before S17 has no `language`: "auto", nothing logged."""
    d = settings.to_dict(settings.defaults(INFOS))
    del d["language"]
    with caplog.at_level(logging.WARNING):
        assert settings.from_dict(d, INFOS).language == "auto"
    assert caplog.messages == []


@pytest.mark.parametrize("bad", ["de", 3])
def test_bad_language_refused_and_logged(bad: object, caplog: pytest.LogCaptureFixture) -> None:
    """A stored language that is not offered: "auto", logged."""
    d = settings.to_dict(settings.defaults(INFOS)) | {"language": bad}
    with caplog.at_level(logging.WARNING):
        assert settings.from_dict(d, INFOS).language == "auto"
    assert caplog.messages == [f"settings: language is {bad!r}, using 'auto'"]


def test_auto_follows_windows_and_a_choice_wins_r23(monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: "auto" reads Windows, again after a change; "fr" and "en" win over Windows."""
    monkeypatch.delenv("PERFFLOAT_LANG")
    monkeypatch.setattr(texts, "_ui_language_id", lambda: FRENCH_ID)
    texts.choose("auto")
    assert texts.t("graph") == "Graphique"
    texts.choose("en")
    assert texts.t("graph") == "Graph"
    monkeypatch.setattr(texts, "_ui_language_id", lambda: ENGLISH_ID)
    texts.choose("fr")
    assert texts.t("graph") == "Graphique"
    texts.choose("auto")
    assert texts.t("graph") == "Graph"


def test_env_wins_over_the_choice() -> None:
    """PERFFLOAT_LANG (tests, captures) wins over the saved choice."""
    texts.choose("fr")  # conftest forces PERFFLOAT_LANG=en
    assert texts.language() == "en"


def test_start_uses_the_saved_language_r23(monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: a saved "fr" is in force before the first window on an English Windows."""
    english_windows(monkeypatch)
    d = settings.to_dict(settings.defaults(INFOS)) | {"language": "fr"}
    assert store.save_json("settings.json", d)
    o = app.build_window(lambda: {"cpu": 10.0, "ram": 50.0}, INFOS)
    try:
        o.root.update()
        assert any(text.startswith("moy.") for text in canvas_texts(o))
    finally:
        o.root.destroy()


def test_row_shows_the_saved_choice_r10(root: tk.Tk) -> None:
    """R10: three choices, the saved one ticked; "Français" and "English" never translated."""
    w = opened(root, bar(root, language="en"))
    assert w.language_var.get() == "en"
    shown = [w.language_buttons[c].cget("text") for c in settings.LANGUAGES]
    assert shown == ["Automatic (Windows)", "Français", "English"]
    french = texts.TEXTS["fr"]
    assert french["language_fr"] == "Français"
    assert french["language_en"] == "English"
    assert french["language_auto"] == "Automatique (Windows)"
    assert french["language"] == "Langue"


def test_pick_redraws_both_windows_and_saves_r10_r14_r23(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R10, R14, R23: French picked: overlay and settings window in French at once, the
    window at the same place, the file holds it and a reload gives it back."""
    english_windows(monkeypatch)
    o = bar(root, mode="full")
    file = store.JsonFile("settings.json")
    o.save = lambda: file.save(settings.to_dict(o.settings))  # type: ignore[assignment,return-value]
    old = opened(root, o)
    old.win.geometry("+230+140")
    root.update()
    assert any(text.startswith("avg ") for text in canvas_texts(o))
    pick(root, old, "fr")
    new = o.settings_window
    assert new is not None and new is not old
    assert not old.win.winfo_exists()
    assert new.win.title() == "PerfFloat - Paramètres"
    heads = {w.cget("text") for w in new.win.winfo_children() if isinstance(w, tk.Label)}
    assert {"Graphique", "Fenêtre", "Mesures", "Langue"} <= heads
    assert new.win.geometry().partition("+")[2] == "230+140"
    assert new.language_var.get() == "fr"
    assert any(text.startswith("moy. ") for text in canvas_texts(o))
    stored = json.loads((store.app_dir() / "settings.json").read_text(encoding="utf-8"))
    assert stored["language"] == "fr"
    assert settings.from_dict(stored, INFOS).language == "fr"


def test_same_choice_again_changes_nothing(root: tk.Tk) -> None:
    """The ticked choice clicked again: no save, the window stays."""
    o = bar(root)
    w = opened(root, o)
    saves = o.saves  # type: ignore[attr-defined]
    pick(root, w, "auto")
    assert o.settings_window is w and w.win.winfo_exists()
    assert o.saves == saves  # type: ignore[attr-defined]


def test_typed_field_taken_when_language_changes(root: tk.Tk) -> None:
    """A value typed and not confirmed is taken before the window is made again."""
    o = bar(root)
    w = opened(root, o)
    fill(w, w.entries["opacity"], "55")
    pick(root, w, "fr")
    assert o.settings.opacity == 0.55
    assert o.settings_window is not w and o.settings_window is not None
    assert o.settings_window.entries["opacity"].get() == "55"


def test_docked_bar_that_no_longer_fits_floats(
    root: tk.Tk,
    fake: type[FakeDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R8: the taskbar has no room for the redrawn bar: it floats, saved as not docked."""
    o = bar(root)
    press(root, o, "dock")
    assert o.docking.docked
    w = opened(root, o)
    monkeypatch.setattr(dock, "find_taskbar", lambda: taskbar(room=10, high=5))
    saves = o.saves  # type: ignore[attr-defined]
    with caplog.at_level(logging.WARNING):
        pick(root, w, "fr")
    assert not o.docking.docked and not o.settings.docked
    assert o.saves > saves  # type: ignore[attr-defined]
    assert "the bar floats" in caplog.text


def test_long_name_with_end_deleted_keeps_40_iss117(
    root: tk.Tk, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-117: the first 42 characters of a 43-character original: the first 40 are kept."""
    infos = detect(["C:"], [("0x0_0x1", "NVIDIA")])
    s = settings.defaults(infos)
    gpu = next(m for m in s.metrics if m.id == "gpu0")
    w = settings_window.SettingsWindow(root, s, {"gpu0": LONG}, 1.0, lambda: None)
    root.update()
    entry = w.rows["gpu0"].name
    fill(w, entry, LONG[:42])
    with caplog.at_level(logging.WARNING):
        entry.event_generate("<Return>")
        root.update()
    assert gpu.name == LONG[:40].strip()
    assert entry.get() == gpu.name
    assert caplog.messages == []
