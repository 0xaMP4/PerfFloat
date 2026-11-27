"""Settings: the user's choices and window state, with defaults and limits.

Purpose: build default settings for this PC's metrics (`defaults`), read stored
settings back safely (`from_dict`: wrong types and out-of-range values are fixed and
logged, metrics found or lost since last run are merged), and turn them into plain
data to save (`to_dict`). Imports only `MetricInfo` from the project.
"""

import dataclasses
import logging
import math
import re
from dataclasses import dataclass, field

from perffloat.metrics import MetricInfo

log = logging.getLogger(__name__)

MODES = ("full", "compact", "bar")
LANGUAGES = ("auto", "fr", "en")  # "auto" follows Windows (ADR 0005)
FAST_MS = 1000  # below this the settings window warns about CPU use (R11)
NAME_MAX = 40  # characters in a metric name the owner gives (R24)

# (lowest, highest) allowed for each number.
_RANGES: dict[str, tuple[float, float]] = {
    # Times: milliseconds between samples, seconds shown on the graph, seconds of the mean.
    "interval_ms": (100, 10000),
    "x_range_s": (10, 3600),
    "mean_window_s": (60, 3600),
    # Percent of the graph's height, and warning / critical levels in percent.
    "y_min": (0, 100),
    "y_max": (0, 100),
    "warn": (0, 100),
    "crit": (0, 100),
    # A fraction: 0.3 keeps the overlay visible, 1.0 is solid.
    "opacity": (0.3, 1.0),
    # Window position in pixels; +-32000 is the limit Windows itself uses for coordinates.
    "x": (-32000, 32000),
    "y": (-32000, 32000),
    # Window size in pixels; 20 high is the 22 px bar mode (DESIGN.md), 100 wide fits a label.
    "width": (100, 10000),
    "height": (20, 10000),
    # Percent: the full and compact views drawn at this size of their normal one (R25).
    "size": (50, 200),
}
_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")

# DESIGN.md metric colours.
_CPU, _RAM = "#3794FF", "#B180D7"
_GPUS = ("#2EC4B6", "#7BC96F", "#A3D977")  # GPU 0, GPU 1, GPU 2 and more
_DRIVES = ("#E879C7", "#D16BB5", "#F0A3DC")  # in turn; pink, apart from warning orange (S12b)
_OLD_DRIVES = ("#E5A50A", "#D9822B", "#C9A227")  # drive defaults before S12b, moved on load


@dataclass
class MetricSetting:
    """How one metric is shown."""

    id: str
    visible: bool
    colour: str
    warn: float = 80.0
    crit: float = 95.0
    name: str = ""  # the owner's name; "" shows the original one (R24)


@dataclass
class Settings:
    """All settings and the window state."""

    metrics: list[MetricSetting] = field(default_factory=list)  # display order
    # Stored metrics not found at this start, saved back as they were (ISS-032).
    missing: list[dict[object, object]] = field(default_factory=list)
    interval_ms: int = 1000
    x_range_s: int = 60
    y_min: float = 0.0
    y_max: float = 100.0
    mean_window_s: int = 300
    opacity: float = 0.9
    start_with_windows: bool = False
    on_top: bool = True
    mode: str = "full"
    view: str = "bar"  # where the dock button was pressed: undocking opens it (owner, S14c2)
    docked: bool = False
    x: int = 100
    y: int = 100
    width: int = 260
    height: int = 300
    size: int = 100  # % of the full and compact views' normal size; the bar keeps its own (R25)
    language: str = "auto"  # one of LANGUAGES (R23)
    # S12b's drive colour move is done for this file: once only (owner, ISS-077). Not a setting.
    drive_colours_moved: bool = field(default=False, compare=False)


def defaults(infos: list[MetricInfo]) -> Settings:
    """Default settings: CPU, GPUs, C: and RAM shown, other drives hidden."""
    return Settings(metrics=_default_metrics(infos))


def is_fast(s: Settings) -> bool:
    """True when the update interval is below 1 s (the CPU warning shows, R11)."""
    return s.interval_ms < FAST_MS


def history_keep(s: Settings) -> int:
    """Seconds of history to keep: enough for the graph's x range and the average window."""
    return max(s.x_range_s, s.mean_window_s)


def set_value(s: Settings, key: str, value: float) -> bool:
    """Set the number `key` of `s` to `value` kept inside its limits (logged when moved): the
    settings window's way in (R10, R11).

    Returns False, `s` unchanged and logged, when `value` is not finite, would put y_min
    at or above y_max, or is a size out of 50-200 (refused, not moved: R25). Raises KeyError
    when `key` is not a number setting.
    """
    old = getattr(s, key)
    lo, hi = _RANGES[key]
    if key == "size" and isinstance(value, int | float) and not lo <= value <= hi:
        log.warning("settings: size %s out of %s-%s, kept %s", value, lo, hi, old)
        return False
    number = _number(key, key, value)
    if number is None:
        log.warning("settings: %s %r is not a number, kept %r", key, value, old)
        return False
    new = round(number) if isinstance(old, int) else float(number)
    y = {"y_min": s.y_min, "y_max": s.y_max, key: new}
    if y["y_min"] >= y["y_max"]:
        log.warning(
            "settings: y_min %s not below y_max %s, kept %s-%s",
            float(y["y_min"]),
            float(y["y_max"]),
            s.y_min,
            s.y_max,
        )
        return False
    setattr(s, key, new)
    return True


def set_threshold(m: MetricSetting, key: str, value: float) -> bool:
    """Set the level `key` ("warn" or "crit") of `m` to `value` kept inside 0-100 (R10).

    Returns False, `m` unchanged and logged, when `value` is not finite or would put the
    warning above the critical level. Raises KeyError when `key` is not "warn" or "crit".
    """
    if key not in ("warn", "crit"):
        raise KeyError(key)
    number = _number(key, f"{m.id} {key}", value)
    if number is None:
        log.warning(
            "settings: %s %s %r is not a number, kept %r", m.id, key, value, getattr(m, key)
        )
        return False
    levels = {"warn": m.warn, "crit": m.crit, key: float(number)}
    if levels["warn"] > levels["crit"]:
        log.warning(
            "settings: %s warn %s above crit %s, kept %s-%s",
            m.id,
            levels["warn"],
            levels["crit"],
            m.warn,
            m.crit,
        )
        return False
    setattr(m, key, float(number))
    return True


def set_name(m: MetricSetting, text: str, original: str) -> bool:
    """Set the name of `m` to `text` trimmed (R24); blank or `original` give "" (the original).

    Returns False, `m` unchanged and logged, when `text` is longer than NAME_MAX characters
    and is not `original`.
    """
    name = text.strip()
    if name == original:
        name = ""
    if len(name) > NAME_MAX:
        log.warning(
            "settings: %s name %r longer than %d characters, kept %r", m.id, name, NAME_MAX, m.name
        )
        return False
    m.name = name
    return True


def cut_name(text: str, original: str) -> str:
    """`text` cut to NAME_MAX characters, unless it is `original` being typed, however long."""
    return text if original.startswith(text.strip()) else text[:NAME_MAX]


def to_dict(s: Settings) -> dict[str, object]:
    """Plain data for `store.save_json`; metrics not found this time are saved after the others."""
    d = dataclasses.asdict(s)
    d["metrics"] += d.pop("missing")
    return d


def from_dict(d: object, infos: list[MetricInfo]) -> Settings:
    """Settings saved by `to_dict`, checked against this PC's metrics `infos`.

    Missing values get defaults; wrong types get defaults and are logged; numbers are
    kept inside their limits. Stored metrics keep their order, metrics not found this time
    go to `missing` (kept for when they return, ISS-032), newly found ones are added at the
    end with their default look. A drive on a colour that was a default before S12b gets the
    new default of the same place (logged once), unless the file says this was done already.
    """
    s = defaults(infos)
    if not isinstance(d, dict):
        log.warning("settings: not a dict, using defaults")
        return s
    _fill(s, d, "")
    if s.y_min >= s.y_max:
        log.warning("settings: y_min %s not below y_max %s, using 0-100", s.y_min, s.y_max)
        s.y_min, s.y_max = 0.0, 100.0
    s.metrics, s.missing = _merge(d.get("metrics"), s.metrics, move=not s.drive_colours_moved)
    s.drive_colours_moved = True
    return s


def _default_metrics(infos: list[MetricInfo]) -> list[MetricSetting]:
    result = []
    gpus = drives = 0
    for info in infos:
        if info.kind == "gpu":
            colour, gpus = _GPUS[min(gpus, len(_GPUS) - 1)], gpus + 1
        elif info.kind == "disk":
            colour, drives = _DRIVES[drives % len(_DRIVES)], drives + 1
        else:
            colour = _CPU if info.kind == "cpu" else _RAM
        visible = info.kind != "disk" or info.source == "C:"
        result.append(MetricSetting(info.id, visible, colour))
    return result


def _merge(
    stored: object, found: list[MetricSetting], move: bool
) -> tuple[list[MetricSetting], list[dict[object, object]]]:
    """Stored metric settings in stored order, then found metrics not stored yet; and the
    stored entries of metrics not found. With `move`, drives on an old default colour get the
    new one."""
    if stored is None:
        return found, []
    if not isinstance(stored, list):
        log.warning("settings: metrics is %r, using defaults", stored)
        return found, []
    by_id = {m.id: m for m in found}
    result: list[MetricSetting] = []
    missing: list[dict[object, object]] = []
    seen: set[str] = set()
    moved = False
    for entry in stored:
        metric_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(metric_id, str) or metric_id in seen:
            log.warning("settings: metrics entry skipped: %r", entry)
            continue
        seen.add(metric_id)
        if metric_id not in by_id:
            log.info("settings: metric %s not found, kept for when it returns", metric_id)
            missing.append(entry)
            continue
        metric = by_id[metric_id]
        _fill(metric, entry, f"metrics {metric_id} ")
        if move and metric_id.startswith("disk_") and metric.colour.upper() in _OLD_DRIVES:
            metric.colour = _DRIVES[_OLD_DRIVES.index(metric.colour.upper())]
            moved = True
        if metric.warn > metric.crit:
            log.warning("settings: metrics %s warn above crit, using 80/95", metric_id)
            metric.warn, metric.crit = 80.0, 95.0
        result.append(metric)
    if moved:
        log.info("settings: drive colours moved to the new defaults")
    kept = {m.id for m in result}
    return result + [m for m in found if m.id not in kept], missing


def _fill(target: Settings | MetricSetting, d: dict[object, object], where: str) -> None:
    """Set each field of `target` found in `d`, checked; `metrics`, `missing` and `id` are left
    alone."""
    for key, default in vars(target).items():
        if key in d and key not in ("metrics", "missing", "id"):
            setattr(target, key, _checked(key, where + key, d[key], default))


def _checked(key: str, where: str, value: object, default: object) -> object:
    """`value` if it suits field `key` (numbers clamped to their limits), else `default`, logged."""
    if isinstance(default, bool):
        ok = isinstance(value, bool)
    elif isinstance(default, int | float):
        number = _number(key, where, value)
        if number is not None:
            return round(number) if isinstance(default, int) else float(number)
        ok = False
    elif key in ("mode", "view"):
        ok = value in MODES
    elif key == "language":
        ok = value in LANGUAGES
    elif key == "name":
        if isinstance(value, str) and len(value.strip()) <= NAME_MAX:
            return value.strip()
        ok = False
    else:  # colour
        ok = isinstance(value, str) and _COLOUR.fullmatch(value) is not None
    if ok:
        return value
    log.warning("settings: %s is %r, using %r", where, value, default)
    return default


def _number(key: str, where: str, value: object) -> float | None:
    """`value` clamped to the limits of `key` (logged when clamped), or None when not a number."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    lo, hi = _RANGES[key]
    clamped = min(max(value, lo), hi)
    if clamped != value:
        log.warning("settings: %s %r out of %s-%s, using %s", where, value, lo, hi, clamped)
    return clamped
