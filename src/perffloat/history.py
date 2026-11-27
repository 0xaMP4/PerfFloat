"""History: recent samples per metric, their means, and gaps.

Purpose: keep the last `keep_seconds` of readings of each metric, give them
back for drawing (`series`), average them over a window (`mean`) and save or
reload them (`json_of` one metric at a time, `from_dict`; `to_dict` is the shape `json_of`
matches). A gap is a point `(t, None)`: the line
breaks there and the mean skips it. Time is passed in; imports nothing from
the project.
"""

import json
import logging
import math
from bisect import bisect_left, bisect_right

log = logging.getLogger(__name__)

Point = tuple[float, float | None]
NAME_IN_LOG = 40  # longest metric name quoted in a log line, in characters


class History:
    """Recent `(time, value)` points of each metric, oldest first."""

    def __init__(self, keep_seconds: float) -> None:
        """Keep the points of the last `keep_seconds`."""
        self.keep = keep_seconds
        # Per metric: two lists of the same length, times sorted (for bisect).
        self._times: dict[str, list[float]] = {}
        self._values: dict[str, list[float | None]] = {}
        self.damaged = False  # set by from_dict when the saved data was rejected

    def add(self, t: float, sample: dict[str, float | None]) -> None:
        """Store one sample taken at time `t`; points older than `t - keep` go.

        NaN or infinity is stored as None: saved as is, it would make the whole file damaged
        at the next start (ISS-026).
        """
        if any(times and t < times[-1] for times in self._times.values()):
            self.mark_gap(t)  # clock moved back: every metric loses its "future" points
        for metric_id, value in sample.items():
            self._put(metric_id, t, value if value is None or math.isfinite(value) else None)

    def series(self, metric_id: str, since: float) -> list[Point]:
        """Points of `metric_id` from time `since` on (empty if unknown)."""
        times = self._times.get(metric_id, [])
        i = bisect_left(times, since)
        return list(zip(times[i:], self._values[metric_id][i:], strict=True)) if times else []

    def mean(self, metric_id: str, window: float, now: float) -> float | None:
        """Average of the readings from `now - window` to `now`, skipping None and gaps."""
        times = self._times.get(metric_id, [])
        start, end = bisect_left(times, now - window), bisect_right(times, now)
        found = [v for v in self._values[metric_id][start:end] if v is not None] if times else []
        return sum(found) / len(found) if found else None

    def mark_gap(self, t: float) -> None:
        """Break every metric's line at `t` (the program was off, or the clock jumped)."""
        for metric_id in self._times:
            self._put(metric_id, t, None)

    def to_dict(self) -> dict[str, dict[str, list[list[float | None]]]]:
        """The points as plain JSON data: `{"series": {id: [[t, value], ...]}}`."""
        return {
            "series": {
                metric_id: [[t, v] for t, v in zip(times, self._values[metric_id], strict=True)]
                for metric_id, times in self._times.items()
            }
        }

    def ids(self) -> list[str]:
        """The metrics held, in the order of `to_dict`."""
        return list(self._times)

    def json_of(self, metric_id: str) -> str:
        """`"id": [[t, value], ...]`: one metric's entry of `to_dict` as JSON text, so a save
        can be made one metric at a time (ISS-067)."""
        points = list(
            zip(self._times.get(metric_id, []), self._values.get(metric_id, []), strict=True)
        )
        return f"{json.dumps(metric_id)}: {json.dumps(points)}"

    @classmethod
    def from_dict(cls, d: object, now: float, keep: float) -> "History":
        """History saved in the shape of `to_dict`, reloaded at `now`, with a gap for the time off.

        Points older than `now - keep` or after `now` are dropped, values clamped
        to 0-100. Damaged data gives an empty history with `damaged` set (logged).
        """
        history = cls(keep)
        try:
            saved = _read_series(d)
        except (ValueError, OverflowError) as err:  # OverflowError: an int too big for a float
            log.warning("history: damaged data, starting empty (%s)", err)
            history.damaged = True
            return history
        for metric_id, points in saved.items():
            for t, v in points:
                if now - keep <= t <= now:
                    history._put(metric_id, t, None if v is None else min(max(v, 0.0), 100.0))
        history.mark_gap(now)
        return history

    def _put(self, metric_id: str, t: float, value: float | None) -> None:
        times = self._times.setdefault(metric_id, [])
        values = self._values.setdefault(metric_id, [])
        if times and t < times[-1]:
            # Clock moved back (time change, via mark_gap): later points are now "in the future".
            cut = bisect_left(times, t)
            del times[cut:], values[cut:]
        times.append(t)
        values.append(value)
        old = bisect_left(times, t - self.keep)
        if old:
            del times[:old], values[:old]


def _is_number(x: object) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x)


def _read_series(d: object) -> dict[str, list[Point]]:
    """The checked points of stored data; ValueError saying what is damaged."""
    if not isinstance(d, dict) or not isinstance(d.get("series"), dict):
        raise ValueError("no series")
    out: dict[str, list[Point]] = {}
    for metric_id, points in d["series"].items():
        name = str(metric_id)[:NAME_IN_LOG]
        if not isinstance(metric_id, str) or not isinstance(points, list):
            raise ValueError(f"metric {name!r} is not a list")
        checked: list[Point] = []
        for p in points:
            match p:
                case [t, v] if _is_number(t):
                    pass
                case _:
                    raise ValueError(f"bad point in {name!r}")
            if not (v is None or _is_number(v)):
                raise ValueError(f"bad value in {name!r}")
            if checked and t < checked[-1][0]:
                raise ValueError(f"times out of order in {name!r}")
            checked.append((float(t), None if v is None else float(v)))
        out[metric_id] = checked
    return out
