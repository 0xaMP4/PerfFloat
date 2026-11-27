"""Drawing maths: colours, % text, y scale, graph lines and pixel sizes.

Purpose: the pure calculations behind every view, so views stay thin and testable.
No window, no tkinter.
"""

from bisect import bisect_left
from operator import itemgetter

from perffloat.history import Point
from perffloat.settings import MetricSetting, Settings
from perffloat.texts import t

WARNING, CRITICAL = "#FF9F1C", "#F14C4C"  # DESIGN.md
SLEEP_STEPS = 3  # two readings further apart than this many intervals are not joined (ISS-022)
LINE_MIN = 4  # coordinates of two points: the shortest line a Canvas draws
COLUMN_PX = 2  # a graph keeps at most KEEP readings per 2 pixels: about 2 per pixel (ISS-043)
KEEP = 4  # first, lowest, highest, last
MARK_NEAR = 4  # a compact mean this many points from the current value sits at the fill edge
TIME = itemgetter(0)

Box = tuple[float, float, float, float]  # left, top, right, bottom


def colour_for(value: float | None, metric: MetricSetting) -> str:
    """The metric's colour, or the warning / critical colour from its thresholds on (R12)."""
    if value is None or value < metric.warn:
        return metric.colour
    return CRITICAL if value >= metric.crit else WARNING


def fmt_pct(value: float | None) -> str:
    """A reading as "23 %", or "n/a" ("n/d" in French) when unreadable."""
    return t("n/a") if value is None else f"{value:.0f} %"


def to_y(value: float, y_min: float, y_max: float, top: float, bottom: float) -> float:
    """Screen y of `value`: y_min at the bottom, y_max at the top, clamped inside."""
    value = min(max(value, y_min), y_max)
    return bottom - (value - y_min) * (bottom - top) / (y_max - y_min)


def gauge_fill(value: float | None, s: Settings, top: float, bottom: float) -> float | None:
    """Screen y where a gauge's fill starts (it ends at `bottom`), or None for n/a (R5)."""
    return None if value is None else to_y(value, s.y_min, s.y_max, top, bottom)


def mean_mark(value: float | None, mean: float | None) -> str:
    """How the compact mean tick is drawn: "light" above the fill, "dark" inside it, "edge"
    (light and longer) within MARK_NEAR points of `value`; "light" when either is missing (R5)."""
    if value is None or mean is None:
        return "light"
    if abs(mean - value) <= MARK_NEAR:
        return "edge"
    return "light" if mean > value else "dark"


def bar_text(metric_id: str, label: str, value: float | None) -> tuple[str, str]:
    """The short label ("GPU0", "C:", "CPU", "RAM") and % text that gauges and the bar show."""
    return (metric_id.upper() if metric_id.startswith("gpu") else label), fmt_pct(value)


def column_s(s: Settings, box: Box) -> float:
    """Seconds shown by one graph column (COLUMN_PX pixels) of `box`."""
    return COLUMN_PX * s.x_range_s / (box[2] - box[0])


def _keep(run: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The first, lowest, highest and last reading of `run`, in time order."""
    if len(run) <= KEEP:
        return run
    middle = run[1:-1]
    low, high = min(middle, key=itemgetter(1)), max(middle, key=itemgetter(1))
    return [run[0], *sorted({low, high}), run[-1]]


def thin(points: list[Point], column: float) -> list[Point]:
    """`points` with at most 4 readings per `column` seconds: the first, lowest, highest and
    last of each unbroken run (peaks stay). Gaps (None) are kept and end a run; thinning
    twice changes nothing."""
    out: list[Point] = []
    run: list[tuple[float, float]] = []
    at = None
    for time, value in points:
        here = time // column  # columns are fixed in time, so a scrolling line does not jitter
        if value is None or here != at:
            out += _keep(run)
            run, at = [], here
        if value is None:
            out.append((time, None))
        else:
            run.append((time, value))
    return out + _keep(run)


class Thinned:
    """One metric's readings, thinned as they come in, so a tick reads only the new ones."""

    def __init__(self, column: float) -> None:
        """Thin per `column` seconds."""
        self.column = column
        self.points: list[Point] = []

    def add(self, new: list[Point]) -> None:
        """Add the readings of `new` that are newer than the kept ones; only the last column
        is thinned again."""
        i = 0
        if self.points:
            last = self.points[-1][0]
            new = [p for p in new if p[0] > last]
            i = bisect_left(self.points, last // self.column * self.column, key=TIME)
        if new:
            self.points[i:] = thin(self.points[i:] + new, self.column)

    def since(self, start: float) -> list[Point]:
        """The kept readings from `start` on; older ones are dropped."""
        del self.points[: bisect_left(self.points, start, key=TIME)]
        return self.points


def graph_points(series: list[Point], now: float, s: Settings, box: Box) -> list[list[float]]:
    """Canvas line coordinates `[x0, y0, x1, y1, ...]`, one list per unbroken segment.

    `now` is the right edge, `x_range_s` earlier the left edge; older points are left
    out. y goes from `y_min` to `y_max`. The readings are thinned first (`thin`), so the
    cost is per pixel, not per point (ISS-043). The line breaks at a gap (None) and
    between two readings more than SLEEP_STEPS times the update interval apart (sleep, a
    paused program), never inside one column. Readings taken at a slower interval than
    today's are measured against their own spacing (the last step that was not a sleep), so
    lowering the interval keeps the old line (ISS-036). A segment of one point makes no
    line and is left out.
    """
    left, top, right, bottom = box
    start = now - s.x_range_s
    column = column_s(s, box)
    interval = s.interval_ms / 1000
    readings = thin([p for p in series if start <= p[0] <= now], column)
    # The first spacing is the smaller of the first two steps: one of them may be a sleep.
    steps = [b[0] - a[0] for a, b in zip(readings[:2], readings[1:3], strict=False)]
    spacing = min(steps) if len(steps) > 1 else 0.0
    # shortcut: thinned steps feed `spacing`, so a pause under ~3 columns may be drawn joined.
    floor = max(SLEEP_STEPS * interval, column)  # never a break inside one column
    segments: list[list[float]] = []
    segment: list[float] = []
    last_t = start
    for time, value in readings:  # plain comparisons: this loop runs for every kept reading
        step = time - last_t
        if value is None or (segment and step > floor and step > SLEEP_STEPS * spacing):
            segments.append(segment)
            segment = []
        elif segment:
            spacing = step
        if value is not None:
            x = left + (time - start) * (right - left) / s.x_range_s
            segment += [x, to_y(value, s.y_min, s.y_max, top, bottom)]
            last_t = time
    segments.append(segment)
    return [line for line in segments if len(line) >= LINE_MIN]


def zoom(s: Settings) -> float:
    """The full and compact views' size over their normal one (R25); the bar keeps its own."""
    return s.size / 100


def scaled(px: int, scale: float) -> int:
    """`px` (a DESIGN.md size at 100 %) in whole pixels at `scale`, halves rounded up (R22)."""
    return int(px * scale + 0.5)
