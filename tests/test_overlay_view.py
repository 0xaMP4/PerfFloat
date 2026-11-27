"""Tests for the dock button in every view and the view undocking brings back (R7, R8, R14).

Purpose: prove the full and compact headers' dock button docks the bar, that the dock button's
undock opens the view it was pressed in, saved for restarts, that a refused dock goes back to
that view, and that every other way out of the dock leaves a floating bar. Uses the faked dock
of tests/test_overlay_dock.py.
"""

import json
import logging
import tkinter as tk

import pytest

from perffloat import dock, settings
from perffloat.history import History
from perffloat.ui import overlay, views
from test_overlay import INFOS
from test_overlay_dock import FakeDock, bar, fake, live, press, root, taskbar

__all__ = ["fake", "live", "root"]  # pytest fixtures used by name


def test_undock_close_reload_opens_the_same_view_r14_iss089(
    root: tk.Tk, fake: type[FakeDock]
) -> None:
    """R14: dock from the compact header, undock (compact), close: the saved file reloads into
    compact and a new overlay opens in the compact view."""
    o = bar(root, mode="compact")
    press(root, o, "dock")
    press(root, o, "dock")
    assert o.settings.mode == "compact"
    saved: list[str] = []
    o.save = lambda: saved.append(json.dumps(settings.to_dict(o.settings)))
    o.close()
    root.update()
    s = settings.from_dict(json.loads(saved[-1]), INFOS)
    assert (s.mode, s.view) == ("compact", "compact")
    again = tk.Tk()
    again.withdraw()
    try:
        o2 = overlay.Overlay(again, s, INFOS, History(3600), lambda: {"cpu": 1.0, "ram": 2.0})
        again.update()
        assert isinstance(o2.view, views.CompactView)
    finally:
        again.destroy()


def test_restart_docked_undock_opens_saved_view_iss062_iss089(
    root: tk.Tk, fake: type[FakeDock]
) -> None:
    """ISS-062, ISS-089: a bar closed docked is docked again at start; its next undock opens the
    saved view, though no graph view was on screen in this run."""
    o = bar(root, docked=True, view="compact")
    assert o.docking.docked
    press(root, o, "dock")
    assert not o.docking.docked
    assert o.settings.mode == "compact"
    assert isinstance(o.view, views.CompactView)


def test_settings_without_view_load_bar_iss089(caplog: pytest.LogCaptureFixture) -> None:
    """A settings.json saved before F02 has no `view`: "bar" (only the bar docked then, owner
    S14c2 A), nothing logged about it."""
    d = settings.to_dict(settings.defaults(INFOS))
    del d["view"]
    d["mode"] = "compact"
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        s = settings.from_dict(d, INFOS)
    assert (s.mode, s.view) == ("compact", "bar")
    assert caplog.records == []


@pytest.mark.parametrize("value", ["x", "dock", 3])
def test_bad_view_refused_logged_iss089(value: object, caplog: pytest.LogCaptureFixture) -> None:
    """A bad `view` is refused like any bad setting, logged, "bar" used."""
    d = settings.to_dict(settings.defaults(INFOS))
    d["view"] = value
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        s = settings.from_dict(d, INFOS)
    assert s.view == "bar"
    assert [r.getMessage() for r in caplog.records] == [f"settings: view is {value!r}, using 'bar'"]


def test_view_bar_accepted_iss089(caplog: pytest.LogCaptureFixture) -> None:
    """S14c2: "bar" is a view now (docked from the bar, undocking gives the bar), nothing logged."""
    d = settings.to_dict(settings.defaults(INFOS))
    d["view"] = "bar"
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        s = settings.from_dict(d, INFOS)
    assert s.view == "bar"
    assert caplog.records == []


@pytest.mark.parametrize("mode", ["full", "compact"])
def test_header_dock_button_docks_as_the_bar_r7(
    mode: str, root: tk.Tk, fake: type[FakeDock]
) -> None:
    """R7, R9: the full and compact headers have mode, pin, dock, settings, close; their dock
    button docks the bar (only the bar fits in the taskbar), `view` = where it was pressed,
    saved, the button blue in the docked bar."""
    o = bar(root, mode=mode)
    lefts = {name: o.canvas.coords(o.buttons[name][0])[0] for name in o.buttons}
    assert sorted(lefts, key=lefts.__getitem__) == ["mode", "pin", "dock", "settings", "close"]
    press(root, o, "dock")
    assert o.docking.docked
    assert o.settings.docked
    assert (o.settings.mode, o.settings.view) == ("bar", mode)
    assert isinstance(o.view, views.BarView)
    assert o.saves == 1  # type: ignore[attr-defined]
    assert o.canvas.itemcget(o.buttons["dock"][1], "fill") == views.ACTIVE


def test_bar_dock_button_sets_view_bar_r7(root: tk.Tk, fake: type[FakeDock]) -> None:
    """R7: docked from the bar, `view` is "bar", whatever was saved before (owner, S14c2 A)."""
    o = bar(root, view="compact")
    press(root, o, "dock")
    assert o.docking.docked
    assert o.settings.view == "bar"


@pytest.mark.parametrize("mode", ["full", "compact"])
def test_no_taskbar_header_dock_goes_back_to_its_view_r8(
    mode: str, root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R8: no taskbar found (the real Dock says why): the view the button was pressed in comes
    back, floating, not docked."""
    caplog.set_level(logging.INFO, "perffloat.dock")
    monkeypatch.setattr(dock.user32, "FindWindowW", lambda *_: None)
    o = bar(root, mode=mode)
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.settings.docked
    assert (o.settings.mode, o.settings.view) == (mode, mode)
    assert not isinstance(o.view, views.BarView)
    assert [r.getMessage() for r in caplog.records if r.name == "perffloat.dock"] == [
        "dock: taskbar parts not found ([None, None, None]), the bar floats"
    ]


def test_too_low_taskbar_from_full_goes_back_to_full_r8(
    root: tk.Tk,
    fake: type[FakeDock],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R8: too narrow for one line and too low for two: the full view comes back, logged."""
    caplog.set_level(logging.INFO, "perffloat.ui.docking")
    monkeypatch.setattr(dock, "find_taskbar", lambda: taskbar(1, 10))
    o = bar(root, mode="full")
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.docking.two_lines
    assert o.settings.mode == "full"
    assert isinstance(o.view, views.FullView)
    assert fake.widths == []
    [line] = [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.docking"]
    assert line.endswith(" px of height on two lines, the taskbar has 10 px, the bar floats")


def test_failed_dock_step_from_compact_goes_back_to_compact_r8(
    root: tk.Tk, fake: type[FakeDock]
) -> None:
    """R8: a dock step fails (Dock.dock() says no): the compact view comes back, floating, saved
    not docked."""
    fake.answer = False
    o = bar(root, mode="compact")
    press(root, o, "dock")
    assert fake.calls == ["dock"]
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.settings.mode == "compact"
    assert isinstance(o.view, views.CompactView)
    assert o.saves == 1  # type: ignore[attr-defined]


def test_refused_dock_stays_a_bar_iss089(root: tk.Tk, fake: type[FakeDock]) -> None:
    """Docking refused, the dock button pressed in the bar: a floating bar. Pressing it in the
    bar sets `view` to "bar" (S14c2), so the preset "compact" plays no part: a refusal from a
    header is test_no_taskbar_header_dock_goes_back_to_its_view_r8 and the two after it."""
    fake.answer = False
    o = bar(root, view="compact")
    press(root, o, "dock")
    assert not o.docking.docked
    assert o.settings.mode == "bar"


def test_strip_gone_stays_a_bar_iss089(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R8: docked from the bar, the strip went away (check() undocked the window): a floating
    bar. Pressing dock in the bar sets `view` to "bar" (S14c2), so the preset "compact" plays no
    part: docked from compact is test_strip_gone_after_compact_dock_stays_a_bar_r8."""
    o = bar(root, view="compact")
    press(root, o, "dock")
    d = o.docking.dock
    assert d is not None
    monkeypatch.setattr(d, "check", lambda: True, raising=False)
    d.docked = False
    o.docking.watch()
    root.update()
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.settings.mode == "bar"


def test_no_taskbar_after_explorer_restart_stays_a_bar_iss089(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R8: docked from the bar, Explorer destroyed the window and no taskbar came back: a
    floating bar. Pressing dock in the bar sets `view` to "bar" (S14c2), so the preset "compact"
    plays no part: from compact, see test_explorer_restart_after_compact_dock_stays_a_bar_r8."""
    o = bar(root, view="compact")
    press(root, o, "dock")
    o.docking._lost()
    root.update()
    monkeypatch.setattr(dock, "find_taskbar", lambda: None)
    o.docking.waiting = 1
    o.docking.watch()
    root.update()
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.settings.mode == "bar"


def test_live_undock_full_view_gets_its_whole_height_iss089(live: overlay.Overlay) -> None:
    """Owner check (live): docked from the full header, the real undock moves the frame back to
    the bar's size behind Tk's back; the full view that comes back still gets its whole height,
    at its place."""
    o, root = live, live.root
    o.settings.mode = "full"
    o._rebuild()
    root.update()
    place = (o.win.winfo_x(), o.win.winfo_y())
    press(root, o, "dock")
    assert o.docking.docked
    press(root, o, "dock")
    assert o.settings.mode == "full"
    o.win.update_idletasks()
    assert (o.win.winfo_width(), o.win.winfo_height()) == (
        o.win.winfo_reqwidth(),
        o.win.winfo_reqheight(),
    )
    assert (o.win.winfo_x(), o.win.winfo_y()) == place


@pytest.mark.parametrize("mode", ["full", "compact", "bar"])
def test_dock_then_undock_gives_the_view_pressed_in_r7(
    mode: str, root: tk.Tk, fake: type[FakeDock]
) -> None:
    """R7 (owner S14c2 A): docked with the dock button of a view, undocked with it: that view
    floats again, not docked, saved."""
    o = bar(root, mode=mode)
    press(root, o, "dock")
    assert o.docking.docked
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.settings.mode == mode
    kind = {"full": views.FullView, "compact": views.CompactView, "bar": views.BarView}[mode]
    assert type(o.view) is kind
    assert o.saves == 2  # type: ignore[attr-defined]


def test_docked_from_compact_close_reload_undocks_to_compact_r14(
    root: tk.Tk, fake: type[FakeDock]
) -> None:
    """R14, ISS-062: docked from the compact header and closed docked: the saved file starts
    docked again, and its undock opens the compact view."""
    o = bar(root, mode="compact")
    press(root, o, "dock")
    saved: list[str] = []
    o.save = lambda: saved.append(json.dumps(settings.to_dict(o.settings)))
    o.close()
    root.update()
    s = settings.from_dict(json.loads(saved[-1]), INFOS)
    assert (s.mode, s.view, s.docked) == ("bar", "compact", True)
    again = tk.Tk()
    again.withdraw()
    try:
        o2 = overlay.Overlay(again, s, INFOS, History(3600), lambda: {"cpu": 1.0, "ram": 2.0})
        again.update()
        assert o2.docking.docked
        press(again, o2, "dock")
        assert not o2.docking.docked
        assert isinstance(o2.view, views.CompactView)
    finally:
        again.destroy()


def test_strip_gone_after_compact_dock_stays_a_bar_r8(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R8: docked from compact, then the strip went away (check() undocked the window): a
    floating bar, not the compact view."""
    o = bar(root, mode="compact")
    press(root, o, "dock")
    d = o.docking.dock
    assert d is not None
    monkeypatch.setattr(d, "check", lambda: True, raising=False)
    d.docked = False
    o.docking.watch()
    root.update()
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.settings.mode == "bar"
    assert isinstance(o.view, views.BarView)


def test_explorer_restart_after_compact_dock_stays_a_bar_r8(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R8: docked from compact, Explorer destroyed the window and no taskbar came back: a
    floating bar, not the compact view."""
    o = bar(root, mode="compact")
    press(root, o, "dock")
    o.docking._lost()
    root.update()
    monkeypatch.setattr(dock, "find_taskbar", lambda: None)
    o.docking.waiting = 1
    o.docking.watch()
    root.update()
    assert not o.docking.docked
    assert not o.settings.docked
    assert o.settings.mode == "bar"
    assert isinstance(o.view, views.BarView)


def compact_at_right_edge(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> tuple[overlay.Overlay, tuple[int, int]]:
    """A compact view flush with the right edge of a 1536 x 864 screen, where the wider bar
    does not fit, and its place."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [(0, 0, 1536, 864)])
    monkeypatch.setattr(overlay.winutil, "work_area", lambda screen: screen)
    o = bar(root, mode="compact")
    o.settings.x, o.settings.y = 1536 - o.win.winfo_reqwidth(), 100
    o._place()
    root.update()
    return o, (o.settings.x, o.settings.y)


def assert_at(o: overlay.Overlay, place: tuple[int, int]) -> None:
    """The compact view is on screen at `place`, which is also the saved one."""
    assert o.settings.mode == "compact"
    assert (o.settings.x, o.settings.y) == place
    assert (o.win.winfo_x(), o.win.winfo_y()) == place


@pytest.mark.parametrize("changed", [False, True])
def test_undock_reopens_compact_at_its_place_r14_iss109(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch, changed: bool
) -> None:
    """R14, ISS-109: dock from compact, undock: compact is back where it was, also after a
    settings change made while docked."""
    o, place = compact_at_right_edge(root, monkeypatch)
    compact_width = o.win.winfo_reqwidth()
    press(root, o, "dock")
    assert o.docking.docked
    assert o.win.winfo_reqwidth() > compact_width  # the bar needed another place
    if changed:
        o.apply()
        root.update()
    assert (o.settings.x, o.settings.y) == place
    press(root, o, "dock")
    assert_at(o, place)


def test_restart_docked_keeps_floating_place_r14_iss109(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R14, ISS-109: a start docked does not move the saved floating place to where the bar
    would fit."""
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [(0, 0, 1536, 864)])
    o = bar(root, docked=True, view="compact", x=1500, y=100)
    assert o.docking.docked
    assert (o.settings.x, o.settings.y) == (1500, 100)


def test_refused_dock_keeps_compact_place_r14(
    root: tk.Tk, fake: type[FakeDock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R14, R8: docking refused from compact, compact is back where it was."""
    fake.answer = False
    o, place = compact_at_right_edge(root, monkeypatch)
    press(root, o, "dock")
    assert not o.docking.docked
    assert not o.settings.docked
    assert_at(o, place)
