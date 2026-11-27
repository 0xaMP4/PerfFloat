"""Tests for start-up and shut-down in perffloat.app.

Purpose: prove the overlay is built from the saved settings and history (wall clock, ISS-023),
a settings change is saved (R10) but never over an unreadable file (ISS-034), place, mode and
pin come back after reopening (R14), the --log-samples line, the start-up wiring (DPI
awareness before the first window), logging to a file, and the error box when start-up fails (R23).
"""

import json
import logging
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace, TracebackType

import pytest

from perffloat import app, winutil
from perffloat.metrics import MetricInfo
from perffloat.ui.overlay import Overlay
from test_overlay import click
from test_overlay_state import drag
from test_settings_window import type_in

INFOS = [MetricInfo("cpu", "CPU", "cpu", ""), MetricInfo("ram", "RAM", "ram", "")]


def stored(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, files: dict[str, object]) -> None:
    """Make the store hold only `files` (name -> data); any other file is missing. The folder is
    the test's own, so no save ever reaches the owner's real files (ISS-070)."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(app.store, "load_json", files.get)


def test_stored_files_live_in_tmp_iss070(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """ISS-070: with `stored`, the store's folder is inside the test's own folder."""
    stored(monkeypatch, tmp_path, {})
    assert app.store.app_dir().is_relative_to(tmp_path)


def test_build_window_shows_live_overlay_on_top_r1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """R1: the overlay over a hidden root is shown on top and shows the first sample."""
    stored(monkeypatch, tmp_path, {})
    o = app.build_window(lambda: {"cpu": 5.0, "ram": 40.0}, INFOS)
    try:
        o.root.update()
        assert o.root.state() == "withdrawn"
        assert o.win.title() == "PerfFloat"
        assert winutil.is_topmost(o.frame())
        assert o.canvas.itemcget(o.view.rows[0].pct, "text") == "5 %"
    finally:
        o.root.destroy()


def test_build_window_uses_saved_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The settings saved in settings.json are the ones the overlay uses."""
    stored(monkeypatch, tmp_path, {"settings.json": {"width": 300, "x_range_s": 120}})
    o = app.build_window(lambda: {}, INFOS)
    try:
        assert (o.settings.width, o.settings.x_range_s) == (300, 120)
        assert o.history.keep == 300  # the longer of the x range and the 5 min mean window
    finally:
        o.root.destroy()


def test_saved_history_ten_seconds_old_is_kept_iss023(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """ISS-023: history is reloaded at wall-clock time, so a point 10 s old is still there."""
    then = time.time() - 10
    stored(monkeypatch, tmp_path, {"history.json": {"series": {"cpu": [[then, 42.0]]}}})
    o = app.build_window(lambda: {}, INFOS)
    try:
        assert o.history.series("cpu", 0)[0] == (then, 42.0)
    finally:
        o.root.destroy()


def form(o: Overlay) -> dict[str, str]:
    """Open the settings window and return what its fields show."""
    o.open_settings()
    assert o.settings_window is not None
    return {key: entry.get() for key, entry in o.settings_window.entries.items()}


def test_change_saved_and_shown_again_after_reopening_r10(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """R10: a change in the settings window is saved at once; after closing and reopening,
    settings.json and the form show the same values."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    o = app.build_window(lambda: {}, INFOS)
    try:
        form(o)
        assert o.settings_window is not None
        type_in(o.settings_window, "interval_ms", "250")
        type_in(o.settings_window, "opacity", "60")
        shown = form(o)
    finally:
        o.root.destroy()
    saved = json.loads((tmp_path / "PerfFloat" / "settings.json").read_text("utf-8"))
    assert (saved["interval_ms"], saved["opacity"]) == (250, 0.6)
    o = app.build_window(lambda: {}, INFOS)
    try:
        assert form(o) == shown
        assert (shown["interval_ms"], shown["opacity"]) == ("250", "60")
    finally:
        o.root.destroy()


def test_place_mode_and_pin_back_after_reopening_r14(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """R14: moved, switched to compact and unpinned, then closed: the reopened overlay is at the
    same place, in compact mode, not on top."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    o = app.build_window(lambda: {}, INFOS)
    try:
        o.root.update()
        drag(o, 40, 10)
        click(o, o.buttons["mode"][1])
        o.root.update()
        click(o, o.buttons["pin"][1])
        place = (o.win.winfo_x(), o.win.winfo_y())
        o.close()
    finally:
        o.root.destroy()
    o = app.build_window(lambda: {}, INFOS)
    try:
        o.root.update()
        assert (o.win.winfo_x(), o.win.winfo_y()) == place
        assert (o.settings.mode, o.settings.on_top) == ("compact", False)
        assert not winutil.is_topmost(o.frame())
    finally:
        o.root.destroy()


def test_unreadable_settings_file_not_saved_over_on_change_iss034(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-034: settings.json there but unreadable at start (here a folder): a change still
    applies, the file is left as it is, logged."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = tmp_path / "PerfFloat" / "settings.json"
    path.mkdir(parents=True)
    o = app.build_window(lambda: {}, INFOS)
    try:
        form(o)
        assert o.settings_window is not None
        with caplog.at_level(logging.WARNING, logger="perffloat.store"):
            type_in(o.settings_window, "interval_ms", "250")
        assert o.settings.interval_ms == 250
    finally:
        o.root.destroy()
    assert path.is_dir()
    assert (
        "store: settings.json not saved: it could not be read at start, it is left as it is"
        in caplog.messages
    )


def test_save_refused_on_mode_and_close_app_goes_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Plan S11a failure case: settings.json unreadable at start (here a folder): switching the
    mode and closing still work, the file is left as it is, each refused save logged."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = tmp_path / "PerfFloat" / "settings.json"
    path.mkdir(parents=True)
    o = app.build_window(lambda: {}, INFOS)
    o.root.update()
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        click(o, o.buttons["mode"][1])
        o.root.update()
        o.close()
        o.root.update()  # runs the booked destroy
    assert o.settings.mode == "compact"
    with pytest.raises(tk.TclError):
        o.root.winfo_exists()
    assert path.is_dir()
    refused = "store: settings.json not saved: it could not be read at start, it is left as it is"
    assert caplog.messages.count(refused) == 2  # the mode save and the close save


def test_logged_sample_one_rounded_line_per_reading(caplog: pytest.LogCaptureFixture) -> None:
    """With --log-samples each reading is logged rounded, n/a kept as None, and passed on."""
    reading = {"cpu": 12.4, "gpu0": None, "disk_C": 99.6}
    with caplog.at_level(logging.INFO, logger="perffloat.app"):
        assert app.logged(lambda: reading)() == reading
    assert caplog.messages == ["sample {'cpu': 12, 'gpu0': None, 'disk_C': 100}"]


class FakeReader:
    """A CounterReader that always reads CPU 12 % and RAM 60 %."""

    def __enter__(self) -> "FakeReader":
        """Open nothing."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close nothing."""

    def read(self) -> SimpleNamespace:
        """One raw reading."""
        return SimpleNamespace(cpu=12.0, gpu_engines={}, disk_idle={}, ram=(100.0, 40.0))


def test_main_shows_overlay_after_dpi_awareness(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """main makes the process DPI aware before any window, then shows the live overlay."""
    stored(monkeypatch, tmp_path, {})
    monkeypatch.setattr(app, "log_path", lambda: tmp_path / "perffloat.log")
    monkeypatch.setattr(app, "setup_logging", lambda _: None)
    monkeypatch.setattr(app.counters, "CounterReader", FakeReader)
    monkeypatch.setattr(app.counters, "list_drives", lambda: [])
    monkeypatch.setattr(app.counters, "list_gpus", lambda: [])
    roots_at_dpi_call: list[object] = []
    monkeypatch.setattr(
        app.winutil,
        "enable_dpi_awareness",
        lambda: roots_at_dpi_call.append(getattr(tk, "_default_root", None)) or True,
    )
    shown: list[str] = []

    def one_loop(self: tk.Misc) -> None:
        """Stand-in for mainloop: run the first tick, read the screen, close."""
        self.update()
        (win,) = [w for w in self.winfo_children() if isinstance(w, tk.Toplevel)]
        (canvas,) = win.winfo_children()
        assert isinstance(canvas, tk.Canvas)
        shown.append(win.title())
        shown.extend(
            str(canvas.itemcget(i, "text")) for i in canvas.find_all() if canvas.type(i) == "text"
        )
        self.destroy()

    monkeypatch.setattr(tk.Misc, "mainloop", one_loop)
    with caplog.at_level(logging.INFO, logger="perffloat.app"):
        app.main([])
    assert roots_at_dpi_call == [None]
    assert shown[0] == "PerfFloat"
    assert {"CPU", "12 %", "RAM", "60 %"} <= set(shown)
    assert caplog.messages[-1] == "PerfFloat stop"


def test_main_log_samples_logs_each_reading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-042: `main(["--log-samples"])` logs the shown reading, rounded (Task Manager check)."""
    stored(monkeypatch, tmp_path, {})
    monkeypatch.setattr(app, "log_path", lambda: tmp_path / "perffloat.log")
    monkeypatch.setattr(app, "setup_logging", lambda _: None)
    monkeypatch.setattr(app.counters, "CounterReader", FakeReader)
    monkeypatch.setattr(app.counters, "list_drives", lambda: [])
    monkeypatch.setattr(app.counters, "list_gpus", lambda: [])
    monkeypatch.setattr(app.winutil, "enable_dpi_awareness", lambda: True)
    monkeypatch.setattr(tk.Misc, "mainloop", lambda self: (self.update(), self.destroy()))
    with caplog.at_level(logging.INFO, logger="perffloat.app"):
        app.main(["--log-samples"])
    assert "sample {'cpu': 12, 'ram': 60}" in caplog.messages


def test_setup_logging_creates_missing_folder(tmp_path: Path) -> None:
    """A missing log folder is created and the line reaches the file."""
    log_path = tmp_path / "missing" / "perffloat.log"
    handler = app.setup_logging(log_path)
    try:
        logging.getLogger("perffloat.test").info("start line")
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
    assert "start line" in log_path.read_text(encoding="utf-8")


def test_main_start_error_logged_and_shown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An error at start (here while listing the drives): logged, shown in a box, then raised."""

    def no_pdh() -> None:
        """Fail at start with an OSError (PDH alone no longer stops the program, ISS-047)."""
        raise OSError("PdhOpenQueryW failed")

    shown: list[tuple[str, str]] = []
    path = tmp_path / "perffloat.log"
    monkeypatch.setattr(app, "log_path", lambda: path)
    monkeypatch.setattr(app, "setup_logging", lambda _: None)
    monkeypatch.setattr(app.counters, "CounterReader", FakeReader)
    monkeypatch.setattr(app.counters, "list_drives", no_pdh)  # no counters is no stop (ISS-047)
    monkeypatch.setattr(app.messagebox, "showerror", lambda *a: shown.append(a))
    with caplog.at_level(logging.ERROR, logger="perffloat.app"), pytest.raises(OSError):
        app.main(["--log-samples"])
    assert caplog.messages == ["PerfFloat stopped on an error"]
    assert shown == [("PerfFloat", f"PerfFloat stopped on an error.\nDetails: {path}")]


def test_main_without_log_folder_still_shows_error_box(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The log folder cannot be made (a file in its place): logged, start goes on, box shown."""

    def no_pdh() -> None:
        """Fail at start with an OSError (PDH alone no longer stops the program, ISS-047)."""
        raise OSError("PdhOpenQueryW failed")

    blocker = tmp_path / "PerfFloat"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    path = blocker / "perffloat.log"
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(app, "log_path", lambda: path)
    monkeypatch.setattr(app.counters, "CounterReader", FakeReader)
    monkeypatch.setattr(app.counters, "list_drives", no_pdh)  # no counters is no stop (ISS-047)
    monkeypatch.setattr(app.messagebox, "showerror", lambda *a: shown.append(a))
    with caplog.at_level(logging.WARNING, logger="perffloat.app"), pytest.raises(OSError):
        app.main(["--log-samples"])
    assert len(caplog.messages) == 2
    assert caplog.messages[0].startswith(f"no log file, going on without it: {path} (")
    assert caplog.messages[1] == "PerfFloat stopped on an error"
    # ISS-031: no log file, so no path: the box gives the error itself and says there is no file.
    assert shown == [
        (
            "PerfFloat",
            "PerfFloat stopped on an error.\nNo log file could be written.\n"
            "Error: OSError: PdhOpenQueryW failed",
        )
    ]


def failing_start(monkeypatch: pytest.MonkeyPatch, path: Path, log_works: bool) -> list[tuple]:
    """Make the start fail; return the list the error box texts are collected in."""

    def no_pdh() -> None:
        """Fail at start with an OSError (PDH alone no longer stops the program, ISS-047)."""
        raise OSError("PdhOpenQueryW failed")

    shown: list[tuple] = []
    monkeypatch.setattr(app, "log_path", lambda: path)
    if log_works:
        monkeypatch.setattr(app, "setup_logging", lambda _: None)
    monkeypatch.setattr(app.counters, "CounterReader", FakeReader)
    monkeypatch.setattr(app.counters, "list_drives", no_pdh)  # no counters is no stop (ISS-047)
    monkeypatch.setattr(app.messagebox, "showerror", lambda *a: shown.append(a))
    return shown


def test_error_box_in_french_r23(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """R23: with PERFFLOAT_LANG=fr the error box is in French and still gives the log path."""
    path = tmp_path / "perffloat.log"
    shown = failing_start(monkeypatch, path, log_works=True)
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    with pytest.raises(OSError):
        app.main(["--log-samples"])
    assert shown == [("PerfFloat", f"PerfFloat s'est arrêté sur une erreur.\nDétails : {path}")]


def test_error_box_without_log_file_in_french(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No log file and French: the box says so and gives the error, not a path."""
    blocker = tmp_path / "PerfFloat"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    shown = failing_start(monkeypatch, blocker / "perffloat.log", log_works=False)
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    with pytest.raises(OSError):
        app.main(["--log-samples"])
    assert shown == [
        (
            "PerfFloat",
            "PerfFloat s'est arrêté sur une erreur.\nAucun fichier journal n'a pu être écrit.\n"
            "Erreur : OSError: PdhOpenQueryW failed",
        )
    ]


def test_options_log_samples_and_unknown_arguments(caplog: pytest.LogCaptureFixture) -> None:
    """--log-samples is read; an unknown argument is logged and ignored, not a crash."""
    assert app.options(["--log-samples"]).log_samples
    with caplog.at_level(logging.WARNING, logger="perffloat.app"):
        assert not app.options(["--bogus"]).log_samples
    assert caplog.messages == ["unknown arguments ignored: ['--bogus']"]
