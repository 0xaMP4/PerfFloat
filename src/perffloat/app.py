"""Start-up and shut-down of PerfFloat.

Purpose: set up logging, read this PC's metrics, the saved settings and history, and show the
overlay until it is closed. With --log-samples every reading is also logged (rounded).
"""

import argparse
import hashlib
import logging
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tkinter import messagebox
from types import TracebackType

from perffloat import autostart, counters, metrics, settings, store, texts, winutil
from perffloat.history import History
from perffloat.metrics import MetricInfo
from perffloat.store import log_path
from perffloat.texts import t
from perffloat.ui.overlay import Overlay, Sample

log = logging.getLogger(__name__)
HISTORY_EVERY_MS = 60_000  # the history is saved this often, and on close
TK_TRIES = 3
TK_PAUSE_S = 0.2


def setup_logging(path: Path) -> logging.Handler:
    """Send log records to a rotating file (1 MB x 2), creating its folder.

    Raises OSError when the folder or the file cannot be created; `main` catches it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    return handler


def logged(sample: Sample) -> Sample:
    """`sample`, also logging each reading rounded (--log-samples, the Task Manager check)."""

    def read() -> dict[str, float | None]:
        """Read, log and pass on one sample."""
        values = sample()
        log.info("sample %s", {k: v if v is None else round(v) for k, v in values.items()})
        return values

    return read


def tk_root() -> tk.Tk:
    """A new Tk root, tried TK_TRIES times, each failure logged: Windows can briefly fail to
    read one of Tcl's files (S05c, ISS-020).

    Raises tk.TclError when the last try fails too.
    """
    for attempt in range(1, TK_TRIES):
        try:
            return tk.Tk()
        except tk.TclError as error:
            log.warning(
                "Tk start failed (try %d of %d), trying again: %s", attempt, TK_TRIES, error
            )
            time.sleep(TK_PAUSE_S)
    try:
        return tk.Tk()
    except tk.TclError as error:
        log.warning("Tk start failed (try %d of %d), giving up: %s", TK_TRIES, TK_TRIES, error)
        raise


def show_error(title: str, text: str) -> None:
    """Tk's error box, or Windows' own when Tk cannot open one (it needs a Tk root, ISS-020)."""
    try:
        messagebox.showerror(title, text)
    except tk.TclError as error:
        log.warning("error box could not open with Tk, using the Windows one: %s", error)
        winutil.message_box(title, text)


class RamOnly:
    """Stands in for `counters.CounterReader` when PDH cannot open: RAM is read, the rest is
    n/a (owner's choice, ISS-047)."""

    def __enter__(self) -> "RamOnly":
        """Open nothing."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Close nothing."""

    def read(self) -> counters.RawReading:
        """RAM alone."""
        return counters.RawReading(None, {}, {}, counters.read_ram())


def open_counters() -> counters.CounterReader | RamOnly:
    """The performance counters, or RAM alone (logged) when PDH cannot open (ISS-047)."""
    try:
        return counters.CounterReader()
    except OSError as error:
        log.warning("performance counters could not open, only RAM is read: %s", error)
        return RamOnly()


def top_right(o: Overlay) -> None:
    """Put a first start's window at the top-right of the main screen (BRIEF, ISS-061)."""
    win = o.win
    # No update_idletasks here: it would run the first tick early; `_place` measured it at start.
    rects = winutil.screens() or [(0, 0, win.winfo_screenwidth(), win.winfo_screenheight())]
    _, top, right, _ = rects[0]
    o.settings.x, o.settings.y = right - win.winfo_reqwidth(), top
    win.geometry(f"+{o.settings.x}+{o.settings.y}")


def write_history(file: store.JsonFile, text: store.JsonText, took: list[float]) -> None:
    """Write the text of a save in steps, in a thread: a busy disk can hold the write for a
    second (ISS-067), and writing lets go of Python's lock, so the overlay goes on."""
    began = time.perf_counter()
    try:
        saved = file.save(text)
    except Exception:  # the .exe has no console: threading.excepthook's print is lost
        log.exception("history save failed")  # ISS-100; the next timed save still runs
        return
    if saved:
        spent, longest = sum(took) + time.perf_counter() - began, max(took)
        log.info("history saved in %d ms, in steps of at most %d ms", spent * 1e3, longest * 1e3)


def history_saves(
    root: tk.Tk, history: History, file: store.JsonFile
) -> tuple[Callable[[], None], Callable[[], None]]:
    """The history's two saves: all at once (on close) and in steps (every minute)."""
    turn = [0]  # bumped by every history save: an older save in steps stops (ISS-067)
    writing: list[threading.Thread] = []  # the save in steps' write, while it may run

    def history_text(parts: list[str]) -> store.JsonText:
        """The history file's text from the metrics' `History.json_of` parts."""
        return store.JsonText('{"series": {' + ", ".join(parts) + "}}")

    def save_history() -> None:
        """Save the whole history now (on close), logging the time taken (ISS-025)."""
        turn[0] += 1
        wait_for_write()
        began = time.perf_counter()
        if file.save(history_text([history.json_of(m) for m in history.ids()])):
            log.info("history saved in %d ms", (time.perf_counter() - began) * 1000)

    def save_in_steps() -> None:
        """Save the history one metric per idle moment, so the overlay keeps drawing between
        steps (worst case 0.3 s in all, ISS-067). The text is made on the Tk thread, as `add`
        runs (`json.dumps` holds Python's lock: a thread would not help); only `write` is not."""
        turn[0] += 1
        mine, todo, parts, took = turn[0], history.ids(), [], []

        def step() -> None:
            """Turn one metric into text; the last step writes the file."""
            if turn[0] != mine:
                return  # a newer save came: it holds newer points
            began = time.perf_counter()
            if todo:
                parts.append(history.json_of(todo.pop(0)))
                took.append(time.perf_counter() - began)
                root.after_idle(step)
            else:
                wait_for_write()
                text = history_text(parts)
                took.append(time.perf_counter() - began)
                writing.append(
                    threading.Thread(target=write_history, args=(file, text, took), name="history")
                )
                writing[-1].start()

        root.after_idle(step)

    def wait_for_write() -> None:
        """Wait for a write still running: two writes never share history.json.tmp."""
        while writing:
            writing.pop().join()

    return save_history, save_in_steps


def build_window(sample: Sample, infos: list[MetricInfo]) -> Overlay:
    """The overlay over a hidden root, from the saved settings and history.

    Raises tk.TclError when Tk cannot start (no display, ISS-020); `main` catches it.
    """
    root = tk_root()
    root.withdraw()  # the overlay is a Toplevel, so a docked bar can be rebuilt (TRIALS.md Dock)
    settings_file = store.JsonFile("settings.json")  # it keeps the "do not save over" record
    saved_settings = settings_file.load()
    s = settings.from_dict(saved_settings or {}, infos)
    texts.choose(s.language)  # before the first window with text (ADR 0005)
    keep = settings.history_keep(s)
    history_file = store.JsonFile("history.json", tell_once=True)  # saved every minute
    began = time.perf_counter()
    saved = history_file.load()
    # Wall clock, as the tick loop uses: monotonic time restarts at boot (ISS-023).
    history = History(keep) if saved is None else History.from_dict(saved, time.time(), keep)
    if history.damaged:
        history_file.set_aside()  # kept as .bad before a save replaces it (R17, ISS-033)
    log.info("history loaded in %d ms", (time.perf_counter() - began) * 1000)

    def save() -> None:
        """Save the settings after a change (an unreadable file is left alone, ISS-034)."""
        settings_file.save(settings.to_dict(s))

    save_history, save_in_steps = history_saves(root, history, history_file)

    def every_minute() -> None:
        """Save the history, so a Windows shut-down loses at most a minute of it (R15)."""
        root.after(HISTORY_EVERY_MS, every_minute)  # first: an error below cannot stop it
        save_in_steps()

    overlay = Overlay(root, s, infos, history, sample)
    overlay.save = save
    overlay.save_history = save_history
    if saved_settings is None:  # first start, or the file was damaged: defaults
        top_right(overlay)
    root.after(HISTORY_EVERY_MS, every_minute)
    return overlay


def copy_lock_name() -> str:
    """The one-copy lock's name: one per data folder, so a copy using other files (the tests'
    .exe) still runs (ISS-069)."""
    folder = str(store.app_dir()).lower().encode("utf-8")
    return "Local\\PerfFloat-" + hashlib.sha256(folder).hexdigest()[:16]


def options(argv: list[str] | None) -> argparse.Namespace:
    """Read the command line; unknown arguments, and a line argparse would quit on
    (`--log-samples=1`), are logged and ignored: the .exe has no console (ISS-015)."""
    parser = argparse.ArgumentParser(prog="perffloat", add_help=False)  # -h would quit too
    parser.add_argument("--log-samples", action="store_true", help="log every metric each second")
    try:
        args, unknown = parser.parse_known_args(argv)
    except SystemExit:
        log.warning(
            "command line not understood, ignored: %s", sys.argv[1:] if argv is None else argv
        )
        return argparse.Namespace(log_samples=False)
    if unknown:
        log.warning("unknown arguments ignored: %s", unknown)
    return args


def main(argv: list[str] | None = None) -> None:
    """Run PerfFloat until its window is closed."""
    path = log_path()
    has_log_file = True
    try:
        setup_logging(path)
    except OSError as err:
        has_log_file = False
        log.warning("no log file, going on without it: %s (%s)", path, err)
    log.info("PerfFloat start")
    lock = winutil.first_copy(copy_lock_name())
    if lock is None:  # autostart and a manual start: two copies would spoil each other's files
        log.info("PerfFloat already runs for these files: this copy closes")
        return
    try:
        autostart.fix_stale()  # the .exe may have moved since "start with Windows" was set
        log_samples = options(argv).log_samples
        with open_counters() as reader:
            infos = metrics.detect(counters.list_drives(), counters.list_gpus())
            log.info("metrics: %s", [f"{i.id} {i.label}" for i in infos])
            winutil.enable_dpi_awareness()  # before the first window, for sharp text and docking

            def sample() -> dict[str, float | None]:
                """One reading of every metric of this PC."""
                return metrics.to_sample(reader.read(), infos)

            build_window(logged(sample) if log_samples else sample, infos).root.mainloop()
    except Exception as err:
        log.exception("PerfFloat stopped on an error")
        # Without a log file there is nothing to point to: the box carries the error itself.
        more = (
            t("error_details", path=str(path))
            if has_log_file
            else t("error_no_log", error=f"{type(err).__name__}: {err}")
        )
        show_error(t("error_title"), f"{t('error_stopped')}\n{more}")
        raise
    finally:
        winutil.release(lock)
    log.info("PerfFloat stop")
