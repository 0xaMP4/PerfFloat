"""Tests for perffloat.counters.

Purpose: prove that CPU, GPU, drive and RAM values are read live from Windows by
English counter name, that drives and GPUs are listed cleanly, and that every
Windows failure gives None or an empty dict with one readable log line, never a crash.
"""

import ctypes
import logging
import re
import statistics
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

import pytest

from perffloat import counters, metrics

DRIVE = re.compile(r"^[A-Z]:$")


def two_reads() -> counters.RawReading:
    """Open a reader and return a reading taken 0.5 s after the first sample."""
    with counters.CounterReader() as reader:
        reader.read()
        time.sleep(0.5)
        return reader.read()


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the WARNING messages logged by counters."""
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "perffloat.counters" and r.levelno == logging.WARNING
    ]


def test_live_read_every_value_a_percentage_r2_r19() -> None:
    """R2: CPU, drives and GPU engines are read live (raw: % Processor Utility may pass
    100 under turbo, metrics clamps it).

    R19: counters are added by English name; on the owner's French Windows this
    proves the names are not translated.
    """
    reading = two_reads()
    assert reading.cpu is not None
    assert reading.cpu >= 0.0
    assert "C:" in reading.disk_idle
    values = list(reading.disk_idle.values()) + list(reading.gpu_engines.values())
    assert all(v >= 0.0 for v in values)
    assert reading.ram is not None
    total, available = reading.ram
    assert 0 <= available <= total


def test_live_sample_of_every_metric() -> None:
    """A live reading turned into a sample gives 0-100 or None for every metric of this PC."""
    infos = metrics.detect(counters.list_drives(), counters.list_gpus())
    sample = metrics.to_sample(two_reads(), infos)
    assert set(sample) == {info.id for info in infos}
    assert all(v is None or 0.0 <= v <= 100.0 for v in sample.values())
    assert sample["cpu"] is not None and sample["disk_C"] is not None


def test_first_read_is_empty_not_junk(caplog: pytest.LogCaptureFixture) -> None:
    """The first read has no rates yet: cpu None, no drives or GPUs (n/a), RAM read, no warning."""
    with caplog.at_level(logging.WARNING), counters.CounterReader() as reader:
        reading = reader.read()
    assert reading.cpu is None
    assert reading.disk_idle == {} and reading.gpu_engines == {}
    assert reading.ram is not None
    assert warnings(caplog) == []


def test_list_drives_lettered_unique_upper_case() -> None:
    """Drives are listed as unique 'C:' letters, never _Total or HarddiskVolumeN (ISS-012)."""
    drives = counters.list_drives()
    assert "C:" in drives
    assert len(drives) == len(set(drives))
    assert all(DRIVE.match(d) for d in drives)


def test_list_gpus_names_every_counter_gpu() -> None:
    """Each adapter seen in the GPU counters is named by DXGI; the software adapter is dropped."""
    gpus = counters.list_gpus()
    names = {luid.lower(): name for luid, name in gpus}
    busy = metrics._gpu_busy(two_reads().gpu_engines)
    software = {luid for luid, total in busy.items() if luid not in names}
    # Only the Basic Render Driver (dropped by list_gpus) may be in the counters unnamed.
    assert len(software) <= 1
    assert gpus  # every PC this runs on has a display adapter
    assert all(name and "Microsoft Basic Render" not in name for _, name in gpus)


def test_luid_text_matches_counter_names() -> None:
    """A DXGI LUID (high, low) is written the way GPU Engine instance names write it."""
    assert counters.luid_text(0, 0xC8F2) == "0x00000000_0x0000C8F2"
    assert counters.luid_text(1, 0xA) == "0x00000001_0x0000000A"


D3D_CHILD = """
import ctypes, time
create = ctypes.WinDLL("d3d11").D3D11CreateDevice
create.restype = ctypes.c_long
create.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint,
    ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
device, context = ctypes.c_void_p(), ctypes.c_void_p()
print(create(None, 1, None, 0, None, 0, 7, ctypes.byref(device), None, ctypes.byref(context)),
    flush=True)
time.sleep(20)
"""


def appears_within(reader: counters.CounterReader, pid: int, seconds: int) -> bool:
    """Read once a second until the pid shows in the GPU Engine instances."""
    for _ in range(seconds):
        time.sleep(1)
        if any(f"pid_{pid}_" in name for name in reader.read().gpu_engines):
            return True
    return False


def test_process_started_after_opening_appears() -> None:
    """GPU instances come and go with processes: the same query sees a new one within 5 s."""
    # The real interpreter: the venv's python.exe is a launcher with another pid.
    base = sys._base_executable  # type: ignore[attr-defined]
    with counters.CounterReader() as reader:
        child = subprocess.Popen([base, "-c", D3D_CHILD], stdout=subprocess.PIPE, text=True)
        try:
            assert child.stdout is not None
            assert child.stdout.readline().strip() == "0"  # device created
            seen = appears_within(reader, child.pid, 5)
        finally:
            child.kill()
            child.wait()
    assert seen


def test_full_read_under_20_ms() -> None:
    """One full read (collect, CPU, drives, GPUs, RAM) takes under 20 ms (median of 10)."""
    durations = []
    with counters.CounterReader() as reader:
        for _ in range(10):
            time.sleep(0.1)
            start = time.perf_counter()
            reader.read()
            durations.append(time.perf_counter() - start)
    assert statistics.median(durations) < 0.020


def test_bad_counter_path_gives_none_logged_once_r18(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R18: a counter that cannot be added gives None, not an exception; logged once
    with the Windows message (ISS-008, ISS-009)."""
    monkeypatch.setattr(counters, "CPU_PATH", r"\No Such Object\No Such Counter")
    with caplog.at_level(logging.WARNING), counters.CounterReader() as reader:
        reader.read()
        time.sleep(0.2)
        first, second = reader.read(), reader.read()
    assert first.cpu is None and second.cpu is None
    assert "C:" in first.disk_idle  # the other counters still work
    lines = [w for w in warnings(caplog) if "No Such Object" in w]
    assert len(lines) == 1
    assert lines[0].startswith(r"cannot add \No Such Object\No Such Counter: 0xC0000BB8 ")
    assert "(no message)" not in lines[0]
    assert len(lines[0]) > len(r"cannot add \No Such Object\No Such Counter: 0xC0000BB8 ") + 5


def test_open_query_failure_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a PDH query nothing can be read: opening raises OSError with the Windows text."""
    monkeypatch.setattr(counters, "_open_query", lambda *_: 0xC0000BB8)
    with pytest.raises(OSError, match=r"^PdhOpenQueryW failed: 0xC0000BB8 \S"):
        counters.CounterReader()


def test_collect_error_logged_once_with_windows_text(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R18: collects failing mid-run give n/a, never old values (ISS-106); logged once."""
    with counters.CounterReader() as reader:
        reader.read()
        time.sleep(0.2)
        assert reader.read().cpu is not None
        monkeypatch.setattr(counters, "_collect", lambda _: counters.PDH_NO_DATA)
        with caplog.at_level(logging.WARNING):
            failed = [reader.read(), reader.read()]
    for reading in failed:
        assert (reading.cpu, reading.disk_idle, reading.gpu_engines) == (None, {}, {})
        assert reading.ram is not None
    lines = [w for w in warnings(caplog) if w.startswith("PdhCollectQueryData")]
    assert len(lines) == 1
    assert lines[0].startswith("PdhCollectQueryData: 0x800007D5 ")
    assert "(no message)" not in lines[0]


def fake_array(items: dict[str, tuple[int, float]], fail_for: Any = None) -> Callable[..., int]:
    """Return a stand-in for PdhGetFormattedCounterArrayW giving `items` (name: (status, value)).

    For the counter handle `fail_for` it answers PDH_INVALID_DATA instead.
    """
    names = [ctypes.create_unicode_buffer(name) for name in items]

    def get_array(counter: Any, _fmt: int, size: Any, count: Any, buffer: Any) -> int:
        """Answer the size call, then fill the buffer, as PDH does."""
        if fail_for is not None and counter.value == fail_for.value:
            return counters.PDH_INVALID_DATA
        if not buffer:
            size._obj.value = len(items) * ctypes.sizeof(counters.FmtItem)
            return counters.PDH_MORE_DATA
        count._obj.value = len(items)
        out = ctypes.cast(buffer, ctypes.POINTER(counters.FmtItem))
        for i, (status, value) in enumerate(items.values()):
            out[i].name = ctypes.addressof(names[i])
            out[i].value.status = status
            out[i].value.value = value
        return 0

    get_array.names = names  # type: ignore[attr-defined]  # keeps the name buffers alive
    return get_array


def test_drives_keep_letters_only_upper_case(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disk instances _Total and HarddiskVolumeN are dropped, 'c:' becomes 'C:', and an
    instance whose status is not valid (new this sample) is skipped (ISS-012)."""
    monkeypatch.setattr(
        counters,
        "_get_array",
        fake_array(
            {
                "_Total": (0, 50.0),
                "HarddiskVolume3": (0, 10.0),
                "c:": (0, 90.0),
                "D:": (counters.PDH_INVALID_DATA, 5.0),
            }
        ),
    )
    with counters.CounterReader() as reader:
        reader.read()
        assert reader.read().disk_idle == {"C:": 90.0}


def test_gpu_array_invalid_data_keeps_previous_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The whole GPU array failing with PDH_INVALID_DATA (process churn) reuses the
    previous GPU values for that read only; drives are still read; logged once."""
    engine = "pid_4_luid_0x00000000_0x0000C8F2_phys_0_eng_0_engtype_3D"
    with counters.CounterReader() as reader:
        reader.read()
        monkeypatch.setattr(
            counters, "_get_array", fake_array({engine: (0, 30.0), "C:": (0, 80.0)})
        )
        before = reader.read()
        monkeypatch.setattr(
            counters,
            "_get_array",
            fake_array({engine: (0, 99.0), "C:": (0, 70.0)}, fail_for=reader._gpu),
        )
        with caplog.at_level(logging.WARNING):
            failed_once = reader.read()
            failed_twice = reader.read()
    assert before.gpu_engines[engine] == 30.0
    assert failed_once.gpu_engines == before.gpu_engines
    assert failed_once.disk_idle == {"C:": 70.0}
    assert failed_twice.gpu_engines == {}
    lines = [w for w in warnings(caplog) if "GPU Engine" in w]
    assert len(lines) == 1
    assert lines[0].startswith(r"\GPU Engine(*)\Utilization Percentage size: 0xC0000BBA ")


def test_dxgi_failure_gives_no_gpus_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """DXGI cannot start: no GPUs listed (the overlay shows none), one warning."""
    monkeypatch.setattr(counters, "_create_factory", lambda *_: -1)
    with caplog.at_level(logging.WARNING):
        assert counters.list_gpus() == []
    assert warnings(caplog) == ["CreateDXGIFactory failed: 0xFFFFFFFF"]


def test_get_desc_failure_keeps_adapter_as_na_r18(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """R18: an adapter DXGI cannot describe stays listed (never matches a counter, so n/a)
    and the GPUs after it keep their numbers; one warning."""
    desc_calls = []

    def fake_com(obj: Any, slot: int, *args: Any) -> int:
        """Two adapters; GetDesc fails for the first one."""
        if slot == counters.ENUM_ADAPTERS:
            return 0 if args[0].value < 2 else counters.DXGI_ERROR_NOT_FOUND
        if slot == counters.GET_DESC:
            desc_calls.append(1)
            if len(desc_calls) == 1:
                return -1
            args[0].contents.description = "Fake GPU"
            args[0].contents.luid.low = 5
        return 0

    monkeypatch.setattr(counters, "_create_factory", lambda *_: 0)
    monkeypatch.setattr(counters, "_com_call", fake_com)
    with caplog.at_level(logging.WARNING):
        gpus = counters.list_gpus()
    assert gpus == [("0x00000000_0x00000000", "?"), ("0x00000000_0x00000005", "Fake GPU")]
    assert warnings(caplog) == ["GetDesc(0) failed, shown as n/a: 0xFFFFFFFF"]
    infos = metrics.detect([], gpus)
    raw = counters.RawReading(
        None, {"pid_1_luid_0x00000000_0x00000005_phys_0_eng_0_engtype_3D": 40.0}, {}, None
    )
    sample = metrics.to_sample(raw, infos)
    assert sample["gpu0"] is None and sample["gpu1"] == 40.0


def test_read_ram_failure_gives_none_and_logs_error_code(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """GlobalMemoryStatusEx failing gives None and logs the Win32 error code (ISS-001, ISS-004)."""

    def failing(_status: Any) -> int:
        """Fail the way Windows does: error code set, 0 returned."""
        ctypes.set_last_error(5)
        return 0

    monkeypatch.setattr(counters, "_global_memory_status_ex", failing)
    with caplog.at_level(logging.WARNING):
        assert counters.read_ram() is None
    assert warnings(caplog) == ["GlobalMemoryStatusEx failed (error 5)"]


def test_cpu_value_invalid_status_none_logged_once_iss016(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-016: PDH answers the CPU call but marks its value invalid: CPU None, the drives
    still read, one warning with the status and its Windows text."""

    def invalid(_counter: Any, _fmt: int, _kind: Any, value: Any) -> int:
        """Succeed with a value whose own status is PDH_INVALID_DATA."""
        value._obj.status = counters.PDH_INVALID_DATA
        value._obj.value = 42.0
        return 0

    with counters.CounterReader() as reader:
        reader.read()
        time.sleep(0.2)
        monkeypatch.setattr(counters, "_get_value", invalid)
        with caplog.at_level(logging.WARNING):
            first, second = reader.read(), reader.read()
    assert first.cpu is None and second.cpu is None
    assert "C:" in first.disk_idle
    lines = [w for w in warnings(caplog) if w.startswith("CPU value")]
    assert len(lines) == 1
    assert lines[0].startswith("CPU value: 0xC0000BBA ")
    assert "(no message)" not in lines[0]


def test_enum_adapters_error_stops_listing_iss016(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-016: EnumAdapters failing with a code other than NOT_FOUND stops the listing: the
    adapter listed before it is kept, one warning with the code."""

    def fake_com(obj: Any, slot: int, *args: Any) -> int:
        """Adapter 0 is listed; asking for adapter 1 fails with E_FAIL."""
        if slot == counters.ENUM_ADAPTERS:
            return 0 if args[0].value == 0 else -0x7FFFBFFB  # 0x80004005 E_FAIL
        if slot == counters.GET_DESC:
            args[0].contents.description = "Fake GPU"
            args[0].contents.luid.low = 7
        return 0

    monkeypatch.setattr(counters, "_create_factory", lambda *_: 0)
    monkeypatch.setattr(counters, "_com_call", fake_com)
    with caplog.at_level(logging.WARNING):
        gpus = counters.list_gpus()
    assert gpus == [("0x00000000_0x00000007", "Fake GPU")]
    assert warnings(caplog) == ["EnumAdapters(1) failed: 0x80004005"]


def test_wildcard_no_instances_empty_iss016(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-016: a wildcard counter with no instance at all answers the size call with 0: no
    drives and no GPU engines (shown n/a), not a failed read (no warning, nothing reused)."""
    engine = "pid_4_luid_0x00000000_0x0000C8F2_phys_0_eng_0_engtype_3D"
    with counters.CounterReader() as reader:
        reader.read()
        monkeypatch.setattr(counters, "_get_array", fake_array({engine: (0, 30.0)}))
        assert reader.read().gpu_engines == {engine: 30.0}
        monkeypatch.setattr(counters, "_get_array", lambda *_: 0)
        with caplog.at_level(logging.WARNING):
            empty = reader.read()
    assert empty.gpu_engines == {}
    assert empty.disk_idle == {}
    assert warnings(caplog) == []
