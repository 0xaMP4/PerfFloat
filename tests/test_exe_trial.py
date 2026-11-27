"""Tests for the one-file .exe and its build script.

Purpose: prove that scripts\\build.ps1 builds dist\\PerfFloat.exe with its icon and version
(and fails loudly), that the .exe starts and shows its window with no Python reachable (R21),
and that right after start it stays under the 80 MB memory limit (R20, first measure). The
tests build the .exe first, so they never skip, into build\\test-dist: the owner's copy runs
from dist\\ and Windows locks it (ISS-084). The .exe runs with LOCALAPPDATA in a temporary
folder so test runs never write into the owner's real log (ISS-019).
"""

import ctypes
import os
import shutil
import struct
import subprocess
import time
import tomllib
import winreg
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

import pytest

from conftest import TEST_RUN_KEY

ROOT = Path(__file__).resolve().parents[1]
TEST_DIST = ROOT / "build" / "test-dist"  # never dist\: the owner's copy runs there (ISS-084)
EXE = TEST_DIST / "PerfFloat.exe"
OWNER_EXE = ROOT / "dist" / "PerfFloat.exe"
BUILD = ROOT / "scripts" / "build.ps1"
MEASURE = ROOT / "scripts" / "measure.ps1"
ICON = ROOT / "assets" / "perffloat.ico"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
BUILD_LIMIT_S = 300
START_LIMIT_S = 15
MEMORY_LIMIT = 80 * 1024 * 1024
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_VM_READ = 0x0010
WM_CLOSE = 0x0010
REAL_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"  # the owner's (ISS-085)


class ProcessMemoryCounters(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS from the Win32 API."""

    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


user32 = ctypes.WinDLL("user32")
kernel32 = ctypes.WinDLL("kernel32")
find_window = user32.FindWindowExW
find_window.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
find_window.restype = wintypes.HWND
window_pid = user32.GetWindowThreadProcessId
window_pid.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
window_pid.restype = wintypes.DWORD
is_visible = user32.IsWindowVisible
is_visible.argtypes = [wintypes.HWND]
is_visible.restype = wintypes.BOOL
post_message = user32.PostMessageW
post_message.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
post_message.restype = wintypes.BOOL
open_process = kernel32.OpenProcess
open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
open_process.restype = wintypes.HANDLE
close_handle = kernel32.CloseHandle
close_handle.argtypes = [wintypes.HANDLE]
close_handle.restype = wintypes.BOOL
image_name = kernel32.QueryFullProcessImageNameW
image_name.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
image_name.restype = wintypes.BOOL
memory_info = kernel32.K32GetProcessMemoryInfo
memory_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD]
memory_info.restype = wintypes.BOOL


def path_without_python() -> str:
    """Return PATH minus every folder that holds a python.exe (Store alias included)."""
    folders = os.environ.get("PATH", "").split(os.pathsep)
    return os.pathsep.join(f for f in folders if f and not shutil.which("python", path=f))


def process_image(pid: int) -> Path | None:
    """Return the .exe path of a running process, or None if it cannot be read."""
    handle = open_process(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        return Path(buffer.value) if image_name(handle, 0, buffer, ctypes.byref(size)) else None
    finally:
        close_handle(handle)


def working_set(pid: int) -> int:
    """Return a process's working set in bytes (what Task Manager calls memory, roughly)."""
    handle = open_process(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
    assert handle, f"cannot open process {pid}"
    try:
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(ProcessMemoryCounters)
        assert memory_info(handle, ctypes.byref(counters), counters.cb)
        return int(counters.WorkingSetSize)
    finally:
        close_handle(handle)


def exe_windows() -> list[tuple[int, int]]:
    """Return (hwnd, pid) of every visible Tk window titled PerfFloat owned by dist's .exe."""
    found = []
    hwnd = find_window(None, None, "TkTopLevel", "PerfFloat")
    while hwnd:
        pid = wintypes.DWORD()
        window_pid(hwnd, ctypes.byref(pid))
        if is_visible(hwnd) and process_image(pid.value) == EXE:
            found.append((hwnd, pid.value))
        hwnd = find_window(None, hwnd, "TkTopLevel", "PerfFloat")
    return found


@contextmanager
def started_exe(home: Path) -> Iterator[tuple[subprocess.Popen[bytes], int, int]]:
    """Start the test .exe with no Python on PATH; yield (bootloader, hwnd, program pid).

    LOCALAPPDATA is `home` (ISS-019); its Run key is conftest's test key (ISS-085). Windows of
    a PerfFloat.exe already running (the owner's own copy, started with Windows) are never
    taken or closed (audit S14b #1).
    """
    home.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env["PATH"] = path_without_python()
    env["LOCALAPPDATA"] = str(home)
    env["PERFFLOAT_RUN_KEY"] = TEST_RUN_KEY
    assert shutil.which("python", path=env["PATH"]) is None
    others = {pid for _, pid in exe_windows()}
    boot = subprocess.Popen([str(EXE)], env=env, cwd=EXE.parent)
    try:
        deadline = time.monotonic() + START_LIMIT_S
        found = None
        while found is None and time.monotonic() < deadline and boot.poll() is None:
            found = next((w for w in exe_windows() if w[1] not in others), None)
            if found is None:
                time.sleep(0.2)
        assert found is not None, f"no PerfFloat window within {START_LIMIT_S} s"
        yield boot, *found
        post_message(found[0], WM_CLOSE, 0, 0)
        boot.wait(10)
    finally:
        if boot.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(boot.pid)], check=False)


def run_script(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a PowerShell script the way STACK.md does; return its exit code and output."""
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=BUILD_LIMIT_S,
        check=False,
    )


def unwrapped(text: str) -> str:
    """PowerShell error text without the line breaks it adds at the console width."""
    return text.replace("\n", "")


def version_info(exe: Path) -> list[str]:
    """Return [ProductVersion, FileVersion, FileDescription] from the file's properties."""
    info = f"(Get-Item -LiteralPath '{exe}').VersionInfo"
    command = f"{info} | ForEach-Object {{ $_.ProductVersion; $_.FileVersion; $_.FileDescription }}"
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.split("\n")[:3]


def largest_icon_frame(ico: Path) -> bytes:
    """Return the image bytes of the biggest frame in an .ico file (0 in the header = 256 px)."""
    data = ico.read_bytes()
    count = struct.unpack_from("<H", data, 4)[0]
    frames = [struct.unpack_from("<BBBBHHII", data, 6 + 16 * i) for i in range(count)]
    *_, size, offset = max(frames, key=lambda f: f[0] or 256)
    return data[offset : offset + size]


def stamp(path: Path) -> tuple[int, int] | None:
    """A file's (size, time written), or None when it is not there."""
    return (path.stat().st_size, path.stat().st_mtime_ns) if path.exists() else None


@pytest.fixture(scope="module")
def owner_exe_before() -> tuple[int, int] | None:
    """dist\\PerfFloat.exe as it was before this file's first build (ISS-084)."""
    return stamp(OWNER_EXE)


@pytest.fixture(scope="module")
def build(owner_exe_before: tuple[int, int] | None) -> subprocess.CompletedProcess[str]:
    """Build the .exe once for this file (ISS-010: the exe tests never skip)."""
    return run_script(BUILD, "-Out", str(TEST_DIST))


@pytest.fixture(scope="module")
def exe_home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The LOCALAPPDATA the test .exe sees (ISS-019)."""
    return tmp_path_factory.mktemp("localappdata")


@pytest.fixture(scope="module")
def running_exe(
    build: subprocess.CompletedProcess[str], exe_home: Path
) -> Iterator[tuple[subprocess.Popen[bytes], int, int]]:
    """The .exe started once for this file; yield (bootloader, hwnd, program pid)."""
    assert build.returncode == 0, build.stderr
    with started_exe(exe_home) as started:
        yield started


def test_build_exits_0_with_icon_and_version(build: subprocess.CompletedProcess[str]) -> None:
    """build.ps1 exits 0 and the .exe carries the version of pyproject.toml and our icon."""
    assert build.returncode == 0, build.stderr
    assert "Built" in build.stdout
    assert version_info(EXE) == [VERSION, VERSION, "PerfFloat"]
    assert largest_icon_frame(ICON) in EXE.read_bytes()


def test_rebuild_exits_0(build: subprocess.CompletedProcess[str]) -> None:
    """A second build in a row also exits 0 and keeps the version."""
    again = run_script(BUILD, "-Out", str(TEST_DIST))
    assert again.returncode == 0, again.stderr
    assert "Built" in again.stdout
    assert version_info(EXE)[0] == VERSION


def test_build_leaves_dist_alone_iss084(
    build: subprocess.CompletedProcess[str], owner_exe_before: tuple[int, int] | None
) -> None:
    """ISS-084: the tests build into build\\test-dist; dist\\PerfFloat.exe, which the owner's copy
    runs from (locked by Windows while it runs), is left as it was."""
    assert build.returncode == 0, build.stderr
    assert f"Built {EXE} " in build.stdout
    assert stamp(OWNER_EXE) == owner_exe_before


def test_build_failure_exits_nonzero(tmp_path: Path) -> None:
    """PyInstaller failing (here: no program source to build) makes build.ps1 exit non-zero."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(BUILD, tmp_path / "scripts")
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    shutil.copytree(ROOT / "assets", tmp_path / "assets")
    scripts = tmp_path / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    real_python = ROOT / ".venv" / "Scripts" / "python.exe"
    (scripts / "python.cmd").write_text(f'@"{real_python}" %*\n', encoding="ascii")
    failed = run_script(tmp_path / "scripts" / "build.ps1")
    assert failed.returncode != 0
    assert (tmp_path / "build" / "version.txt").exists()  # the version step ran: PyInstaller failed
    assert "PyInstaller failed" in failed.stdout + failed.stderr
    assert not (tmp_path / "dist" / "PerfFloat.exe").exists()


def test_exe_logs_to_its_own_folder(
    running_exe: tuple[subprocess.Popen[bytes], int, int], exe_home: Path
) -> None:
    """ISS-019: the test .exe writes its start line into the temporary LOCALAPPDATA."""
    log = exe_home / "PerfFloat" / "perffloat.log"
    assert "PerfFloat start" in log.read_text(encoding="utf-8")


def test_exe_tests_leave_a_running_copy_alone(
    build: subprocess.CompletedProcess[str], tmp_path: Path
) -> None:
    """A PerfFloat.exe already running (the owner's) is neither taken nor closed (audit S14b #1)."""
    assert build.returncode == 0, build.stderr
    with started_exe(tmp_path / "owner") as (_, owner_hwnd, owner_pid):
        with started_exe(tmp_path / "test") as (_, hwnd, pid):
            assert pid != owner_pid
        assert (owner_hwnd, owner_pid) in exe_windows()


def run_value(key: str) -> object:
    """The PerfFloat value under HKCU `key`, or None when there is none."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return winreg.QueryValueEx(opened, "PerfFloat")[0]
    except FileNotFoundError:
        return None


def test_exe_leaves_the_real_run_entry_alone_iss085(
    build: subprocess.CompletedProcess[str], tmp_path: Path
) -> None:
    """ISS-085: the test .exe fixes a stale entry in the test Run key only: the owner's real
    Run value is the same before and after."""
    assert build.returncode == 0, build.stderr
    stale = f'"{tmp_path / "moved" / "PerfFloat.exe"}"'
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, TEST_RUN_KEY) as key:
        winreg.SetValueEx(key, "PerfFloat", 0, winreg.REG_SZ, stale)
    real_before = run_value(REAL_RUN_KEY)
    with started_exe(tmp_path / "home"):
        pass  # the entry is fixed at start, before the window shows
    assert run_value(TEST_RUN_KEY) == f'"{EXE}"'
    assert run_value(REAL_RUN_KEY) == real_before
    log = (tmp_path / "home" / "PerfFloat" / "perffloat.log").read_text(encoding="utf-8")
    assert f'autostart: entry {stale} could not start, now "{EXE}"' in log


def test_exe_starts_without_python_r21(
    running_exe: tuple[subprocess.Popen[bytes], int, int],
) -> None:
    """R21: the one-file .exe shows its window with no Python on PATH."""
    boot, _, program_pid = running_exe
    assert boot.poll() is None
    assert program_pid != boot.pid  # one-file: the bootloader starts the real program


def test_exe_memory_after_start_under_limit_r20(
    running_exe: tuple[subprocess.Popen[bytes], int, int],
) -> None:
    """R20 (first measure): bootloader + program use 80 MB or less after start."""
    boot, _, program_pid = running_exe
    time.sleep(3)
    total = working_set(boot.pid) + working_set(program_pid)
    assert total <= MEMORY_LIMIT, f"{total / 2**20:.1f} MB"


def test_measure_reports_cpu_and_memory(
    running_exe: tuple[subprocess.Popen[bytes], int, int],
) -> None:
    """measure.ps1 on the running .exe prints CPU, peak memory and the R20 verdict."""
    out = run_script(MEASURE, "-Seconds", "3")
    assert out.returncode == 0, out.stderr
    assert "CPU:" in out.stdout
    assert "Memory peak:" in out.stdout
    assert "R20 (CPU < 1 %, memory <= 80 MB):" in out.stdout


def test_measure_without_process_fails() -> None:
    """No process of that name: measure.ps1 exits 1 and says so."""
    out = run_script(MEASURE, "-Seconds", "1", "-Name", "PerfFloatNoSuchProcess")
    assert out.returncode == 1
    assert "no PerfFloatNoSuchProcess process is running" in unwrapped(out.stderr)


def test_measure_process_gone_fails(tmp_path: Path) -> None:
    """A measured process that ends during the measure: measure.ps1 exits 1 and says so."""
    probe = tmp_path / "PerfFloatProbe.exe"
    shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", probe)
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(MEASURE)]
    with subprocess.Popen([str(probe), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL) as p:
        measure = subprocess.Popen(
            [*command, "-Seconds", "30", "-Name", "PerfFloatProbe"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
        )
        assert measure.stdout is not None
        assert "Measuring" in measure.stdout.readline()  # it has found the probe
        p.kill()
        _, err = measure.communicate(timeout=30)
    assert measure.returncode == 1
    assert "stopped during the measure" in unwrapped(err)
