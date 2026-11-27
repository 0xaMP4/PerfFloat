"""Tests for the Tk start-up retry in conftest.py (ISS-014).

Purpose: prove that a Tk start that fails because Windows could not read one of Tcl's files
is tried again and logged, and that a start which keeps failing still raises. The start is
faked: real Tk can itself hit that failure while the test runs.
"""

import logging
import tkinter as tk
from collections.abc import Callable
from types import SimpleNamespace

import pytest

import conftest

ERROR = "couldn't read file tk8.6/ttk/entry.tcl: no such file or directory"


def fake_start(failures: int) -> tuple[Callable[..., None], list[int]]:
    """A Tk start that raises the Tcl error `failures` times, then works; and its call count."""
    calls = [0]

    def start() -> None:
        """Fail like a Tcl file that cannot be read, then work."""
        calls[0] += 1
        if calls[0] <= failures:
            raise tk.TclError(ERROR)

    return start, calls


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pause between tries is not what is tested."""
    monkeypatch.setattr(conftest, "PAUSE_S", 0)


def test_tk_installed_with_retry() -> None:
    """The session fixture put the retry on `tkinter.Tk` itself."""
    assert hasattr(tk.Tk.__init__, "__wrapped__")


def test_tk_starts_again_after_one_failure(caplog: pytest.LogCaptureFixture) -> None:
    """One failed start is logged once, the second try works."""
    start, calls = fake_start(failures=1)
    with caplog.at_level(logging.WARNING):
        conftest.retrying(start)()
    assert calls == [2]
    assert caplog.messages == [f"Tk start failed (try 1 of 3), trying again: {ERROR}"]


def test_tk_error_raised_when_every_try_fails(caplog: pytest.LogCaptureFixture) -> None:
    """A start that never works raises the Tcl error after three logged tries."""
    start, calls = fake_start(failures=99)
    with caplog.at_level(logging.WARNING), pytest.raises(tk.TclError, match="no such file"):
        conftest.retrying(start)()
    assert calls == [3]
    assert caplog.messages == [
        f"Tk start failed (try 1 of 3), trying again: {ERROR}",
        f"Tk start failed (try 2 of 3), trying again: {ERROR}",
        f"Tk start failed (try 3 of 3), giving up: {ERROR}",
    ]


def test_tk_normal_start_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    """A start that works the first time is called once and leaves no warning."""
    start, calls = fake_start(failures=0)
    with caplog.at_level(logging.WARNING):
        conftest.retrying(start)()
    assert calls == [1]
    assert caplog.messages == []


def test_retry_counted_for_the_run_summary_iss021(monkeypatch: pytest.MonkeyPatch) -> None:
    """ISS-021: a real Tk start (one with `self`) that needed a second try is counted."""
    monkeypatch.setattr(conftest, "retried", [0])
    monkeypatch.setattr(conftest, "started", [])
    calls = [0]

    def start(_self: object) -> None:
        """Fail once like a Tcl file that cannot be read, then work."""
        calls[0] += 1
        if calls[0] == 1:
            raise tk.TclError(ERROR)

    conftest.retrying(start)(object())
    assert conftest.retried == [1]


def test_run_summary_shows_retry_count_iss021(monkeypatch: pytest.MonkeyPatch) -> None:
    """ISS-021: the test run's summary says how many Tk starts needed a second try."""
    monkeypatch.setattr(conftest, "retried", [2])
    lines: list[str] = []
    conftest.pytest_terminal_summary(SimpleNamespace(write_line=lines.append))
    assert lines == ["Tk start retries this run: 2"]
