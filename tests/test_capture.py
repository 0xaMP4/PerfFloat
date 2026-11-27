"""Tests for scripts/capture.ps1 against real Tk windows.

Purpose: prove the script finds the PerfFloat window by its Tk class and title and saves a PNG,
and stops with a clear message (exit 1) when the window is missing, minimised or of zero size
(ISS-002).
"""

import ctypes
import subprocess
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "capture.ps1"
SWP_NOZORDER = 0x4


def capture(out: Path, title: str) -> subprocess.CompletedProcess[str]:
    """Run the capture script on the Tk window titled `title`."""
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT)]
    command += ["-Out", str(out), "-Title", title]
    return subprocess.run(command, check=False, capture_output=True, text=True, timeout=60)


@pytest.fixture
def root() -> Iterator[tk.Tk]:
    """A hidden Tk root."""
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


def window(root: tk.Tk, title: str) -> tk.Toplevel:
    """A shown 200 x 100 Tk window titled `title`."""
    w = tk.Toplevel(root)
    w.title(title)
    w.geometry("200x100+50+50")
    root.update()
    return w


def test_saves_png_of_the_tk_window(root: tk.Tk, tmp_path: Path) -> None:
    """A shown Tk window with the title is captured to a PNG."""
    window(root, "PerfFloat capture test")
    out = tmp_path / "shot.png"
    result = capture(out, "PerfFloat capture test")
    assert result.returncode == 0, result.stderr
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_no_window_clear_message(tmp_path: Path) -> None:
    """No Tk window with that title: a clear message and exit 1."""
    result = capture(tmp_path / "shot.png", "PerfFloat no such window")
    assert result.returncode == 1
    assert "No Tk window titled 'PerfFloat no such window' is open." in result.stderr


def test_minimised_window_clear_message(root: tk.Tk, tmp_path: Path) -> None:
    """A minimised window would capture the desktop: a clear message and exit 1."""
    w = window(root, "PerfFloat minimised test")
    w.iconify()
    root.update()
    result = capture(tmp_path / "shot.png", "PerfFloat minimised test")
    assert result.returncode == 1
    assert "'PerfFloat minimised test' is minimised" in result.stderr


def test_zero_size_window_clear_message(root: tk.Tk, tmp_path: Path) -> None:
    """A window of zero size cannot be captured: a clear message and exit 1."""
    w = window(root, "PerfFloat zero test")
    w.overrideredirect(True)
    root.update()
    hwnd = int(w.wm_frame(), 16)
    ctypes.windll.user32.SetWindowPos(hwnd, 0, 50, 50, 0, 0, SWP_NOZORDER)
    result = capture(tmp_path / "shot.png", "PerfFloat zero test")
    assert result.returncode == 1
    assert "'PerfFloat zero test' has zero size" in result.stderr
