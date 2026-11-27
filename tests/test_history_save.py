"""Tests for the history save every minute, made in steps (S15d).

Purpose: prove the timed save turns one metric into text per idle moment, each step under
twice the 60 ms budget in the worst case (ISS-067, R20), that a newer save stops an older one,
and that a timed save raising once never stops the later ones (ISS-068).
"""

import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from perffloat import app, store
from perffloat.history import History
from test_history_file import INFOS, end, start, until

STEP_LIMIT_MS = 120  # twice the budget of 60 ms per step (ISS-067)
STEPS_LINE = re.compile(r"history saved in (\d+) ms, in steps of at most (\d+) ms")
BROKE = "error in a window callback (later repeats not logged): RuntimeError: save broke"


@pytest.fixture
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """LOCALAPPDATA points to a temp folder; the PerfFloat folder inside it (not created)."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    yield tmp_path / "PerfFloat"


def test_metric_text_is_its_to_dict_entry() -> None:
    """A metric's text is exactly its entry of `to_dict`, gaps included."""
    h = History(60)
    h.add(1.0, {"cpu": 10.5, "ram": 50.0})
    h.mark_gap(2.0)
    h.add(3.0, {"cpu": 12.0})
    assert h.ids() == ["cpu", "ram"]
    for metric_id in h.ids():
        assert json.loads("{" + h.json_of(metric_id) + "}") == {
            metric_id: h.to_dict()["series"][metric_id]
        }


def test_worst_case_save_in_steps_under_budget_r20_iss067(
    folder: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R20, ISS-067: 6 metrics x 36 000 points (100 ms over 1 h): the timed save writes every
    point, and no step holds the overlay for STEP_LIMIT_MS or more."""
    folder.mkdir()
    (folder / "settings.json").write_text('{"interval_ms": 100, "x_range_s": 3600}', "utf-8")
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 50)
    o = app.build_window(lambda: {"cpu": 10.0, "ram": 50.0}, INFOS)  # first tick comes after
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 60_000)  # one timed save, at 50 ms
    now = time.time()
    ids = [f"m{k}" for k in range(6)]
    for i in range(36_000):
        o.history.add(now - 3600 + i * 0.1, dict.fromkeys(ids, 12.3))
    try:
        with caplog.at_level(logging.INFO, logger="perffloat.app"):
            until(o, lambda: any(STEPS_LINE.fullmatch(m) for m in caplog.messages), seconds=30)
        (line,) = [m for m in caplog.messages if STEPS_LINE.fullmatch(m)][:1]
        longest = int(STEPS_LINE.fullmatch(line)[2])  # type: ignore[index]
        assert longest < STEP_LIMIT_MS, line
        saved = json.loads((folder / "history.json").read_text("utf-8"))["series"]
        assert all(len(saved[m]) >= 35_990 for m in ids)  # a few may leave the hour meanwhile
    finally:
        end(o)


def test_close_during_save_in_steps_close_save_kept_iss067(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-067: the full save (as close makes it) while a save in steps runs: the old steps
    stop, the full save is the only one written."""
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 50)
    saves: list[str] = []
    real_save = store.JsonFile.save

    def save(self: store.JsonFile, data: object) -> bool:
        """The real save, counted."""
        saves.append(self.name)
        return real_save(self, data)

    monkeypatch.setattr(store.JsonFile, "save", save)
    o = app.build_window(lambda: {"cpu": 10.0, "ram": 50.0}, INFOS)  # first save booked at 50 ms
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 60_000)  # the one after it, much later
    o.history.add(time.time(), {"cpu": 30.0, "ram": 40.0})
    real_json_of = o.history.json_of
    full: list[bool] = []

    def json_of(metric_id: str) -> str:
        """The first step of the timed save makes the full save first."""
        if not full:
            full.append(True)
            o.save_history()
        return real_json_of(metric_id)

    monkeypatch.setattr(o.history, "json_of", json_of)
    try:
        until(o, lambda: full)
        for _ in range(20):
            o.root.update()
            time.sleep(0.01)
        assert saves.count("history.json") == 1
    finally:
        end(o)


def test_timed_save_raising_once_later_saves_still_run_iss068(
    folder: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-068: the timed save raises once: the error is logged and later timed saves still
    write the file (the next one is booked before saving)."""
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 50)
    o = start()
    real_ids = o.history.ids
    calls: list[int] = []

    def ids() -> list[str]:
        """The metric ids; raising the first time."""
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("save broke")
        return real_ids()

    monkeypatch.setattr(o.history, "ids", ids)
    try:
        with caplog.at_level(logging.ERROR, logger="perffloat.ui.overlay"):
            until(o, lambda: calls)
            until(o, (folder / "history.json").exists)
        assert BROKE in caplog.messages
    finally:
        end(o)


def test_close_waits_for_write_in_thread_iss067(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-067: the timed save writes in a thread (a slow disk does not stop the overlay); the
    close save made meanwhile waits for it, so the close save, with the newest point, is the
    one on disk."""
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 50)
    order: list[str] = []
    real_save = store.JsonFile.save

    def save(self: store.JsonFile, data: object) -> bool:
        """The real save; slow on a disk busy elsewhere when it runs in a thread."""
        in_thread = threading.current_thread() is not threading.main_thread()
        order.append("thread starts" if in_thread else "close")
        if in_thread:
            time.sleep(0.3)
        return real_save(self, data)

    monkeypatch.setattr(store.JsonFile, "save", save)
    o = app.build_window(lambda: {"cpu": 10.0, "ram": 50.0}, INFOS)  # first save booked at 50 ms
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 60_000)
    o.history.add(time.time() - 1, {"cpu": 30.0})
    try:
        until(o, lambda: order)
        o.history.add(time.time(), {"cpu": 77.0})
        o.save_history()
        assert order == ["thread starts", "close"]
        for thread in threading.enumerate():
            if thread.name == "history":
                thread.join()  # a write that did not wait would land now
        saved = json.loads((folder / "history.json").read_text("utf-8"))["series"]["cpu"]
        assert saved[-1][1] == 77.0
    finally:
        end(o)


def test_write_thread_error_logged_next_save_runs_iss100(
    folder: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-100: the write in the "history" thread raises a non-OSError once: one logged line
    with its traceback (the .exe has no console), and the next timed save writes the file."""
    monkeypatch.setattr(app, "HISTORY_EVERY_MS", 50)
    real_save = store.JsonFile.save
    broke: list[bool] = []

    def save(self: store.JsonFile, data: object) -> bool:
        """The real save; raising the first time it runs in a thread."""
        if threading.current_thread().name == "history" and not broke:
            broke.append(True)
            raise RuntimeError("write broke")
        return real_save(self, data)

    monkeypatch.setattr(store.JsonFile, "save", save)
    o = start()
    try:
        with caplog.at_level(logging.ERROR, logger="perffloat.app"):
            until(o, (folder / "history.json").exists)
        failed = [r for r in caplog.records if r.getMessage() == "history save failed"]
        assert len(failed) == 1
        assert failed[0].exc_info and "write broke" in str(failed[0].exc_info[1])
    finally:
        end(o)
