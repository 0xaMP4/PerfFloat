"""Metrics: which metrics this PC has, and raw readings turned into percentages.

Purpose: list the metrics of a PC from its drives and GPUs (`detect`), and turn
one raw counter reading into a sample `{metric id: percent 0-100 or None}`
(`to_sample`). Takes plain data; imports nothing from the project.
"""

import logging
import math
import re
from functools import lru_cache
from typing import NamedTuple, Protocol

log = logging.getLogger(__name__)

# GPU Engine instance: pid_<pid>_luid_0xHHHHHHHH_0xLLLLLLLL_phys_<n>_eng_<n>_engtype_<type>
_ENGINE = re.compile(r"_luid_(0x[0-9a-f]{8}_0x[0-9a-f]{8})_phys_\d+_eng_\d+_engtype_(.*)$", re.I)


class MetricInfo(NamedTuple):
    """One metric: id ("gpu0"), label as shown, kind, and where its raw value is."""

    id: str
    label: str
    kind: str  # cpu | gpu | disk | ram
    source: str  # GPU LUID or drive ("C:"); "" for cpu and ram


class RawReading(Protocol):
    """One raw counter reading, as `counters.CounterReader.read` returns it."""

    cpu: float | None
    gpu_engines: dict[str, float]  # GPU Engine instance name -> utilization
    disk_idle: dict[str, float]  # drive ("C:") -> % idle time
    ram: tuple[float, float] | None  # (total, available) bytes


def detect(drives: list[str], gpus: list[tuple[str, str]]) -> list[MetricInfo]:
    """List this PC's metrics: cpu, gpu0.. (DXGI order), one per drive, ram.

    `drives` are letters like "C:"; `gpus` are (LUID, name) as `counters.list_gpus` gives.
    """
    infos = [MetricInfo("cpu", "CPU", "cpu", "")]
    infos += [
        MetricInfo(f"gpu{n}", f"GPU {n} {name}", "gpu", luid) for n, (luid, name) in enumerate(gpus)
    ]
    infos += [MetricInfo(f"disk_{d.rstrip(':')}", d, "disk", d) for d in drives]
    infos.append(MetricInfo("ram", "RAM", "ram", ""))
    return infos


def to_sample(raw: RawReading, infos: list[MetricInfo]) -> dict[str, float | None]:
    """Turn one raw reading into {metric id: percent 0-100, or None when missing}."""
    gpus = _gpu_busy(raw.gpu_engines)
    sample: dict[str, float | None] = {}
    for info in infos:
        value: float | None
        if info.kind == "cpu":
            value = raw.cpu
        elif info.kind == "gpu":
            value = gpus.get(info.source.lower())
        elif info.kind == "disk":
            idle = raw.disk_idle.get(info.source)
            value = None if idle is None else 100.0 - idle
        elif info.kind == "ram":
            value = _ram_percent(raw.ram)
        else:
            raise ValueError(f"unknown metric kind: {info.kind}")
        sample[info.id] = _clamp(value)
    return sample


def _gpu_busy(engines: dict[str, float]) -> dict[str, float]:
    """Per adapter LUID: sum over processes per engine type, keep the busiest type (S02 rule)."""
    per_type: dict[tuple[str, str], float] = {}
    for instance, value in engines.items():
        key = _parse_engine(instance)
        if key is not None and math.isfinite(value):
            per_type[key] = per_type.get(key, 0.0) + value
    busy: dict[str, float] = {}
    for (luid, _), total in per_type.items():
        busy[luid] = max(busy.get(luid, total), total)
    return busy


@lru_cache(maxsize=1024)  # ~200 instances a second; the cache also logs a bad name only once
def _parse_engine(instance: str) -> tuple[str, str] | None:
    """(LUID in lower case, engine type) of a GPU Engine instance name, or None."""
    match = _ENGINE.search(instance)
    if match is None:
        log.warning("GPU engine instance not understood, skipped: %s", instance)
        return None
    return match.group(1).lower(), match.group(2)


def _ram_percent(ram: tuple[float, float] | None) -> float | None:
    """Used share of RAM, or None when unread or the total is not positive."""
    if ram is None or ram[0] <= 0:
        return None
    total, available = ram
    return (total - available) / total * 100.0


def _clamp(value: float | None) -> float | None:
    """Clamp to 0-100; None and non-finite values (NaN, inf) give None."""
    if value is None or not math.isfinite(value):
        return None
    return max(0.0, min(100.0, value))
