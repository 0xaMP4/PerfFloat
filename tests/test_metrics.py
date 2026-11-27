"""Tests for metrics: which metrics a PC has, and raw readings to percentages.

Purpose: prove `detect` lists cpu, GPUs, drives and RAM in a stable order, and
that `to_sample` turns raw readings (shaped like the S02 trial's) into 0-100
values, with None for anything missing.
"""

import logging
import math
from dataclasses import dataclass, field

import pytest

from perffloat import metrics
from perffloat.metrics import MetricInfo, detect, to_sample

# LUIDs written as in the S02 trial (DXGI AdapterLuid, high_low).
INTEL = "0x00000000_0x0000D1A2"
NVIDIA = "0x00000000_0x0000E3B4"


@pytest.fixture(autouse=True)
def fresh_parse_cache() -> None:
    """Empty the engine-name cache: it also decides what is logged once (ISS-013)."""
    metrics._parse_engine.cache_clear()


def test_detect_one_gpu_one_drive_r3() -> None:
    """R3: a PC with one GPU and one drive gets cpu, gpu0, disk_C, ram."""
    infos = detect(["C:"], [(INTEL, "Intel UHD 630")])
    assert infos == [
        MetricInfo("cpu", "CPU", "cpu", ""),
        MetricInfo("gpu0", "GPU 0 Intel UHD 630", "gpu", INTEL),
        MetricInfo("disk_C", "C:", "disk", "C:"),
        MetricInfo("ram", "RAM", "ram", ""),
    ]


def test_detect_two_gpus_keep_their_order_r3() -> None:
    """R3: two GPUs are numbered in the order Windows lists them."""
    infos = detect(["C:"], [(INTEL, "Intel UHD 630"), (NVIDIA, "NVIDIA GeForce GTX 1050")])
    gpus = [i for i in infos if i.kind == "gpu"]
    assert [(g.id, g.label, g.source) for g in gpus] == [
        ("gpu0", "GPU 0 Intel UHD 630", INTEL),
        ("gpu1", "GPU 1 NVIDIA GeForce GTX 1050", NVIDIA),
    ]


def test_detect_no_gpu_r3() -> None:
    """R3: a PC without a GPU still gets cpu, drives and ram."""
    assert [i.id for i in detect(["C:"], [])] == ["cpu", "disk_C", "ram"]


def test_detect_three_drives() -> None:
    """Three drives give three disk metrics, labelled by their letter."""
    infos = detect(["C:", "D:", "E:"], [])
    disks = [i for i in infos if i.kind == "disk"]
    assert [(d.id, d.label, d.source) for d in disks] == [
        ("disk_C", "C:", "C:"),
        ("disk_D", "D:", "D:"),
        ("disk_E", "E:", "E:"),
    ]


@dataclass
class Raw:
    """A raw reading shaped like `counters.RawReading` (S05b)."""

    cpu: float | None = 25.0
    gpu_engines: dict[str, float] = field(default_factory=dict)
    disk_idle: dict[str, float] = field(default_factory=dict)
    ram: tuple[float, float] | None = (8e9, 4e9)


def engine(pid: int, luid: str, engtype: str) -> str:
    """A GPU Engine instance name in the format the S02 trial recorded."""
    return f"pid_{pid}_luid_{luid}_phys_0_eng_0_engtype_{engtype}"


TWO_GPUS = detect(["C:"], [(INTEL, "Intel UHD 630"), (NVIDIA, "NVIDIA GeForce GTX 1050")])


def test_cpu_disk_ram_to_percent_r2() -> None:
    """R2: CPU as read, disk = 100 - idle, RAM = used share of total."""
    raw = Raw(cpu=42.5, disk_idle={"C:": 95.0}, ram=(8e9, 2e9))
    sample = to_sample(raw, detect(["C:"], []))
    assert sample == {"cpu": 42.5, "disk_C": 5.0, "ram": 75.0}


def test_gpu_busiest_type_summed_per_adapter_r2() -> None:
    """R2: per adapter, processes are summed per engine type; the busiest type wins."""
    raw = Raw(
        gpu_engines={
            engine(10, INTEL, "3D"): 20.0,
            engine(11, INTEL, "3D"): 35.0,
            engine(10, INTEL, "Copy"): 50.0,
            engine(12, NVIDIA, "3D"): 30.0,
            engine(12, NVIDIA, "VideoDecode"): 10.0,
        }
    )
    sample = to_sample(raw, TWO_GPUS)
    assert sample["gpu0"] == 55.0
    assert sample["gpu1"] == 30.0


def test_values_over_100_are_clamped() -> None:
    """Readings outside 0-100 (GPU sums, rounding at idle) are clamped."""
    raw = Raw(
        cpu=104.0,
        gpu_engines={engine(10, INTEL, "3D"): 70.0, engine(11, INTEL, "3D"): 60.0},
        disk_idle={"C:": -3.0, "D:": 120.0},
    )
    sample = to_sample(raw, detect(["C:", "D:"], [(INTEL, "Intel UHD 630")]))
    assert sample["cpu"] == 100.0
    assert sample["gpu0"] == 100.0
    assert sample["disk_C"] == 100.0
    assert sample["disk_D"] == 0.0


def test_missing_values_give_none_r18(caplog: pytest.LogCaptureFixture) -> None:
    """R18: an unread CPU or RAM is None (drawn n/a); metrics logs nothing (counters does)."""
    caplog.set_level(logging.DEBUG)
    sample = to_sample(Raw(cpu=None, ram=None), detect([], []))
    assert sample == {"cpu": None, "ram": None}
    assert caplog.records == []


def test_ram_total_zero_and_nan_give_none_r18() -> None:
    """R18: a RAM total of 0 and a NaN value give None, not a crash or "nan"."""
    raw = Raw(cpu=math.nan, ram=(0.0, 0.0), gpu_engines={engine(10, INTEL, "3D"): math.nan})
    sample = to_sample(raw, detect([], [(INTEL, "Intel UHD 630")]))
    assert sample == {"cpu": None, "gpu0": None, "ram": None}


def test_gpu_gone_or_new_between_readings_r18(caplog: pytest.LogCaptureFixture) -> None:
    """R18: a GPU with no instances this second is None; an unknown adapter is ignored."""
    caplog.set_level(logging.DEBUG)
    first = to_sample(Raw(gpu_engines={engine(10, INTEL, "3D"): 12.0}), TWO_GPUS)
    assert first["gpu0"] == 12.0
    assert first["gpu1"] is None
    other = "0x00000000_0x0000FFFF"
    second = to_sample(Raw(gpu_engines={engine(13, other, "3D"): 80.0}), TWO_GPUS)
    assert second == {"cpu": 25.0, "gpu0": None, "gpu1": None, "disk_C": None, "ram": 50.0}
    assert caplog.records == []


def test_drive_removed_r18(caplog: pytest.LogCaptureFixture) -> None:
    """R18: a removed drive is None; the other drives are still read."""
    caplog.set_level(logging.DEBUG)
    sample = to_sample(Raw(disk_idle={"C:": 60.0}), detect(["C:", "E:"], []))
    assert sample["disk_C"] == 40.0
    assert sample["disk_E"] is None
    assert caplog.records == []


BAD_ENGINE = "luid_0xZZ_engtype_3D_unknown_format"


def test_bad_engine_name_parsed_by_an_earlier_test_iss013(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ISS-013: another test parses the same bad name first (this one runs just before the
    logged-once test); the cache it fills must not hide the next test's log line. It logs its
    own warning too, so the cache is proven empty whatever the test order (ISS-101)."""
    to_sample(Raw(gpu_engines={BAD_ENGINE: 1.0}), detect([], []))
    assert caplog.messages == [f"GPU engine instance not understood, skipped: {BAD_ENGINE}"]


def test_unreadable_gpu_instance_is_skipped_and_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A GPU instance name in an unknown format is skipped and logged once, not every second."""
    bad = BAD_ENGINE
    raw = Raw(gpu_engines={bad: 90.0, engine(10, INTEL, "3D"): 7.0})
    infos = detect([], [(INTEL, "Intel UHD 630")])
    assert to_sample(raw, infos)["gpu0"] == 7.0
    assert to_sample(raw, infos)["gpu0"] == 7.0
    assert [r.getMessage() for r in caplog.records] == [
        f"GPU engine instance not understood, skipped: {bad}"
    ]
    assert caplog.records[0].levelname == "WARNING"


def test_empty_engine_type_counts(caplog: pytest.LogCaptureFixture) -> None:
    """Intel engines with an empty type (seen live, `..._engtype_`) count as a type."""
    caplog.set_level(logging.DEBUG)
    raw = Raw(gpu_engines={engine(10, INTEL, ""): 40.0, engine(10, INTEL, "3D"): 5.0})
    assert to_sample(raw, detect([], [(INTEL, "Intel UHD 630")]))["gpu0"] == 40.0
    assert caplog.records == []


def test_unknown_kind_raises() -> None:
    """A metric of an unknown kind is a programming error: it fails, never shows RAM."""
    with pytest.raises(ValueError, match="fan"):
        to_sample(Raw(), [MetricInfo("x", "X", "fan", "")])
