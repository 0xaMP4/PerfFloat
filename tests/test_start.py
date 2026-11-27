"""End-to-end start tests of perffloat.app.main (S15a).

Purpose: prove every start-up failure of the brief opens the program with defaults or shows a
message, always with a log line: damaged settings or history file (R17), a missing PerfFloat
folder, a Tk that cannot start (ISS-020), a bad command line (ISS-015), no performance counters
(ISS-047); and that a first start opens top-right (ISS-061). The real store, log file and
window are used; only the counters and the main loop are stand-ins, and %LOCALAPPDATA% is the
test's own folder.
"""

import dataclasses
import logging
import tkinter as tk
from pathlib import Path

import pytest

from perffloat import app, metrics, settings, winutil
from perffloat.ui.overlay import Overlay
from test_app import FakeReader
from test_tk_start import ERROR, fake_start


def fake_pc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """%LOCALAPPDATA% in `tmp_path`, fake counters (CPU 12 %, RAM 60 %), one tick of main loop."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(app.counters, "CounterReader", FakeReader)
    monkeypatch.setattr(app.counters, "list_drives", lambda: [])
    monkeypatch.setattr(app.counters, "list_gpus", lambda: [])
    monkeypatch.setattr(app.winutil, "enable_dpi_awareness", lambda: True)
    monkeypatch.setattr(tk.Misc, "mainloop", lambda self: (self.update(), self.destroy()))


def run_main(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, argv: list[str]) -> Overlay:
    """Run `app.main(argv)` on `fake_pc` with the real log file; the overlay it built."""
    fake_pc(monkeypatch, tmp_path)
    built: list[Overlay] = []
    real_build = app.build_window
    monkeypatch.setattr(app, "build_window", lambda *a: built.append(real_build(*a)) or built[-1])
    handlers: list[logging.Handler] = []
    real_setup = app.setup_logging
    monkeypatch.setattr(app, "setup_logging", lambda p: handlers.append(real_setup(p)) or None)
    try:
        app.main(argv)
    finally:
        for handler in handlers:  # the real log file: let go of it, as the program does at exit
            logging.getLogger().removeHandler(handler)
            handler.close()
    (overlay,) = built
    return overlay


def defaults() -> settings.Settings:
    """The settings of a first start on this test's fake PC."""
    return settings.from_dict({}, metrics.detect([], []))


def same_but_place(a: settings.Settings, b: settings.Settings) -> bool:
    """`a` equals `b` apart from the window's place (a first start picks its own)."""
    return dataclasses.replace(a, x=b.x, y=b.y) == b


def test_main_damaged_settings_starts_with_defaults_r17(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R17: settings.json is not JSON: the program starts with defaults, keeps the file as
    settings.json.bad, logs it, and stops normally."""
    folder = tmp_path / "PerfFloat"
    folder.mkdir()
    (folder / "settings.json").write_text("{broken", encoding="utf-8")
    with caplog.at_level(logging.INFO):
        o = run_main(monkeypatch, tmp_path, [])
    assert same_but_place(o.settings, defaults())
    assert (folder / "settings.json.bad").read_text(encoding="utf-8") == "{broken"
    assert "store: settings.json damaged, kept as settings.json.bad" in caplog.messages
    assert caplog.messages[-1] == "PerfFloat stop"


def test_main_damaged_history_starts_empty_r17(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R17: history.json is not JSON: the graphs start empty, the file is kept as
    history.json.bad, logged, and the program stops normally."""
    folder = tmp_path / "PerfFloat"
    folder.mkdir()
    (folder / "history.json").write_text("\x00\x00", encoding="utf-8")
    with caplog.at_level(logging.INFO):
        o = run_main(monkeypatch, tmp_path, [])
    assert all(v == 12.0 for _, v in o.history.series("cpu", 0))  # only this run's reading
    assert (folder / "history.json.bad").read_text(encoding="utf-8") == "\x00\x00"
    assert "store: history.json damaged, kept as history.json.bad" in caplog.messages
    assert caplog.messages[-1] == "PerfFloat stop"


def test_main_history_with_wrong_content_set_aside_r17(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R17: history.json is JSON but not a history: the graphs start empty, the file is kept as
    history.json.bad, logged."""
    folder = tmp_path / "PerfFloat"
    folder.mkdir()
    (folder / "history.json").write_text('{"series": "nonsense"}', encoding="utf-8")
    with caplog.at_level(logging.INFO):
        o = run_main(monkeypatch, tmp_path, [])
    assert all(v == 12.0 for _, v in o.history.series("cpu", 0))  # only this run's reading
    assert (folder / "history.json.bad").read_text(encoding="utf-8") == '{"series": "nonsense"}'
    assert "store: history.json damaged, kept as history.json.bad" in caplog.messages
    assert caplog.messages[-1] == "PerfFloat stop"


def test_main_without_app_folder_makes_it_r17(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R17: no %LOCALAPPDATA%\\PerfFloat folder (first start): it is made, the log file is
    written in it, the program starts with defaults and stops normally."""
    folder = tmp_path / "PerfFloat"
    with caplog.at_level(logging.INFO):
        o = run_main(monkeypatch, tmp_path, [])
    assert same_but_place(o.settings, defaults())
    log_text = (folder / "perffloat.log").read_text(encoding="utf-8")
    assert "PerfFloat start" in log_text
    assert "PerfFloat stop" in log_text
    assert caplog.messages[-1] == "PerfFloat stop"


@pytest.fixture
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pause between Tk tries is not what is tested."""
    monkeypatch.setattr(app, "TK_PAUSE_S", 0)


def test_tk_root_tried_again_after_one_failure_iss020(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, no_pause: None
) -> None:
    """ISS-020: the program's Tk start fails once on a Tcl file: tried again, logged once."""
    start, calls = fake_start(failures=1)
    monkeypatch.setattr(tk, "Tk", start)
    with caplog.at_level(logging.WARNING, logger="perffloat.app"):
        app.tk_root()
    assert calls == [2]
    assert caplog.messages == [f"Tk start failed (try 1 of 3), trying again: {ERROR}"]


def test_tk_root_gives_up_after_three_tries_iss020(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, no_pause: None
) -> None:
    """ISS-020: a Tk start that never works raises the Tcl error after three logged tries."""
    start, calls = fake_start(failures=99)
    monkeypatch.setattr(tk, "Tk", start)
    with caplog.at_level(logging.WARNING, logger="perffloat.app"):
        with pytest.raises(tk.TclError, match="no such file"):
            app.tk_root()
    assert calls == [3]
    assert caplog.messages == [
        f"Tk start failed (try 1 of 3), trying again: {ERROR}",
        f"Tk start failed (try 2 of 3), trying again: {ERROR}",
        f"Tk start failed (try 3 of 3), giving up: {ERROR}",
    ]


def test_error_box_falls_back_to_windows_box_iss020(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    no_pause: None,
) -> None:
    """ISS-020: Tk never starts, so its error box cannot open either: main logs it and shows
    Windows' own box with the same text, then raises."""
    fake_pc(monkeypatch, tmp_path)
    monkeypatch.setattr(app, "setup_logging", lambda _: None)
    start, calls = fake_start(failures=99)
    monkeypatch.setattr(tk, "Tk", start)  # also the hidden root Tk's error box would need
    # A failed temporary root leaves tkinter refusing default roots: put it back after the test.
    monkeypatch.setattr(tk, "_support_default_root", tk._support_default_root)
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(app.winutil, "message_box", lambda *a: shown.append(a))
    with caplog.at_level(logging.WARNING, logger="perffloat.app"):
        with pytest.raises(tk.TclError, match="no such file"):
            app.main([])
    assert calls == [4]  # three program tries, one for the error box
    assert caplog.messages[3] == "PerfFloat stopped on an error"
    assert caplog.messages[4] == f"error box could not open with Tk, using the Windows one: {ERROR}"
    path = tmp_path / "PerfFloat" / "perffloat.log"
    assert shown == [("PerfFloat", f"PerfFloat stopped on an error.\nDetails: {path}")]


@pytest.mark.parametrize("argv", [["--log-samples=1"], ["-h"]])
def test_options_malformed_logged_and_ignored_iss015(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    argv: list[str],
) -> None:
    """ISS-015: a command line argparse would quit on (`--log-samples=1`, `-h`) is logged and
    ignored: the program starts without sample logging and stops normally."""
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, tmp_path, argv)
    told = {
        "--log-samples=1": "command line not understood, ignored: ['--log-samples=1']",
        "-h": "unknown arguments ignored: ['-h']",
    }
    assert told[argv[0]] in caplog.messages
    assert not [m for m in caplog.messages if m.startswith("sample ")]
    assert caplog.messages[-1] == "PerfFloat stop"


def main_screen(o: Overlay) -> tuple[int, int, int, int]:
    """The main screen's rectangle, as the overlay places itself on it."""
    return (winutil.screens() or [(0, 0, o.win.winfo_screenwidth(), o.win.winfo_screenheight())])[0]


def test_first_start_opens_top_right_iss061(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """ISS-061: no settings.json: the overlay's right edge is on the main screen's right edge, its
    top on the screen's top (BRIEF success scenario), and that place is kept in the settings."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    o = app.build_window(lambda: {}, metrics.detect([], []))
    try:
        o.root.update()
        _, top, right, _ = main_screen(o)
        assert (o.win.winfo_x() + o.win.winfo_width(), o.win.winfo_y()) == (right, top)
        assert (o.settings.x, o.settings.y) == (o.win.winfo_x(), o.win.winfo_y())
    finally:
        o.root.destroy()


def test_damaged_settings_also_open_top_right_iss061(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """ISS-061: settings.json damaged: defaults, so the first-start place, top-right."""
    folder = tmp_path / "PerfFloat"
    folder.mkdir()
    (folder / "settings.json").write_text("{broken", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    o = app.build_window(lambda: {}, metrics.detect([], []))
    try:
        o.root.update()
        _, top, right, _ = main_screen(o)
        assert (o.win.winfo_x() + o.win.winfo_width(), o.win.winfo_y()) == (right, top)
    finally:
        o.root.destroy()


def test_main_without_counters_shows_ram_iss047(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-047 (owner's choice B): PDH cannot open: the overlay still opens, CPU shows n/a, RAM
    is read, logged once, and the program stops normally."""

    def no_pdh() -> None:
        """Fail like CounterReader does when PDH cannot open."""
        raise OSError("PdhOpenQueryW failed")

    fake_pc(monkeypatch, tmp_path)
    monkeypatch.setattr(app, "setup_logging", lambda _: None)
    monkeypatch.setattr(app.counters, "CounterReader", no_pdh)
    monkeypatch.setattr(app.counters, "read_ram", lambda: (100, 40))
    shown: list[str] = []

    def two_ticks(self: tk.Misc) -> None:
        """Stand-in for mainloop: run two ticks (the first reading is n/a anyway), read, close."""
        o = built[0]
        o.root.update()
        o.tick()
        shown.extend(
            str(o.canvas.itemcget(i, "text"))
            for i in o.canvas.find_all()
            if o.canvas.type(i) == "text"
        )
        self.destroy()

    built: list[Overlay] = []
    real_build = app.build_window
    monkeypatch.setattr(app, "build_window", lambda *a: built.append(real_build(*a)) or built[-1])
    monkeypatch.setattr(tk.Misc, "mainloop", two_ticks)
    with caplog.at_level(logging.INFO, logger="perffloat.app"):
        app.main([])
    assert {"CPU", "n/a", "RAM", "60 %"} <= set(shown)
    warned = "performance counters could not open, only RAM is read: PdhOpenQueryW failed"
    assert caplog.messages.count(warned) == 1
    assert caplog.messages[-1] == "PerfFloat stop"


def test_second_copy_closes_iss069(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-069, owner A: a copy already runs for this folder (it holds the lock): a second
    start logs it and closes at once, no window, its files untouched."""
    fake_pc(monkeypatch, tmp_path)
    monkeypatch.setattr(app, "build_window", lambda *a: pytest.fail("a window was built"))
    held = winutil.first_copy(app.copy_lock_name())
    assert held
    try:
        with caplog.at_level(logging.INFO):
            app.main([])
    finally:
        winutil.release(held)
    assert caplog.messages[-1] == "PerfFloat already runs for these files: this copy closes"
    assert not (tmp_path / "PerfFloat" / "settings.json").exists()


def test_lock_refused_program_runs_iss069(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-069: Windows refuses the one-copy lock: logged, the program runs anyway."""
    monkeypatch.setattr(winutil.kernel32, "CreateMutexW", lambda *a: 0)
    with caplog.at_level(logging.WARNING, logger="perffloat.winutil"):
        overlay = run_main(monkeypatch, tmp_path, [])
    assert overlay.settings.mode == "full"
    assert any(m.startswith("winutil: one-copy lock refused (error ") for m in caplog.messages)


def test_lock_given_back_at_end_iss069(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """ISS-069: the lock is given back when the program ends: a later start in the same
    folder opens its window."""
    run_main(monkeypatch, tmp_path, [])
    built: list[Overlay] = []
    first = app.build_window
    monkeypatch.setattr(app, "build_window", lambda *a: built.append(first(*a)) or built[-1])

    def no_log(path: Path) -> None:
        """No log file for the second start (run_main has let go of the first one)."""
        raise OSError("no log")

    monkeypatch.setattr(app, "setup_logging", no_log)
    app.main([])
    assert len(built) == 1
