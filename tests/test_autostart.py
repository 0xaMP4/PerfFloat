"""Tests for start with Windows (R10) on a test registry key, never the real Run key.

Purpose: prove the command written is the .exe or pythonw, that it is written and read back
(also as Task Manager left it), removed, that a refused write returns False with a log line,
and whether a stored command can start.
"""

import logging
import subprocess
import sys
import tkinter as tk
import winreg
from collections.abc import Iterator
from pathlib import Path

import pytest

from perffloat import app, autostart, settings
from perffloat.ui import look, settings_window
from test_app import FakeReader
from test_overlay import INFOS, make

TEST_KEY = r"Software\PerfFloatTest\Run"


@pytest.fixture(autouse=True)
def test_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point the module at a throwaway key under HKCU and delete it afterwards."""
    monkeypatch.setattr(autostart, "RUN_KEY", TEST_KEY)
    yield
    for key in (TEST_KEY, r"Software\PerfFloatTest"):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            logging.getLogger("perffloat.tests").info("no %s to delete", key)


def stored() -> str | None:
    """The PerfFloat value of the test key, or None."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEST_KEY) as key:
            return str(winreg.QueryValueEx(key, autostart.NAME)[0])
    except FileNotFoundError:
        return None


def test_command_from_source_is_pythonw_r10(monkeypatch: pytest.MonkeyPatch) -> None:
    """R10: from source, the window-less Python next to this one runs the package."""
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Py\python.exe")
    assert autostart.command() == r'"C:\Py\pythonw.exe" -m perffloat'


def test_command_of_the_exe_is_itself_r10(monkeypatch: pytest.MonkeyPatch) -> None:
    """R10: the built .exe starts itself, quoted for paths with spaces."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\My Apps\PerfFloat.exe")
    assert autostart.command() == r'"C:\My Apps\PerfFloat.exe"'


def test_on_writes_the_command_off_removes_it_r10() -> None:
    """R10: on writes the command, read back equal; off removes it; off again is still done."""
    assert autostart.enable(True)
    assert stored() == autostart.command()
    assert autostart.enable(False)
    assert stored() is None
    assert autostart.enable(False)


def test_write_refused_returns_false_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Windows refuses the write: False, nothing stored, logged."""

    def refuse(*_args: object) -> None:
        """Fail as a locked key does."""
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(autostart.winreg, "SetValueEx", refuse)
    with caplog.at_level(logging.WARNING, logger="perffloat.autostart"):
        assert not autostart.enable(True)
    assert stored() is None
    assert caplog.messages == ["autostart: could not turn on: [Errno 5] Access is denied"]


def write(path: str, data: str | bytes) -> None:
    """Store `data` as the PerfFloat value of HKCU `path` (text, or a Task Manager flag)."""
    kind = winreg.REG_SZ if isinstance(data, str) else winreg.REG_BINARY
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, autostart.NAME, 0, kind, data)


OFF = bytes([3, 0, 0, 0]) + bytes(8)  # Task Manager's "Disabled": odd first byte, then a time
ON = bytes([2]) + bytes(11)
PYTHONW = Path(sys.executable).with_name("pythonw.exe")


def test_is_enabled_reads_the_run_value_back_r10() -> None:
    """R10: no value is off, on after enable, off again when the value is removed elsewhere."""
    assert not autostart.is_enabled()
    assert autostart.enable(True)
    assert autostart.is_enabled()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEST_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.DeleteValue(key, autostart.NAME)
    assert not autostart.is_enabled()


def test_off_in_task_manager_reads_off_r10() -> None:
    """R10: the value is there but Task Manager's Startup tab turned it off: off; on again: on."""
    write(TEST_KEY, autostart.command())
    write(autostart.APPROVED_KEY, OFF)
    assert (autostart.stored(), autostart.is_enabled()) == (autostart.command(), False)
    write(autostart.APPROVED_KEY, ON)
    assert autostart.is_enabled()


def test_ticking_clears_the_task_manager_off_flag_r10() -> None:
    """R10: turning on over a Task Manager "off" really turns it on."""
    write(autostart.APPROVED_KEY, OFF)
    assert autostart.enable(True)
    assert autostart.is_enabled()


def test_can_start_needs_the_program_file(tmp_path: Path) -> None:
    """An existing program can start; a moved .exe cannot."""
    assert autostart.can_start(f'"{sys.executable}"')
    assert not autostart.can_start(f'"{tmp_path / "PerfFloat.exe"}"')


def test_python_entry_needs_the_module_importable_iss058() -> None:
    """ISS-058: `pythonw -m perffloat` of .venv cannot start (the package is not installed
    there, PYTHONPATH is not set at sign-in); a module that Python has can."""
    assert not autostart.can_start(f'"{PYTHONW}" -m perffloat')
    assert autostart.can_start(f'"{PYTHONW}" -m json')


def test_unreadable_run_key_reads_off_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The Run key is refused (not missing): off, logged."""
    write(TEST_KEY, autostart.command())

    def refuse(*_args: object) -> None:
        """Fail as a locked key does."""
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(autostart.winreg, "OpenKey", refuse)
    with caplog.at_level(logging.WARNING, logger="perffloat.autostart"):
        assert not autostart.is_enabled()
    assert caplog.messages[0] == (
        rf"autostart: could not read {TEST_KEY}: [Errno 5] Access is denied"
    )


def test_start_check_timeout_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The import check of a Python entry does not answer in time: cannot start, logged."""

    def hang(cmd: list[str], **_kwargs: object) -> None:
        """Time out as a stuck Python does."""
        raise subprocess.TimeoutExpired(cmd, autostart.CHECK_S)

    monkeypatch.setattr(autostart.subprocess, "run", hang)
    entry = f'"{PYTHONW}" -m json'
    with caplog.at_level(logging.WARNING, logger="perffloat.autostart"):
        assert not autostart.can_start(entry)
    late = subprocess.TimeoutExpired([str(PYTHONW), "-c", autostart.FIND, "json"], 10)
    assert caplog.messages == [f"autostart: could not check {entry}: {late}"]
    assert str(late).endswith("timed out after 10 seconds")


def test_start_check_oserror_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The program of a Python entry is not a program Windows can run: cannot start, logged."""
    fake = tmp_path / "pythonw.exe"
    fake.write_text("not a program", encoding="utf-8")
    entry = f'"{fake}" -m json'
    with caplog.at_level(logging.WARNING, logger="perffloat.autostart"):
        assert not autostart.can_start(entry)
    assert caplog.messages[0].startswith(f"autostart: could not check {entry}: [WinError ")


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test."""
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


def window(root: tk.Tk, in_file: bool = False) -> settings_window.SettingsWindow:
    """A settings window whose settings file says start with Windows is `in_file`."""
    s = settings.defaults(INFOS)
    s.start_with_windows = in_file
    return settings_window.SettingsWindow(root, s, {}, 1.0, lambda: None)


def test_box_follows_the_registry_not_the_file_r10(root: tk.Tk) -> None:
    """R10: the file says on but Windows has no value: unticked; the file says off but Windows
    has a value that starts: ticked, no orange line."""
    assert not window(root, in_file=True).autostart_var.get()
    write(TEST_KEY, f'"{sys.executable}"')
    w = window(root)
    assert (w.autostart_var.get(), w.autostart_broken.winfo_manager()) == (True, "")


def test_box_off_when_off_in_task_manager_r10(root: tk.Tk) -> None:
    """R10: turned off in Task Manager's Startup tab: the box is unticked."""
    write(TEST_KEY, f'"{sys.executable}"')
    write(autostart.APPROVED_KEY, OFF)
    assert not window(root, in_file=True).autostart_var.get()


def test_box_says_when_the_entry_cannot_start_iss058(root: tk.Tk, tmp_path: Path) -> None:
    """ISS-058: the value points at a program that is not there: ticked (Windows tries it), and
    an orange line says it cannot start."""
    write(TEST_KEY, f'"{tmp_path / "PerfFloat.exe"}"')
    w = window(root)
    assert (w.autostart_var.get(), w.autostart_broken.winfo_manager()) == (True, "grid")
    assert (w.autostart_broken.cget("text"), w.autostart_broken.cget("fg")) == (
        "Windows cannot start PerfFloat from this entry.",
        look.WARNING,
    )


def test_ticked_from_source_says_it_cannot_start_iss058(root: tk.Tk) -> None:
    """ISS-058: ticked from source, the `pythonw -m perffloat` written cannot start: the orange
    line shows; unticked, it goes."""
    w = window(root)
    w.autostart.invoke()
    assert (stored(), w.autostart_broken.winfo_manager()) == (autostart.command(), "grid")
    w.autostart.invoke()
    assert (stored(), w.autostart_broken.winfo_manager()) == (None, "")


def moved_exe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """Run as the .exe now in tmp_path/new; the Run value still names tmp_path/old (gone)."""
    exe = tmp_path / "new" / "PerfFloat.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    old = f'"{tmp_path / "old" / "PerfFloat.exe"}"'
    write(TEST_KEY, old)
    return old


def test_moved_exe_entry_fixed_at_start_r10(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R10: the .exe moved after "start with Windows" was set: the next start points the Run
    value at it, logged; Task Manager's "off" is kept (the owner's choice)."""
    old = moved_exe(monkeypatch, tmp_path)
    write(autostart.APPROVED_KEY, OFF)
    with caplog.at_level(logging.INFO, logger="perffloat.autostart"):
        autostart.fix_stale()
    assert (stored(), autostart.approved()) == (autostart.command(), False)
    assert caplog.messages == [f"autostart: entry {old} could not start, now {autostart.command()}"]


def test_working_or_missing_entry_left_at_start_r10(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """R10: no entry: nothing written; an entry that starts (another copy): left as it is."""
    moved_exe(monkeypatch, tmp_path)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEST_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.DeleteValue(key, autostart.NAME)
    autostart.fix_stale()
    assert stored() is None
    write(TEST_KEY, f'"{PYTHONW}"')
    autostart.fix_stale()
    assert stored() == f'"{PYTHONW}"'


def test_stale_entry_left_when_this_command_cannot_start_either(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """From source (`pythonw -m perffloat` cannot start either): the entry is left, logged."""
    old = f'"{tmp_path / "PerfFloat.exe"}"'
    write(TEST_KEY, old)
    with caplog.at_level(logging.WARNING, logger="perffloat.autostart"):
        autostart.fix_stale()
    assert stored() == old
    assert caplog.messages == [
        f"autostart: entry {old} cannot start, nor can {autostart.command()}"
    ]


def test_stale_fix_refused_logged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The rewrite at start is refused: the value is left, logged, nothing raised."""
    old = moved_exe(monkeypatch, tmp_path)

    def refuse(*_args: object) -> None:
        """Fail as a locked key does."""
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(autostart.winreg, "SetValueEx", refuse)
    with caplog.at_level(logging.WARNING, logger="perffloat.autostart"):
        autostart.fix_stale()
    assert stored() == old
    assert caplog.messages == [
        f"autostart: could not fix the entry {old}: [Errno 5] Access is denied"
    ]


def test_start_fixes_the_stale_entry_r10(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """R10: `app.main` fixes the entry first, even when the start then fails."""
    moved_exe(monkeypatch, tmp_path)

    def no_pdh() -> None:
        """Fail at start (no counters alone no longer stops the program, ISS-047)."""
        raise OSError("no PDH")

    monkeypatch.setattr(app, "log_path", lambda: tmp_path / "perffloat.log")
    monkeypatch.setattr(app, "setup_logging", lambda _: None)
    monkeypatch.setattr(app.counters, "CounterReader", FakeReader)
    monkeypatch.setattr(app.counters, "list_drives", no_pdh)
    monkeypatch.setattr(app.messagebox, "showerror", lambda *_a: None)
    with pytest.raises(OSError, match="no PDH"):
        app.main([])
    assert stored() == autostart.command()


def test_brought_forward_reads_windows_again_iss082(root: tk.Tk, tmp_path: Path) -> None:
    """ISS-082: a settings window left open while Task Manager turns the entry off, then brought
    forward by the settings button, shows it unticked; an entry that cannot start written
    meanwhile shows ticked, with the orange line."""
    write(TEST_KEY, f'"{sys.executable}"')
    o = make(root)
    o.open_settings()
    w = o.settings_window
    assert w is not None
    assert (w.autostart_var.get(), w.autostart_broken.winfo_manager()) == (True, "")
    write(autostart.APPROVED_KEY, OFF)
    o.open_settings()
    assert o.settings_window is w
    assert not w.autostart_var.get()
    write(autostart.APPROVED_KEY, ON)
    write(TEST_KEY, f'"{tmp_path / "PerfFloat.exe"}"')
    o.open_settings()
    assert (w.autostart_var.get(), w.autostart_broken.winfo_manager()) == (True, "grid")
