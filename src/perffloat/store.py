"""Store: where PerfFloat's files live, and reading and writing them safely.

Purpose: files live in %LOCALAPPDATA%\\PerfFloat. A save writes a temporary file then
swaps it in, so a crash never leaves half a file. A damaged file is renamed `.bad` and
logged; a file that cannot be written is logged and the program goes on. A `JsonFile`,
held by the code that loads it, never saves over a file it could not read. Imports nothing
from the project.
"""

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


def app_dir() -> Path:
    """%LOCALAPPDATA%\\PerfFloat (not created here)."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "PerfFloat"


def log_path() -> Path:
    """%LOCALAPPDATA%\\PerfFloat\\perffloat.log."""
    return app_dir() / "perffloat.log"


def load_json(name: str) -> dict[str, object] | None:
    """The JSON object saved as `name`, or None when missing, unreadable or damaged.

    A damaged file (bad text, bad JSON, not an object) is renamed `<name>.bad`, replacing
    an older copy, and logged. A file that cannot be read or renamed is logged and left there.
    """
    path = app_dir() / name
    try:
        text = path.read_text(encoding="utf-8-sig")  # also reads a file saved with a BOM
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        data: object = None
    except OSError as err:
        log.warning("store: %s not read: %s", name, err)
        return None
    else:
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):  # RecursionError: absurdly deep nesting
            data = None
    if isinstance(data, dict):
        return data
    _set_aside(name)
    return None


def _set_aside(name: str) -> None:
    """Rename the damaged file `name` to `<name>.bad` (logged either way)."""
    path = app_dir() / name
    bad = path.with_name(name + ".bad")
    try:
        path.replace(bad)
    except OSError as err:
        log.warning("store: %s damaged, could not keep it as %s: %s", name, bad.name, err)
        return
    log.warning("store: %s damaged, kept as %s", name, bad.name)


class JsonText(str):
    """JSON already written as text, saved as it is (a history made one metric at a time,
    ISS-067)."""


def save_json(name: str, data: object) -> bool:
    """Save `data` as JSON in `name` (a `JsonText` as it is), all or nothing; True when
    written. A write error is logged, not raised.

    Raises TypeError if `data` cannot be written as JSON (a programming error, not hidden).
    """
    path = app_dir() / name
    tmp = path.with_name(name + ".tmp")
    text = data if isinstance(data, JsonText) else json.dumps(data, indent=1)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())  # the data is on disk before the swap
        os.replace(tmp, path)
    except OSError as err:
        log.warning("store: %s not saved: %s", name, err)
        return False
    return True


def _still_there(path: Path) -> bool:
    """Whether `path` exists; True when Windows cannot tell (better left alone)."""
    try:
        path.stat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


class JsonFile:
    """One of PerfFloat's files, loaded at start and saved later by the code that holds it.

    A file still there after a failed load (unreadable, or damaged and not renamed) is never
    saved over in this run, so the user's file is not replaced by defaults (ISS-034). The
    record lives in this object, not in the module (ISS-052).
    """

    def __init__(self, name: str, tell_once: bool = False) -> None:
        """`name` in `app_dir()`; with `tell_once` a refused save is logged the first time only,
        for a file saved every minute (ISS-055)."""
        self.name = name
        self.kept_away = False  # True: never saved over in this run
        self._tell_once = tell_once
        self._told = False

    def load(self) -> dict[str, object] | None:
        """`load_json(name)`; a file it could not read or set aside is kept away from saves."""
        data = load_json(self.name)
        # Missing, or damaged and renamed .bad, the file is gone; unreadable, it is still there.
        self.kept_away = data is None and _still_there(app_dir() / self.name)
        return data

    def set_aside(self) -> None:
        """Keep the file as `.bad` (its reader rejected what it holds); if it cannot be renamed
        it is kept away from saves."""
        _set_aside(self.name)
        self.kept_away = _still_there(app_dir() / self.name)

    def save(self, data: object) -> bool:
        """`save_json(name, data)` unless the file is kept away (logged); True when written.

        Raises TypeError if `data` cannot be written as JSON.
        """
        if self.kept_away:
            if not (self._tell_once and self._told):
                log.warning(
                    "store: %s not saved: it could not be read at start, it is left as it is",
                    self.name,
                )
            self._told = True
            return False
        return save_json(self.name, data)
