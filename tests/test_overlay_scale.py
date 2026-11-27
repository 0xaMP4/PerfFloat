"""Tests for the overlay laid out again on a screen with another display scale (R22, ISS-046).

Purpose: prove a drag onto a screen with another scale, or a start placed on one, lays the
overlay out at that scale (boxes and text), and that the same scale changes nothing.
"""

import logging
import tkinter as tk
from collections.abc import Iterator

import pytest

from perffloat import dock
from perffloat.ui import look, overlay, settings_window
from test_overlay import item_with_text, make
from test_overlay_state import drag

log = logging.getLogger("perffloat.tests")


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root, destroyed after the test; Tk's font scale is put back, as Tk keeps it
    for the whole process, even in later roots."""
    r = tk.Tk()
    r.withdraw()
    before = r.tk.call("tk", "scaling")
    yield r
    r.tk.call("tk", "scaling", before)
    r.destroy()


def screen_at(monkeypatch: pytest.MonkeyPatch, *scales: float) -> None:
    """Make the window's display scale read `scales` in turn, then the last one for ever."""
    left = list(scales)

    def scale(_hwnd: int, fallback: float = 1.0) -> float:
        """The next scale of the list."""
        return left.pop(0) if len(left) > 1 else left[0]

    monkeypatch.setattr(overlay.winutil, "dpi_scale", scale)


def title_height(o: overlay.Overlay) -> int:
    """The height in px of the drawn "PerfFloat" title."""
    _, y0, _, y1 = o.canvas.bbox(item_with_text(o.canvas, "PerfFloat"))
    return int(y1 - y0)


def test_drag_onto_other_scale_lays_out_again_r22_iss046(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R22, ISS-046: dropped on a screen at 200 % (from 100 %), the window and its text are
    laid out at 200 %, and that is logged."""
    caplog.set_level(logging.INFO, "perffloat.ui.screen")
    screen_at(monkeypatch, 1.0)
    o = make(root)
    root.update()
    small = title_height(o)
    screen_at(monkeypatch, 2.0)
    drag(o, 30, 10)
    root.update()
    assert o.scale == 2.0
    assert int(o.canvas.cget("width")) == look.scaled(o.settings.width, 2.0)
    assert float(root.tk.call("tk", "scaling")) == pytest.approx(
        2.0 * 96 / 72, rel=0.01
    )  # Tk rounds it
    assert title_height(o) >= 1.8 * small
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.screen"]
    assert "display scale 1.0 -> 2.0, laid out again" in lines


def test_same_scale_after_drag_keeps_layout(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A drop on a screen with the same scale keeps the canvas and logs nothing."""
    caplog.set_level(logging.INFO, "perffloat.ui.screen")
    screen_at(monkeypatch, 1.25)
    o = make(root)
    root.update()
    canvas = o.canvas
    drag(o, 30, 10)
    root.update()
    assert o.canvas is canvas
    assert o.scale == 1.25
    assert not [r for r in caplog.records if "display scale" in r.getMessage()]


def test_start_placed_on_other_scale_lays_out_r22_iss046(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R22, ISS-046: a window first made on a 100 % screen, then placed at its kept place on a
    150 % screen, is laid out at 150 % before the first tick."""
    screen_at(monkeypatch, 1.0, 1.5)
    o = make(root)
    assert o.scale == 1.5
    assert int(o.canvas.cget("width")) == look.scaled(o.settings.width, 1.5)


def test_place_onto_other_scale_reads_again_iss074(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-074: dropped on a 200 % screen, the wider window is placed back onto the 100 % one:
    the scale is read again after that place and the window laid out at 100 %, both logged."""
    caplog.set_level(logging.INFO, "perffloat.ui.screen")
    screen_at(monkeypatch, 1.0)
    o = make(root)
    root.update()
    screen_at(monkeypatch, 2.0, 1.0)
    drag(o, 30, 10)
    root.update()
    assert o.scale == 1.0
    assert int(o.canvas.cget("width")) == look.scaled(o.settings.width, 1.0)
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.screen"]
    assert "display scale 1.0 -> 2.0, laid out again" in lines
    assert "display scale 2.0 -> 1.0, laid out again" in lines


def test_place_onto_other_scale_read_where_it_lies_iss096(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-096 (ISS-074 read from the real window): two screens, 200 % on the left of 100 %;
    the scale is that of the screen holding most of the real frame. Dropped mostly on the 200 %
    one, the window doubles, then lies mostly on the 100 % one and is placed onto it: the scale
    read there gives 100 % and the window is laid out at 100 % again, both logged."""
    caplog.set_level(logging.INFO, "perffloat.ui.screen")
    screen_at(monkeypatch, 1.0)
    o = make(root)
    root.update()
    edge, width = o.win.winfo_x(), o.win.winfo_width()
    left = (edge - 2000, -2000, edge, 3000)  # 200 %
    right = (edge, -2000, edge + 3000, 3000)  # 100 %
    monkeypatch.setattr(overlay.winutil, "screens", lambda: [right, left])

    def scale(hwnd: int, fallback: float = 1.0) -> float:
        """200 % while the frame's real rect lies mostly on the left screen, else 100 %."""
        rect = dock.window_rect(hwnd)
        assert rect is not None
        on_left = max(0, min(rect[2], edge) - rect[0])
        return 2.0 if on_left > (rect[2] - rect[0]) - on_left else 1.0

    monkeypatch.setattr(overlay.winutil, "dpi_scale", scale)
    drag(o, -(3 * width) // 4, 0)
    root.update()
    assert o.scale == 1.0
    assert o.win.winfo_x() == edge
    assert int(o.canvas.cget("width")) == look.scaled(o.settings.width, 1.0)
    lines = [r.getMessage() for r in caplog.records if r.name == "perffloat.ui.screen"]
    assert "display scale 1.0 -> 2.0, laid out again" in lines
    assert "display scale 2.0 -> 1.0, laid out again" in lines


def test_settings_window_made_again_at_new_scale_iss071(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-071: a settings window open when the overlay moves to a 200 % screen is made again
    at 200 %, its boxes and its text at the same scale."""
    screen_at(monkeypatch, 1.0)
    o = make(root)
    root.update()
    o.open_settings()
    old = o.settings_window
    assert old is not None
    screen_at(monkeypatch, 2.0)
    drag(o, 30, 10)
    root.update()
    new = o.settings_window
    assert new is not None
    assert new is not old
    assert not old.win.winfo_exists()
    assert new.win.winfo_exists()
    assert new.pad == look.scaled(settings_window.PAD, 2.0)


def test_same_scale_keeps_settings_window(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """A drop at the same scale leaves an open settings window as it is."""
    screen_at(monkeypatch, 1.25)
    o = make(root)
    root.update()
    o.open_settings()
    old = o.settings_window
    drag(o, 30, 10)
    root.update()
    assert o.settings_window is old
    assert old is not None
    assert old.win.winfo_exists()
