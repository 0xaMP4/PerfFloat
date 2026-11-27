"""Tests for a counter or a sample that fails while the program runs (R18, ISS-044).

Purpose: prove, end to end through app, counters, metrics and the overlay, that a counter
failing mid-run shows n/a for that metric only and comes back once it works, and that a sample
raising any error shows n/a rather than frozen numbers that look live.
"""

import logging
import time
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from perffloat import app, counters
from perffloat.ui.overlay import Overlay
from test_overlay import Clock, make, root

__all__ = ["root"]  # pytest fixture used by name


def shown(o: Overlay, metric_id: str) -> str:
    """The value text the overlay shows for `metric_id`."""
    row = next(r for r in o.view.rows if r.metric.id == metric_id)
    return str(o.canvas.itemcget(row.pct, "text"))


def test_counter_fails_mid_run_only_that_metric_na_r18(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R18 end to end, real counters: the CPU value starts failing while the program runs: CPU
    shows n/a, RAM keeps a live number, one warning; CPU comes back once it works again."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(app, "setup_logging", lambda _: None)
    monkeypatch.setattr(app.winutil, "enable_dpi_awareness", lambda: True)
    real_value = counters._get_value
    seen: list[tuple[str, str]] = []

    def invalid(*_args: Any) -> int:
        """PdhGetFormattedCounterValue failing as it does for a counter gone bad."""
        return counters.PDH_INVALID_DATA

    def scenario(self: tk.Misc) -> None:
        """Stand-in for mainloop: live, CPU failing, CPU working again; each tick read."""
        o = built[0]
        o.root.update()  # the first tick: no rates yet
        for value in (real_value, invalid, real_value):
            monkeypatch.setattr(counters, "_get_value", value)
            time.sleep(0.3)
            o.tick()
            seen.append((shown(o, "cpu"), shown(o, "ram")))
        self.destroy()

    built: list[Overlay] = []
    real_build = app.build_window
    monkeypatch.setattr(app, "build_window", lambda *a: built.append(real_build(*a)) or built[-1])
    monkeypatch.setattr(tk.Misc, "mainloop", scenario)
    with caplog.at_level(logging.WARNING, logger="perffloat.counters"):
        app.main([])
    live, failing, back = seen
    assert live[0].endswith(" %") and live[1].endswith(" %")
    assert failing[0] == "n/a"
    assert failing[1].endswith(" %")
    assert back[0].endswith(" %")
    lines = [m for m in caplog.messages if m.startswith("CPU value")]
    assert len(lines) == 1
    assert lines[0].startswith("CPU value: 0xC0000BBA ")


def test_sample_bug_shows_na_logged_once_iss044(
    root: tk.Tk, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-044: a sample raising a KeyError (a bug, not Windows) each second shows n/a for every
    metric, never the last numbers frozen; logged once with its trace; recovery logged."""
    failing = [False]

    def sample() -> dict[str, float | None]:
        """Fail like a bug in `metrics.to_sample` would, while told to."""
        if failing[0]:
            raise KeyError("gpu0")
        return {"cpu": 30.0, "ram": 60.0}

    clock = Clock(1000.0)
    o = make(root, sample=sample, clock=clock)
    with caplog.at_level(logging.INFO, logger="perffloat.ui.overlay"):
        o.tick()
        assert shown(o, "cpu") == "30 %"
        failing[0] = True
        for _ in range(3):
            clock.now += 1
            o.tick()
        assert (shown(o, "cpu"), shown(o, "ram")) == ("n/a", "n/a")
        failing[0] = False
        o.tick()
    records = [r for r in caplog.records if r.name == "perffloat.ui.overlay"]
    assert [r.getMessage() for r in records] == [
        "sample failed, showing n/a until it works again",
        "sample works again",
    ]
    assert records[0].exc_info is not None
    assert shown(o, "cpu") == "30 %"
