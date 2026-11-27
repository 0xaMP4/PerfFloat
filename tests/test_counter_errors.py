"""Tests for perffloat.counters when Windows fails mid-run.

Purpose: prove that a failed counter collect, drive listing or buffer fill gives n/a or
nothing, never old values shown as live, with its log line. No window is opened.
"""

import ctypes
import logging
import time
from typing import Any

import pytest

from perffloat import counters
from test_counters import fake_array, warnings

ENGINE = "pid_4_luid_0x00000000_0x0000C8F2_phys_0_eng_0_engtype_3D"
BACK = "PdhCollectQueryData works again"


def infos(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the INFO messages logged by counters."""
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "perffloat.counters" and r.levelno == logging.INFO
    ]


def failing_collect(_query: Any) -> int:
    """Stand in for a PdhCollectQueryData that fails."""
    return counters.PDH_NO_DATA


def test_values_come_back_after_a_failed_collect_r18(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R18: one failed collect gives one n/a read; the next is live again, one line says so."""
    real = counters._collect
    with caplog.at_level(logging.INFO), counters.CounterReader() as reader:
        reader.read()
        time.sleep(0.2)
        reader.read()
        monkeypatch.setattr(counters, "_collect", failing_collect)
        failed = reader.read()
        monkeypatch.setattr(counters, "_collect", real)
        time.sleep(0.2)
        first = reader.read()
        time.sleep(0.2)
        second = reader.read()
    assert failed.cpu is None
    assert first.cpu is not None and "C:" in first.disk_idle
    assert second.cpu is not None and "C:" in second.disk_idle
    assert infos(caplog) == [BACK]
    assert len(warnings(caplog)) == 1


def test_first_collect_failing_keeps_the_next_read_empty(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The very first collect fails: the next good one is still the empty first read (rates
    need two samples), so no "CPU value" warning comes from it."""
    real = counters._collect
    with caplog.at_level(logging.WARNING), counters.CounterReader() as reader:
        monkeypatch.setattr(counters, "_collect", failing_collect)
        reader.read()
        monkeypatch.setattr(counters, "_collect", real)
        first_good = reader.read()
        time.sleep(0.2)
        second_good = reader.read()
    assert first_good.cpu is None and first_good.disk_idle == {}
    assert second_good.cpu is not None
    assert [w.split(":")[0] for w in warnings(caplog)] == ["PdhCollectQueryData"]


def test_no_gpu_values_reused_across_a_failed_collect(monkeypatch: pytest.MonkeyPatch) -> None:
    """The GPU array failing right after an outage gives no GPUs, not those from before it."""
    real = counters._collect
    with counters.CounterReader() as reader:
        reader.read()
        monkeypatch.setattr(counters, "_get_array", fake_array({ENGINE: (0, 30.0)}))
        assert reader.read().gpu_engines == {ENGINE: 30.0}
        monkeypatch.setattr(counters, "_collect", failing_collect)
        reader.read()
        monkeypatch.setattr(counters, "_collect", real)
        monkeypatch.setattr(
            counters, "_get_array", fake_array({ENGINE: (0, 99.0)}, fail_for=reader._gpu)
        )
        assert reader.read().gpu_engines == {}


def test_drive_listing_failure_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """GetLogicalDrives failing (mask 0) gives no drives and logs the Win32 error code."""

    def failing() -> int:
        """Fail the way Windows does: error code set, 0 returned."""
        ctypes.set_last_error(5)
        return 0

    monkeypatch.setattr(counters, "_get_logical_drives", failing)
    with caplog.at_level(logging.WARNING):
        assert counters.list_drives() == []
    assert warnings(caplog) == ["GetLogicalDrives failed (error 5)"]


def test_gpu_fill_failure_reuses_once_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The size call works but the call filling the GPU buffer fails: the previous GPU values
    once, then none; one "values" warning."""
    answers = fake_array({ENGINE: (0, 99.0)})
    with counters.CounterReader() as reader:
        reader.read()
        monkeypatch.setattr(counters, "_get_array", fake_array({ENGINE: (0, 30.0)}))
        reader.read()
        gpu = reader._gpu
        assert gpu is not None

        def fill_fails(counter: Any, fmt: int, size: Any, count: Any, buffer: Any) -> int:
            """Fail only the GPU counter's call that has a buffer to fill."""
            if buffer and counter.value == gpu.value:
                return counters.PDH_INVALID_DATA
            return int(answers(counter, fmt, size, count, buffer))

        monkeypatch.setattr(counters, "_get_array", fill_fails)
        with caplog.at_level(logging.WARNING):
            once, twice = reader.read(), reader.read()
    assert once.gpu_engines == {ENGINE: 30.0}
    assert twice.gpu_engines == {}
    lines = warnings(caplog)
    assert len(lines) == 1
    assert lines[0].startswith(rf"{counters.GPU_PATH} values: 0xC0000BBA ")
