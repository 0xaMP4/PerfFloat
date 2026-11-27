"""Shared test setup.

Purpose: make every Tk start in the tests survive the rare moment when Windows cannot read one
of Tcl's own files (ISS-014): a start that fails is tried again, and each failure is logged.
Every Tk started is kept until the run ends: a new one after the last was freed cannot be
made topmost (ISS-087).
Every test also sees throwaway start-with-Windows keys, never the owner's real ones; this
does not reach the .exe that tests/test_exe_trial.py starts (it sets its own, ISS-085).
Every test has its own LOCALAPPDATA, never the owner's (ISS-093).
No window in front of the tests counts as a fullscreen app (ISS-060).
"""

import functools
import logging
import time
import tkinter as tk
import winreg
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from perffloat import autostart, texts, winutil

log = logging.getLogger("perffloat.tests")

TRIES = 3
PAUSE_S = 0.2
TEST_RUN_KEY = r"Software\PerfFloatTest\Run"  # the same key tests/test_autostart.py uses
TEST_APPROVED_KEY = r"Software\PerfFloatTestApproved"
started: list[tk.Tk] = []  # every Tk of the run, kept so none is freed (ISS-087)
retried = [0]  # real Tk starts that needed another try, shown after the run (ISS-021)


@pytest.fixture(autouse=True)
def test_autostart_keys(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point autostart at throwaway HKCU keys (a settings window reads them) and delete them."""
    monkeypatch.setattr(autostart, "RUN_KEY", TEST_RUN_KEY)
    monkeypatch.setattr(autostart, "APPROVED_KEY", TEST_APPROVED_KEY)
    yield
    for key in (TEST_RUN_KEY, r"Software\PerfFloatTest", TEST_APPROVED_KEY):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            log.debug("no %s to delete", key)


def retrying(real_init: Callable[..., None]) -> Callable[..., None]:
    """Wrap a Tk start so a Tcl error is logged and tried again, raised after the last try."""

    @functools.wraps(real_init)
    def init(*args: Any, **kwargs: Any) -> None:
        """Start Tk, up to TRIES times."""
        for attempt in range(1, TRIES + 1):
            try:
                real_init(*args, **kwargs)
                # A Tk started after the last one was freed is never made topmost (ISS-087).
                started.extend(args[:1])  # `self`; test_tk_start calls it without one
                return
            except tk.TclError as error:
                if attempt == TRIES:
                    log.warning(
                        "Tk start failed (try %d of %d), giving up: %s", attempt, TRIES, error
                    )
                    raise
                log.warning(
                    "Tk start failed (try %d of %d), trying again: %s", attempt, TRIES, error
                )
                if args:  # a real Tk (test_tk_start's fakes have no `self`)
                    retried[0] += 1
                time.sleep(PAUSE_S)

    return init


def pytest_terminal_summary(terminalreporter: Any) -> None:
    """Say how many Tk starts needed another try: a passing run hides their warnings, and a
    rising count comes before three failures in a row (ISS-021)."""
    terminalreporter.write_line(f"Tk start retries this run: {retried[0]}")


@pytest.fixture(autouse=True)
def no_fullscreen_app(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No app counts as fullscreen, so what is in front on the PC never hides an overlay under
    test (ISS-060). test_winutil.py checks the real function; a test's own fake still wins."""
    if request.module.__name__ != "test_winutil":
        monkeypatch.setattr(winutil, "fullscreen_app_on_screen", lambda _hwnd: False)


@pytest.fixture(autouse=True)
def own_localappdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point LOCALAPPDATA at the test's temp folder: a test that reaches `main` never saves
    over the owner's files nor meets the owner's running copy (ISS-093)."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))


@pytest.fixture(autouse=True)
def english_texts(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test in English (the owner's Windows is French) and forget the language after."""
    monkeypatch.setenv("PERFFLOAT_LANG", "en")
    texts.language.cache_clear()
    texts._reported.clear()
    yield
    texts.language.cache_clear()


@pytest.fixture(autouse=True, scope="session")
def retry_tk_start() -> Iterator[None]:
    """Make `tkinter.Tk()` retry a failed start. Session-wide, so file-long Tk fixtures count."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(tk.Tk, "__init__", retrying(tk.Tk.__init__))
        yield
