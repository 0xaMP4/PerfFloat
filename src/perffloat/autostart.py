"""Start with Windows (R10): the PerfFloat value of the current user's Run key.

Purpose: write or remove the command Windows runs at sign-in, and read back what Windows will
really do: the Run value, the "off" flag Task Manager's Startup tab sets, and whether the
command can start. Only the current user's keys (HKCU) are touched, so no administrator rights
are needed. Imports nothing from the project.
"""

import logging
import os
import subprocess
import sys
import winreg
from pathlib import Path

log = logging.getLogger(__name__)

# PERFFLOAT_RUN_KEY: the .exe the tests start uses a test key, never the owner's (ISS-085).
RUN_KEY = os.environ.get("PERFFLOAT_RUN_KEY") or r"Software\Microsoft\Windows\CurrentVersion\Run"
# Task Manager's Startup tab: a binary value per Run value, first byte odd (03) when turned off.
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
NAME = "PerfFloat"
CHECK_S = 10  # longest wait for the Python of a source entry to answer
# Run by that Python: exit 0 when it finds the module (found, not run: nothing starts).
FIND = "import importlib.util, sys; sys.exit(importlib.util.find_spec(sys.argv[1]) is None)"


def command() -> str:
    """The command line Windows runs: the .exe itself, or the window-less Python from source."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    # shortcut: from source the package must be importable at sign-in; the .exe is the real use.
    return f'"{Path(sys.executable).with_name("pythonw.exe")}" -m perffloat'


def _read(path: str) -> object:
    """The PerfFloat value under HKCU `path`; None when missing, or refused (logged)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, NAME)[0]
    except FileNotFoundError:
        return None
    except OSError as err:
        log.warning("autostart: could not read %s: %s", path, err)
        return None


def stored() -> str | None:
    """The command of the PerfFloat Run value, or None when there is none."""
    value = _read(RUN_KEY)
    return value if isinstance(value, str) else None


def approved() -> bool:
    """False when Task Manager's Startup tab turned PerfFloat off."""
    flag = _read(APPROVED_KEY)
    return not (isinstance(flag, bytes) and len(flag) > 0 and flag[0] % 2 == 1)


def is_enabled() -> bool:
    """Whether Windows will run the PerfFloat value at sign-in (R10)."""
    return stored() is not None and approved()


def can_start(cmd: str) -> bool:
    """Whether `cmd` can start: its program file exists and, for `"<python>" -m <module>`,
    that Python finds the module as at sign-in, without PYTHONPATH (ISS-058). A check that
    fails or does not answer in CHECK_S is logged and counts as cannot."""
    program, _, rest = cmd[1:].partition('"') if cmd.startswith('"') else cmd.partition(" ")
    if not Path(program).is_file():
        return False
    match rest.split():
        case ["-m", module]:
            pass
        case _:
            return True
    env = {k: v for k, v in os.environ.items() if k.upper() != "PYTHONPATH"}
    try:
        done = subprocess.run(
            [program, "-c", FIND, module],
            env=env,
            cwd=Path.home(),
            capture_output=True,
            timeout=CHECK_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        log.warning("autostart: could not check %s: %s", cmd, err)
        return False
    return done.returncode == 0


def fix_stale() -> None:
    """At start: point a PerfFloat Run value that cannot start (the .exe moved) at this program,
    when this one can. Task Manager's flag is left as the owner set it (R10). Failures are
    logged, never raised."""
    old, new = stored(), command()
    if old is None or old == new or can_start(old):
        return
    if not can_start(new):
        log.warning("autostart: entry %s cannot start, nor can %s", old, new)
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, new)
    except OSError as err:
        log.warning("autostart: could not fix the entry %s: %s", old, err)
        return
    log.info("autostart: entry %s could not start, now %s", old, new)


def _clear_off_flag() -> None:
    """Remove a Task Manager "off" flag, so the Run value really runs.

    Raises OSError when Windows refuses; `enable` catches it.
    """
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, NAME)
    except FileNotFoundError:
        log.debug("autostart: no Task Manager flag")


def enable(on: bool) -> bool:
    """Write (`on`, clearing a Task Manager "off") or remove the Run value; False, logged, when
    Windows refuses."""
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if on:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command())
            else:
                winreg.DeleteValue(key, NAME)
        if on:
            _clear_off_flag()
    except FileNotFoundError:  # only DeleteValue: the key itself is created when missing
        log.info("autostart: already off")
    except OSError as err:
        log.warning("autostart: could not turn %s: %s", "on" if on else "off", err)
        return False
    log.info("autostart: %s", "on" if on else "off")
    return True
