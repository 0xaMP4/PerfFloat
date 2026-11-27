"""Windows counters: CPU, GPU engines, drives and RAM, read raw.

Purpose: read raw values from Windows (PDH counters added by English name, DXGI
adapter names, drive letters, memory status) for `metrics.to_sample`. A part that
cannot be read gives None or an empty dict and is logged once, never raised.
Calls and traps proven in trial S02 (docs/project/TRIALS.md, Counters).
"""

import ctypes
import logging
import re
from ctypes import wintypes
from dataclasses import dataclass
from types import TracebackType
from typing import Any

log = logging.getLogger(__name__)

CPU_PATH = r"\Processor Information(_Total)\% Processor Utility"
DISK_PATH = r"\LogicalDisk(*)\% Idle Time"
GPU_PATH = r"\GPU Engine(*)\Utilization Percentage"
DRIVE_NAME = re.compile(r"^[A-Z]:$")

PDH_FMT_DOUBLE = 0x00000200
PDH_MORE_DATA = 0x800007D2
PDH_NO_DATA = 0x800007D5
PDH_INVALID_DATA = 0xC0000BBA
PDH_CSTATUS_VALID = (0, 1)  # PDH_CSTATUS_VALID_DATA, PDH_CSTATUS_NEW_DATA
FORMAT_MESSAGE_FLAGS = 0x00000800 | 0x00001000 | 0x00000200  # HMODULE | SYSTEM | IGNORE_INSERTS
DRIVE_FIXED = 3
BASIC_RENDER_DRIVER = (0x1414, 0x008C)  # software adapter; Task Manager hides it too


@dataclass
class RawReading:
    """One raw reading; matches the `metrics.RawReading` Protocol."""

    cpu: float | None
    gpu_engines: dict[str, float]  # GPU Engine instance name -> utilization
    disk_idle: dict[str, float]  # drive ("C:") -> % idle time
    ram: tuple[float, float] | None  # (total, available) bytes


class FmtValue(ctypes.Structure):
    """PDH_FMT_COUNTERVALUE read as a double (the union starts at offset 8)."""

    _fields_ = [("status", wintypes.DWORD), ("value", ctypes.c_double)]


class FmtItem(ctypes.Structure):
    """PDH_FMT_COUNTERVALUE_ITEM_W: instance name and its value."""

    _fields_ = [("name", wintypes.LPWSTR), ("value", FmtValue)]


class Luid(ctypes.Structure):
    """LUID: the adapter id that GPU Engine instance names also carry."""

    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.LONG)]


class AdapterDesc(ctypes.Structure):
    """DXGI_ADAPTER_DESC."""

    _fields_ = [
        ("description", wintypes.WCHAR * 128),
        ("vendor_id", wintypes.UINT),
        ("device_id", wintypes.UINT),
        ("subsys_id", wintypes.UINT),
        ("revision", wintypes.UINT),
        ("dedicated_video_memory", ctypes.c_size_t),
        ("dedicated_system_memory", ctypes.c_size_t),
        ("shared_system_memory", ctypes.c_size_t),
        ("luid", Luid),
    ]


class Guid(ctypes.Structure):
    """GUID, used for the DXGI interface id."""

    _fields_ = [
        ("data1", wintypes.DWORD),
        ("data2", wintypes.WORD),
        ("data3", wintypes.WORD),
        ("data4", wintypes.BYTE * 8),
    ]


class MemoryStatusEx(ctypes.Structure):
    """MEMORYSTATUSEX from the Win32 API."""

    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


IID_IDXGI_FACTORY = Guid(
    0x7B7166EC, 0x21C7, 0x44AE, (wintypes.BYTE * 8)(0xB2, 0x1A, 0xC9, 0xAE, 0x32, 0x1A, 0xE3, 0x69)
)
DXGI_ERROR_NOT_FOUND = -0x7785FFFE  # 0x887A0002 as a signed HRESULT
# COM vtable slots: IUnknown 0-2, IDXGIObject 3-6, then the interface's own methods.
RELEASE, ENUM_ADAPTERS, GET_DESC = 2, 7, 8

_create_factory = ctypes.WinDLL("dxgi").CreateDXGIFactory
_create_factory.argtypes = [ctypes.POINTER(Guid), ctypes.POINTER(ctypes.c_void_p)]
_create_factory.restype = ctypes.c_long  # not HRESULT: ctypes would raise instead of returning

_pdh = ctypes.WinDLL("pdh")
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Every PDH function returns a DWORD status (unsigned), never an HRESULT.
_open_query = _pdh.PdhOpenQueryW
_open_query.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE)]
_open_query.restype = wintypes.DWORD
_add_counter = _pdh.PdhAddEnglishCounterW
_add_counter.argtypes = [
    wintypes.HANDLE,
    wintypes.LPCWSTR,
    ctypes.c_size_t,
    ctypes.POINTER(wintypes.HANDLE),
]
_add_counter.restype = wintypes.DWORD
_collect = _pdh.PdhCollectQueryData
_collect.argtypes = [wintypes.HANDLE]
_collect.restype = wintypes.DWORD
_get_value = _pdh.PdhGetFormattedCounterValue
_get_value.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(FmtValue),
]
_get_value.restype = wintypes.DWORD
_get_array = _pdh.PdhGetFormattedCounterArrayW
_get_array.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
_get_array.restype = wintypes.DWORD
_close_query = _pdh.PdhCloseQuery
_close_query.argtypes = [wintypes.HANDLE]
_close_query.restype = wintypes.DWORD

_get_module = _kernel32.GetModuleHandleW
_get_module.argtypes = [wintypes.LPCWSTR]
_get_module.restype = wintypes.HMODULE
_format_message = _kernel32.FormatMessageW
_format_message.argtypes = [
    wintypes.DWORD,
    wintypes.LPCVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPWSTR,
    wintypes.DWORD,
    ctypes.c_void_p,
]
_format_message.restype = wintypes.DWORD
_global_memory_status_ex = _kernel32.GlobalMemoryStatusEx
_global_memory_status_ex.argtypes = [ctypes.POINTER(MemoryStatusEx)]
_global_memory_status_ex.restype = wintypes.BOOL
_get_logical_drives = _kernel32.GetLogicalDrives
_get_logical_drives.argtypes = []
_get_logical_drives.restype = wintypes.DWORD
_get_drive_type = _kernel32.GetDriveTypeW
_get_drive_type.argtypes = [wintypes.LPCWSTR]
_get_drive_type.restype = wintypes.UINT


def describe(code: int) -> str:
    """Return a PDH status code as '0x........ <Windows message>'."""
    buffer = ctypes.create_unicode_buffer(512)
    length = _format_message(
        FORMAT_MESSAGE_FLAGS, _get_module("pdh.dll"), code, 0, buffer, len(buffer), None
    )
    text = buffer.value[:length].strip() if length else "(no message)"
    return f"0x{code:08X} {text}"


def read_ram() -> tuple[int, int] | None:
    """Return (total, available) physical memory in bytes, or None on failure."""
    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(MemoryStatusEx)
    if not _global_memory_status_ex(ctypes.byref(status)):
        log.warning("GlobalMemoryStatusEx failed (error %d)", ctypes.get_last_error())
        return None
    return status.ullTotalPhys, status.ullAvailPhys


def list_drives() -> list[str]:
    """Return the fixed drives as 'C:', 'D:'... (no _Total, no unlettered volumes)."""
    mask = _get_logical_drives()
    if not mask:
        log.warning("GetLogicalDrives failed (error %d)", ctypes.get_last_error())
    letters = (chr(ord("A") + i) for i in range(26) if mask >> i & 1)
    return [f"{x}:" for x in letters if _get_drive_type(f"{x}:\\") == DRIVE_FIXED]


def luid_text(high: int, low: int) -> str:
    """Write a LUID as GPU Engine instance names do: '0xHHHHHHHH_0xLLLLLLLL'."""
    return f"0x{high & 0xFFFFFFFF:08X}_0x{low & 0xFFFFFFFF:08X}"


def _com_call(obj: ctypes.c_void_p, slot: int, *args: Any) -> int:
    """Call the COM method in vtable slot `slot` of `obj`; return its HRESULT."""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    method = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *(type(a) for a in args))
    return int(method(vtable[slot])(obj, *args))


def _adapters(factory: ctypes.c_void_p) -> list[AdapterDesc]:
    """Return the description of each adapter the factory lists.

    One failing GetDesc gives a blank entry named "?" (LUID 0 matches no counter: n/a),
    so the GPUs after it keep their numbers.
    """
    descs = []
    for index in range(16):  # a PC has a handful of adapters at most
        adapter = ctypes.c_void_p()
        status = _com_call(factory, ENUM_ADAPTERS, wintypes.UINT(index), ctypes.pointer(adapter))
        if status < 0:
            if status != DXGI_ERROR_NOT_FOUND:
                log.warning("EnumAdapters(%d) failed: 0x%08X", index, status & 0xFFFFFFFF)
            break
        desc = AdapterDesc()
        status = _com_call(adapter, GET_DESC, ctypes.pointer(desc))
        _com_call(adapter, RELEASE)
        if status < 0:
            log.warning("GetDesc(%d) failed, shown as n/a: 0x%08X", index, status & 0xFFFFFFFF)
            desc = AdapterDesc(description="?")
        descs.append(desc)
    return descs


def list_gpus() -> list[tuple[str, str]]:
    """Return (LUID, name) of each display adapter in DXGI order, the software one left out."""
    factory = ctypes.c_void_p()
    status = _create_factory(ctypes.byref(IID_IDXGI_FACTORY), ctypes.byref(factory))
    if status < 0:
        log.warning("CreateDXGIFactory failed: 0x%08X", status & 0xFFFFFFFF)
        return []
    try:
        descs = _adapters(factory)
    finally:
        _com_call(factory, RELEASE)
    return [
        (luid_text(d.luid.high, d.luid.low), d.description)
        for d in descs
        if (d.vendor_id, d.device_id) != BASIC_RENDER_DRIVER
    ]


class CounterReader:
    """One PDH query holding the CPU, drive and GPU counters; `read()` once a second."""

    def __init__(self) -> None:
        """Open the query and add the counters; raise OSError when PDH cannot open at all."""
        self._query = wintypes.HANDLE()
        self._logged: set[str] = set()
        self._gpu_last: dict[str, float] = {}
        self._sampled = False
        self._collect_failing = False
        status = _open_query(None, 0, ctypes.byref(self._query))
        if status:
            raise OSError(f"PdhOpenQueryW failed: {describe(status)}")
        self._cpu = self._add(CPU_PATH)
        self._disk = self._add(DISK_PATH)
        self._gpu = self._add(GPU_PATH)

    def __enter__(self) -> "CounterReader":
        """Use the reader in a `with` block; it is closed at the end."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Close the reader."""
        self.close()

    def close(self) -> None:
        """Release the query and its counters."""
        if self._query:
            _close_query(self._query)
            self._query = wintypes.HANDLE()

    def read(self) -> RawReading:
        """Take one sample and return every raw value; missing parts are None or empty.

        The first read has no rates yet (they need two samples): cpu None, no GPUs or drives.
        A failed collect reads the same way: formatting would repeat the last good values.
        """
        if not self._collect():
            self._gpu_last = {}
            return RawReading(None, {}, {}, read_ram())
        if not self._sampled:
            self._sampled = True
            return RawReading(None, {}, {}, read_ram())
        gpus = self._array(self._gpu, GPU_PATH)
        if gpus is None:
            # ~1 read in 16 fails whole during process churn (S02): reuse the last one, once.
            gpus, self._gpu_last = self._gpu_last, {}
        else:
            self._gpu_last = gpus
        disks = self._array(self._disk, DISK_PATH) or {}
        drives = {name.upper(): v for name, v in disks.items() if DRIVE_NAME.match(name.upper())}
        return RawReading(self._read_cpu(), gpus, drives, read_ram())

    def _log_once(self, message: str) -> None:
        """Log a warning the first time only: errors repeat every second."""
        if message not in self._logged:
            self._logged.add(message)
            log.warning(message)

    def _add(self, path: str) -> wintypes.HANDLE | None:
        """Add a counter by English name; None (logged) when Windows refuses it."""
        counter = wintypes.HANDLE()
        status = _add_counter(self._query, path, 0, ctypes.byref(counter))
        if status:
            self._log_once(f"cannot add {path}: {describe(status)}")
            return None
        return counter

    def _collect(self) -> bool:
        """Take one sample of every counter; False when it failed (logged once per outage)."""
        status = _collect(self._query)
        if status and not self._collect_failing:
            log.warning("PdhCollectQueryData: %s", describe(status))
        elif not status and self._collect_failing:
            log.info("PdhCollectQueryData works again")
        self._collect_failing = bool(status)
        return not status

    def _read_cpu(self) -> float | None:
        """Return CPU utility in percent, or None."""
        if self._cpu is None:
            return None
        value = FmtValue()
        status = _get_value(self._cpu, PDH_FMT_DOUBLE, None, ctypes.byref(value))
        if status or value.status not in PDH_CSTATUS_VALID:
            self._log_once(f"CPU value: {describe(status or value.status)}")
            return None
        return float(value.value)

    def _array(self, counter: wintypes.HANDLE | None, path: str) -> dict[str, float] | None:
        """Return every valid instance of a wildcard counter; None when the read failed."""
        if counter is None:
            return {}
        size = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        status = _get_array(counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
        if status == 0:  # no instances at all
            return {}
        if status != PDH_MORE_DATA:
            self._log_once(f"{path} size: {describe(status)}")
            return None
        buffer = ctypes.create_string_buffer(size.value)
        status = _get_array(
            counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buffer
        )
        if status:
            self._log_once(f"{path} values: {describe(status)}")
            return None
        items = ctypes.cast(buffer, ctypes.POINTER(FmtItem))
        # An instance new in this sample has no rate yet (status 0xC0000BBA): skipped.
        return {
            items[i].name: float(items[i].value.value)
            for i in range(count.value)
            if items[i].value.status in PDH_CSTATUS_VALID
        }
