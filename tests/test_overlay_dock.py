"""Tests for the bar's dock button and the overlay's docked state (R6, R7, R8).

Purpose: prove the dock button docks the bar and undocks it, that any refusal leaves a floating
bar, and that undocking gives back always-on-top and no taskbar button. Most tests fake
`dock.Dock`; the live test docks into this PC's real taskbar and always gives the room back.
"""

import logging
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import dock, settings, winutil
from perffloat.history import History
from perffloat.ui import overlay, views
from test_overlay import INFOS, click, frame

log = logging.getLogger("perffloat.tests")


@pytest.fixture(scope="module", autouse=True)
def dpi_aware() -> None:
    """Real pixels, as app.py sets before its first window (docking needs them)."""
    winutil.enable_dpi_awareness()


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test unless the test closed it."""
    r = tk.Tk()
    r.withdraw()
    yield r
    try:
        r.destroy()
    except tk.TclError as err:  # already closed by Overlay.close
        log.info("root already destroyed: %s", err)


class FakeDock:
    """Stands in for `dock.Dock`: says `answer` to dock() and writes each call to `calls`."""

    answer = True
    calls: list[str] = []
    widths: list[int] = []

    def __init__(self, _win: tk.Toplevel, width: int) -> None:
        """Remember the strip width asked for."""
        FakeDock.widths.append(width)
        self.docked = False

    def dock(self) -> bool:
        """Dock, or refuse as told."""
        FakeDock.calls.append("dock")
        self.docked = FakeDock.answer
        return self.docked

    def undock(self) -> None:
        """Float again."""
        FakeDock.calls.append("undock")
        self.docked = False


def taskbar(room: int = 1000, high: int = 40) -> dock.Taskbar:
    """A bottom taskbar `high` px high whose free space is `room` px wide (dock.room)."""
    tray = (1700, 1080 - high, 1920, 1080)
    task_list = (1700 - 2 * room, 1080 - high, 1700, 1080)
    return dock.Taskbar(0, (0, 1080 - high, 1920, 1080), 0, task_list, tray, dock.EDGE_BOTTOM)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> type[FakeDock]:
    """`dock.Dock` faked, docking allowed (`.answer = False` refuses), on a faked taskbar with
    room for a one-line bar."""
    FakeDock.answer, FakeDock.calls, FakeDock.widths = True, [], []
    monkeypatch.setattr(dock, "Dock", FakeDock)
    monkeypatch.setattr(dock, "find_taskbar", taskbar)
    return FakeDock


def bar(root: tk.Tk, **kept: object) -> overlay.Overlay:
    """An overlay in bar mode (with any kept settings), its saves counted in `o.saves`."""
    s = settings.defaults(INFOS)
    s.mode = "bar"
    for key, value in kept.items():
        setattr(s, key, value)
    o = overlay.Overlay(root, s, INFOS, History(3600), lambda: {"cpu": 10.0, "ram": 50.0})
    o.saves = 0  # type: ignore[attr-defined]

    def save() -> None:
        """Count the save."""
        o.saves += 1  # type: ignore[attr-defined]

    o.save = save
    root.update()
    return o


def press(root: tk.Tk, o: overlay.Overlay, name: str) -> None:
    """Show the bar's buttons, click `name`, let Tk run what it booked."""
    o.canvas.event_generate("<Enter>", x=1, y=1)
    click(o, o.buttons[name][1])
    root.update()


def dock_colour(o: overlay.Overlay) -> str:
    """The dock button's glyph colour."""
    return str(o.canvas.itemcget(o.buttons["dock"][1], "fill"))


def test_bar_buttons_mode_pin_dock_close_r6(root: tk.Tk) -> None:
    """R6, R7: the bar's buttons are mode, pin, dock and close, left to right."""
    o = bar(root)
    lefts = {name: o.canvas.coords(o.buttons[name][0])[0] for name in o.buttons}
    assert sorted(lefts, key=lefts.__getitem__) == ["mode", "pin", "dock", "close"]


def test_dock_button_docks_and_undocks_r7(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R7: the dock button docks the bar (strip as wide as the window), blue and saved; pressed
    again it undocks, grey and saved, and always-on-top is set back."""
    o = bar(root)
    width = o.win.winfo_reqwidth()
    assert dock_colour(o) == views.SECONDARY
    press(root, o, "dock")
    assert o.docking.docked
    assert o.settings.docked
    assert fake.widths == [width]
    assert dock_colour(o) == views.ACTIVE
    assert o.saves == 1  # type: ignore[attr-defined]
    topmost: list[tuple[int, bool]] = []
    monkeypatch.setattr(winutil, "set_topmost", lambda h, on: topmost.append((h, on)) or True)
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.settings.docked
    assert fake.calls == ["dock", "undock"]
    assert dock_colour(o) == views.SECONDARY
    assert o.saves == 2  # type: ignore[attr-defined]
    assert topmost == [(frame(o), True)]


def test_refused_dock_leaves_floating_bar_r8(root: tk.Tk, fake: type[FakeDock]) -> None:
    """R8: when docking is refused the bar floats where it was, not docked, button not blue."""
    fake.answer = False
    o = bar(root)
    place = (o.win.winfo_x(), o.win.winfo_y())
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.settings.docked
    assert (o.win.winfo_x(), o.win.winfo_y()) == place
    assert dock_colour(o) != views.ACTIVE
    assert winutil.is_topmost(frame(o))


def test_no_taskbar_leaves_floating_bar_r8(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R8: with no taskbar found the real Dock says no (logged): the bar floats, not docked."""
    caplog.set_level(logging.INFO, "perffloat.dock")
    monkeypatch.setattr(dock.user32, "FindWindowW", lambda *_: None)
    o = bar(root)
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.settings.docked
    assert [r.getMessage() for r in caplog.records if r.name == "perffloat.dock"] == [
        "dock: taskbar parts not found ([None, None, None]), the bar floats"
    ]


@pytest.fixture
def live(root: tk.Tk) -> Iterator[overlay.Overlay]:
    """A bar on this PC's real taskbar; afterwards the task buttons always get their room back,
    even when an assert failed (ISS-008)."""
    o = bar(root)
    try:
        yield o
    finally:
        o.docking.undock()
        now = dock.find_taskbar()
        if now is not None:
            dock._fit_buttons(now, now.tray[0])


def test_live_dock_button_docks_into_the_taskbar_r7(live: overlay.Overlay) -> None:
    """R7, R1, R9 (live): the button puts the bar into the strip left of the tray and the task
    buttons end before it; pressed again the bar floats where it was, on top, no taskbar button,
    and the task buttons have their room back."""
    o, root = live, live.root
    taskbar = dock.find_taskbar()
    assert taskbar is not None
    slot = dock.strip(taskbar.task_list, taskbar.tray, taskbar.edge, o.win.winfo_reqwidth())
    assert slot is not None
    before = dock.window_rect(frame(o))
    press(root, o, "dock")
    assert o.docking.docked
    assert dock.user32.IsChild(taskbar.hwnd, frame(o))
    assert dock.window_rect(frame(o)) == slot
    assert dock.window_rect(taskbar.task_switch)[2] <= slot[0]
    press(root, o, "dock")
    assert not o.docking.docked
    assert dock.window_rect(frame(o)) == before
    assert dock.window_rect(taskbar.task_switch) == taskbar.task_list
    assert winutil.is_topmost(frame(o))
    style = winutil.user32.GetWindowLongW(frame(o), winutil.GWL_EXSTYLE)
    assert style & winutil.WS_EX_TOOLWINDOW


def test_docked_drag_does_not_move_or_save_iss062(root: tk.Tk, fake: type[FakeDock]) -> None:
    """ISS-062: while docked the window's x/y are the taskbar's: a drag moves nothing and saves
    no place."""
    o = bar(root)
    press(root, o, "dock")
    saves = o.saves  # type: ignore[attr-defined]
    place = (o.win.winfo_x(), o.win.winfo_y())
    o.canvas.event_generate("<ButtonPress-1>", x=5, y=5, rootx=place[0] + 5, rooty=place[1] + 5)
    o.canvas.event_generate("<B1-Motion>", x=45, y=15, rootx=place[0] + 45, rooty=place[1] + 15)
    o.canvas.event_generate("<ButtonRelease-1>", x=45, y=15)
    root.update()
    assert (o.win.winfo_x(), o.win.winfo_y()) == place
    assert (o.settings.x, o.settings.y) == (100, 100)
    assert o.saves == saves  # type: ignore[attr-defined]


def test_docked_rebuild_undocks_first_and_docks_again_iss062(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-062: a settings change while docked undocks before the window is placed (never a
    taskbar place clamped as a screen place), docks again after; x/y stay the floating place."""
    o = bar(root)
    press(root, o, "dock")
    place = o._place
    monkeypatch.setattr(o, "_place", lambda: fake.calls.append("place") or place())
    o.apply()
    root.update()
    assert fake.calls == ["dock", "undock", "place", "dock"]
    assert o.docking.docked
    assert o.settings.docked
    assert (o.settings.x, o.settings.y) == (100, 100)


def test_close_while_docked_undocks_and_keeps_docked_iss062(
    root: tk.Tk, fake: type[FakeDock]
) -> None:
    """ISS-062, R14: closing while docked saves docked with the floating place, then undocks
    (task buttons get their room back) before the window goes."""
    o = bar(root)
    press(root, o, "dock")
    saved: list[tuple[bool, int, int]] = []
    o.save = lambda: saved.append((o.settings.docked, o.settings.x, o.settings.y))
    o.close()
    root.update()
    assert saved == [(True, 100, 100)]
    assert fake.calls == ["dock", "undock"]
    assert not o.docking.docked


def test_restart_docked_docks_again_iss062(root: tk.Tk, fake: type[FakeDock]) -> None:
    """R7, ISS-062 (owner: dock again): a bar closed while docked is docked again at start."""
    o = bar(root, docked=True)
    assert o.docking.docked
    assert o.settings.docked
    assert fake.widths == [o.win.winfo_reqwidth()]


def test_restart_docked_refused_opens_floating_r8(root: tk.Tk, fake: type[FakeDock]) -> None:
    """R8: closed docked, but docking is refused at start: a floating bar at the kept place,
    no longer marked docked."""
    fake.answer = False
    o = bar(root, docked=True, x=300, y=200)
    assert not o.docking.docked
    assert not o.settings.docked
    assert (o.win.winfo_x(), o.win.winfo_y()) == (300, 200)


def test_restart_docked_in_full_mode_floats(root: tk.Tk, fake: type[FakeDock]) -> None:
    """Only the bar docks: marked docked but started in full mode, the window floats."""
    o = bar(root, docked=True, mode="full")
    assert not o.docking.docked
    assert not o.settings.docked
    assert fake.calls == []


def test_mode_change_while_docked_undocks(root: tk.Tk, fake: type[FakeDock]) -> None:
    """Leaving bar mode while docked undocks first: the next mode floats, not docked."""
    o = bar(root)
    press(root, o, "dock")
    press(root, o, "mode")
    assert o.settings.mode == "full"
    assert fake.calls == ["dock", "undock"]
    assert not o.docking.docked
    assert not o.settings.docked


def test_fullscreen_while_docked_stays_docked_iss075(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-075: while docked the fullscreen watch leaves the bar alone (the taskbar is behind
    a fullscreen app anyway); undocked, it hides the bar again."""
    monkeypatch.setattr(winutil, "fullscreen_app_on_screen", lambda _h: True)
    o = bar(root)
    press(root, o, "dock")
    o.fullscreen.look()
    root.update()
    assert o.docking.docked
    assert winutil.user32.IsWindowVisible(frame(o))
    press(root, o, "dock")
    o.fullscreen.look()
    root.update()
    assert not winutil.user32.IsWindowVisible(frame(o))


def narrow(monkeypatch: pytest.MonkeyPatch, o: overlay.Overlay, high: int = 200) -> int:
    """Fake a taskbar `high` px high with 1 px too little room for `o`'s one-line bar; returns
    the one-line width."""
    one = o.win.winfo_reqwidth()
    monkeypatch.setattr(dock, "find_taskbar", lambda: taskbar(one - 1, high))
    return one


def test_narrow_taskbar_docks_on_two_lines_iss076(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-076, R7: too narrow for the one-line bar but high enough for two lines: the bar docks
    on two lines (its two entries one above the other), as wide as the two-line bar; undocked,
    it is one line again."""
    o = bar(root)
    one = narrow(monkeypatch, o)
    press(root, o, "dock")
    assert o.docking.docked
    assert o.docking.two_lines
    cpu, ram = (o.canvas.bbox(e.pct) for e in o.view.rows)
    assert cpu[3] <= ram[1]
    assert fake.widths == [o.win.winfo_reqwidth()]
    assert fake.widths[0] < one
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.docking.two_lines
    assert o.win.winfo_reqwidth() == one


def test_two_lines_taller_than_taskbar_floats_r8(
    root: tk.Tk,
    fake: type[FakeDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R8: too narrow for one line and too low for two: a one-line floating bar, logged."""
    caplog.set_level(logging.INFO, "perffloat.ui.docking")
    o = bar(root)
    one = narrow(monkeypatch, o, high=10)
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.settings.docked
    assert not o.docking.two_lines
    assert o.win.winfo_reqwidth() == one
    assert fake.widths == []
    [line] = [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.docking"]
    assert line.startswith("dock: the bar needs ")
    assert line.endswith(" px of height on two lines, the taskbar has 10 px, the bar floats")


def test_two_line_dock_refused_back_to_one_line_r8(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R8: docking refuses the two-line bar: back to the one-line floating bar."""
    fake.answer = False
    o = bar(root)
    one = narrow(monkeypatch, o)
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.settings.docked
    assert not o.docking.two_lines
    assert o.win.winfo_reqwidth() == one
    assert len(fake.widths) == 1
    assert fake.widths[0] < one
