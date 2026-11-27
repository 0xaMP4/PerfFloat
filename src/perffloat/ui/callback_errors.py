"""Log an error raised in a Tk callback once, with its traceback.

Purpose: Tk only prints callback errors, which a program with no console loses; this logs each
distinct one once. Moved out of overlay.py (S13b: that file is at its size limit).
"""

import logging
from types import TracebackType

log = logging.getLogger("perffloat.ui.overlay")  # the logger these lines always came from


class OnceLog:
    """A `report_callback_exception` for a Tk root: logs each distinct error once."""

    def __init__(self) -> None:
        """Nothing logged yet."""
        self.seen: set[str] = set()

    def __call__(
        self, kind: type[BaseException], error: BaseException, tb: TracebackType | None
    ) -> None:
        """Log an error raised in a Tk callback with its traceback, once per distinct error."""
        key = f"{kind.__name__}: {error}"
        if key in self.seen:
            return
        # shortcut: never forgets; an error whose text changes each time is logged each time.
        self.seen.add(key)
        log.error(
            "error in a window callback (later repeats not logged): %s",
            key,
            exc_info=(kind, error, tb),
        )
