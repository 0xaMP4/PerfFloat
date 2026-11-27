"""Tests for the saved history across a restart (S11b).

Purpose: prove the history is loaded at start and saved every minute and on close with the time
taken logged (R15, ISS-025), a rejected file is kept as `.bad` (R17, ISS-033) and an unreadable
one never saved over, its refusal logged once (ISS-034, ISS-055), and that closing saves and
destroys once and keeps a field typed in the settings window (ISS-063).
"""

import json
import logging
import os
import re
import threading
import time
import tkinter as tk
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from perffloat import app, store
from perffloat.metrics import MetricInfo
from perffloat.ui.overlay import Overlay
from test_overlay import click
from test_settings_window import fill

INFOS = [MetricInfo("cpu", "CPU", "cpu", ""), MetricInfo("ram", "RAM", "ram", "")]
REFUSED = "store: history.json not saved: it could not be read at start, it is left as it is"


@pytest.fixture
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """LOCALAPPDATA points to a temp folder; the PerfFloat folder inside it (not created)."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    yield tmp_path / "PerfFloat"


def start() -> Overlay:
    """The app's overlay, reading CPU 10 % and RAM 50 %, shown."""
    o = app.build_window(lambda: {"cpu": 10.0, "ram": 50.0}, INFOS)
    o.root.update()
    return o


def gone(root: tk.Tk) -> bool:
    """Whether the root was destroyed."""
    try:
        root.winfo_exists()
    except tk.TclError:
        return True
    return False


def end(o: Overlay) -> None:
    """Destroy the root unless the test already closed it, then wait for a history write still
    running: its log line must not reach the next test (ISS-116)."""
    if not gone(o.root):
        o.root.destroy()
    for thread in threading.enumerate():
        if thread.name == "history":
            thread.join()


def first_run(points: list[float]) -> None:
    """Run once with CPU 30 % at the times `points`, then close."""
    o = app.build_window(lambda: {"cpu": 10.0, "ram": 50.0}, INFOS)  # first tick comes after
    for p in points:
        o.history.add(p, {"cpu": 30.0})
    o.close()
    o.root.update()
    assert gone(o.root)


def until(o: Overlay, done: Callable[[], object], seconds: float = 3.0) -> None:
    """Run Tk until `done()` is true; fail after `seconds`."""
    stop = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < stop, "timed out"
        o.root.update()
        time.sleep(0.01)


def lines_shown(o: Overlay) -> int:
    """How many lines the first graph shows."""
    c, row = o.canvas, o.view.rows[0]
    return sum(c.itemcget(line, "state") != "hidden" for _, line in row.lines)


def test_close_saves_history_time_logged_r15(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R15, ISS-025: closing writes the points to history.json and logs the time taken."""
    now = time.time()
    with caplog.at_level(logging.INFO, logger="perffloat.app"):
        first_run([now - 3, now - 2, now - 1])
    saved = json.loads((folder / "history.json").read_text("utf-8"))
    assert saved["series"]["cpu"][:3] == [[now - 3, 30.0], [now - 2, 30.0], [now - 1, 30.0]]
    assert any(re.fullmatch(r"history saved in \d+ ms", m) for m in caplog.messages)


def test_reopen_shows_gap_then_old_points_r15(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R15: after closing and reopening, the old points are back, then a gap, and the graph
    draws them; the load time is logged."""
    now = time.time()
    first_run([now - 30 + i for i in range(29)])
    with caplog.at_level(logging.INFO, logger="perffloat.app"):
        o = start()
    try:
        points = o.history.series("cpu", 0)
        assert points[:29] == [(now - 30 + i, 30.0) for i in range(29)]
        assert points[29][1] is None and points[29][0] >= now  # the gap of the time off
        assert lines_shown(o) == 1
        assert any(re.fullmatch(r"history loaded in \d+ ms", m) for m in caplog.messages)
    finally:
        end(o)


def test_interval_lowered_after_restart_old_points_drawn_iss036(folder: Path) -> None:
    """ISS-036: points saved at one reading a second, reopened at 250 ms: still drawn."""
    now = time.time()
    first_run([now - 30 + i for i in range(29)])
    settings_json = json.loads((folder / "settings.json").read_text("utf-8"))
    settings_json["interval_ms"] = 250
    (folder / "settings.json").write_text(json.dumps(settings_json), "utf-8")
    o = start()
    try:
        assert o.settings.interval_ms == 250
        assert lines_shown(o) == 1
    finally:
        end(o)


def test_history_saved_every_minute_r15(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R15, plan failure case: the timed save puts the points on disk without a clean exit,
    and the next one is booked again."""
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 50)
    path = folder / "history.json"
    o = start()
    try:
        until(o, path.exists)
        assert json.loads(path.read_text("utf-8"))["series"]["cpu"][0][1] == 10.0
        path.unlink()
        until(o, path.exists)  # booked again
    finally:
        end(o)


def test_rejected_history_kept_as_bad_r17_iss033(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R17, ISS-033: a history.json that is JSON but not a history is kept as history.json.bad;
    the graphs start empty and closing writes a new history.json."""
    folder.mkdir()
    (folder / "history.json").write_text('{"series": 5}', "utf-8")
    with caplog.at_level(logging.WARNING):
        o = start()
    assert (folder / "history.json.bad").read_text("utf-8") == '{"series": 5}'
    assert not (folder / "history.json").exists()
    assert "history: damaged data, starting empty (no series)" in caplog.messages
    assert "store: history.json damaged, kept as history.json.bad" in caplog.messages
    o.close()
    o.root.update()
    assert "cpu" in json.loads((folder / "history.json").read_text("utf-8"))["series"]


def test_rejected_history_not_renamed_not_saved_over_iss034(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-034: a rejected history.json that cannot be renamed (history.json.bad is a folder
    with a file in it) is logged and left as it is at close."""
    (folder / "history.json.bad").mkdir(parents=True)
    (folder / "history.json.bad" / "x").write_text("x", "utf-8")
    (folder / "history.json").write_text('{"series": 5}', "utf-8")
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        o = start()
        o.close()
        o.root.update()
    assert gone(o.root)
    assert (folder / "history.json").read_text("utf-8") == '{"series": 5}'
    assert any(
        m.startswith("store: history.json damaged, could not keep it as history.json.bad: ")
        for m in caplog.messages
    )
    assert caplog.messages.count(REFUSED) == 1


def test_unreadable_history_refused_once_per_run_iss055(
    folder: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-055: history.json unreadable at start (a folder): the app runs, the timed saves and
    the close save are refused, one "not saved" line for the whole run."""
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 20)
    (folder / "history.json").mkdir(parents=True)
    tried: list[str] = []
    real = store.JsonFile.save

    def save(self: store.JsonFile, data: object) -> bool:
        """The real save, counted."""
        tried.append(self.name)
        return real(self, data)

    monkeypatch.setattr(store.JsonFile, "save", save)
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        o = start()
        until(o, lambda: tried.count("history.json") >= 3)
        o.close()
        o.root.update()
    assert gone(o.root)
    assert (folder / "history.json").is_dir()
    assert caplog.messages.count(REFUSED) == 1


def test_history_write_error_logged_program_goes_on(
    folder: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Plan failure case: the timed history write fails (history.json became a folder after
    start): logged, no "saved in" line, the overlay still ticks."""
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 50)
    o = start()
    try:
        (folder / "history.json").unlink(missing_ok=True)  # a timed save may have run already
        (folder / "history.json").mkdir(parents=True)
        with caplog.at_level(logging.INFO):
            until(o, lambda: any("history.json not saved" in m for m in caplog.messages))
            ticks = len(o.history.series("cpu", 0))
            until(o, lambda: len(o.history.series("cpu", 0)) > ticks)
        assert any(m.startswith("store: history.json not saved: ") for m in caplog.messages)
        assert not any(m.startswith("history saved in") for m in caplog.messages)
    finally:
        end(o)


def test_close_twice_saves_and_destroys_once_iss063(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-063: Alt+F4 and the close button before Tk is idle: one save of each, one destroy,
    no error."""
    o = start()
    calls: list[str] = []
    o.save = lambda: calls.append("settings")
    o.save_history = lambda: calls.append("history")
    with caplog.at_level(logging.WARNING):
        o.close()
        click(o, o.buttons["close"][1])
        o.root.update()
    assert gone(o.root)
    assert sorted(calls) == ["history", "settings"]
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_close_keeps_field_typed_in_settings_window_iss063(folder: Path) -> None:
    """ISS-063: a number typed in the settings window but not confirmed, then the overlay's
    close button: the number is in settings.json and the window closes (no Tcl panic)."""
    o = start()
    o.open_settings()
    w = o.settings_window
    assert w is not None
    entry = w.entries["interval_ms"]
    fill(w, entry, "250")
    click(o, o.buttons["close"][1])
    o.root.update()
    assert gone(o.root)
    assert json.loads((folder / "settings.json").read_text("utf-8"))["interval_ms"] == 250


def test_close_error_still_destroys_window(folder: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Plan failure case: a save raising inside close: the error is logged, the window closes."""
    o = start()

    def broken() -> None:
        """A settings save that fails."""
        raise OSError("disk gone")

    o.save = broken
    with caplog.at_level(logging.ERROR, logger="perffloat.ui.overlay"):
        click(o, o.buttons["close"][1])
        o.root.update()
    assert gone(o.root)
    assert "error in a window callback (later repeats not logged): OSError: disk gone" in (
        caplog.messages
    )


def test_close_saves_history_when_settings_save_raises_r15(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """S11b audit #4: the settings save raising inside close still lets the history be saved
    (R15), the error is logged and the window closes."""
    o = start()
    o.history.add(time.time(), {"cpu": 30.0})

    def broken() -> None:
        """A settings save that fails."""
        raise TypeError("not JSON")

    o.save = broken
    with caplog.at_level(logging.ERROR, logger="perffloat.ui.overlay"):
        click(o, o.buttons["close"][1])
        o.root.update()
    assert gone(o.root)
    assert (folder / "history.json").exists()
    assert "error in a window callback (later repeats not logged): TypeError: not JSON" in (
        caplog.messages
    )


def test_history_stat_refused_kept_away_iss068(
    folder: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-068: history.json not read and Windows cannot tell whether it is there (`stat`
    refused): it is left alone, so the close save is refused and logged, nothing written."""
    real_stat = Path.stat

    def stat(self: Path, **kwargs: bool) -> object:
        """Path.stat, refused for history.json."""
        if self.name == "history.json":
            raise PermissionError(13, "access denied")
        return real_stat(self, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        o = start()
        o.close()
        o.root.update()
    assert gone(o.root)
    assert not os.path.exists(folder / "history.json")
    assert caplog.messages.count(REFUSED) == 1
