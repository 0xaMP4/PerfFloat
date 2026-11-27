"""The views of the three modes, drawn on a canvas: full rows, compact gauges, the bar.

Purpose: show each visible metric as a row with label, current %, mean and graph (R4), as a
gauge (R5) or as one bar entry (R6). Canvas items are made once and then moved or recoloured;
the maths comes from `look`.
"""

import tkinter as tk
from dataclasses import dataclass, field, replace
from tkinter import font

from perffloat.history import Point
from perffloat.settings import MetricSetting, Settings
from perffloat.texts import t
from perffloat.ui.look import (
    bar_text,
    colour_for,
    fmt_pct,
    gauge_fill,
    graph_points,
    mean_mark,
    scaled,
    zoom,
)

# DESIGN.md colours and sizes (px at 100 %)
TEXT, SECONDARY, GRAPH_BG = "#D4D4D4", "#8A8A8A", "#181818"
BACKGROUND, BORDER, ACTIVE = "#1E1E1E", "#3C3C3C", "#3794FF"  # also the settings window's
PAD, ROW, GAP, SPACE = 8, 52, 6, 6  # SPACE: between label, mean and %; graph = row - text line
LABEL_MIN = 40  # a label gets at least this much room ("GPU 0"), or the mean is dropped
GAUGE_W, GAUGE_H, GAUGE_GAP, TICK = 22, 80, 8, 2
TEXT_GAP = 2  # between a gauge and its % (DESIGN.md gives none)
MARK_EXTRA = 3  # an edge tick (mean next to the fill) is this much longer on each side
MARK_COLOURS = {"light": TEXT, "dark": BACKGROUND, "edge": TEXT}
BAR, LABEL_GAP, ENTRY_GAP = 22, 4, 12  # bar height; label to %; one entry to the next
FILL_SHARE = 0.25  # the fill under a line: 25 % of its colour over the graph background


@dataclass
class Row:
    """The canvas items of one metric's row."""

    metric: MetricSetting
    label: int
    avg: int
    pct: int
    box: tuple[float, float, float, float]  # the graph area
    lines: list[tuple[int, int]] = field(default_factory=list)  # (fill, line) per segment


def shade(colour: str) -> str:
    """`colour` ("#RRGGBB") at FILL_SHARE over the graph background, as "#RRGGBB".

    Raises ValueError when `colour` is not "#RRGGBB".
    """
    a, b = int(colour[1:], 16), int(GRAPH_BG[1:], 16)
    parts = [(a >> s & 255) * FILL_SHARE + (b >> s & 255) * (1 - FILL_SHARE) for s in (16, 8, 0)]
    return "#" + "".join(f"{round(p):02X}" for p in parts)


def name_of(m: MetricSetting, labels: dict[str, str], short: bool = False) -> str:
    """The name `m` is shown with: the owner's (R24), else its label (`short`: "GPU0" as gauges
    and the bar show it)."""
    if m.name:
        return m.name
    label = labels.get(m.id, m.id)
    return bar_text(m.id, label, None)[0] if short else label


def fit(text: str, face: font.Font, width: float) -> str:
    """`text`, cut and ended with "…" when it is wider than `width` pixels."""
    if face.measure(text) <= width:
        return text
    while text and face.measure(text + "…") > width:
        text = text[:-1]
    return text + "…"


class FullView:
    """The rows of the visible metrics, below `top` on `canvas`."""

    def __init__(
        self, canvas: tk.Canvas, s: Settings, labels: dict[str, str], scale: float, top: int
    ) -> None:
        """Make every row's items at the size setting; `labels` maps metric ids to names, `scale`
        is the DPI scale."""
        self.canvas, self.settings = canvas, s
        # R25: pixels at scale x size, fonts in whole points x size (Tk scales points itself).
        scale *= zoom(s)
        small = font.Font(canvas, family="Segoe UI", size=scaled(9, zoom(s)))
        big = font.Font(canvas, family="Segoe UI Semibold", size=scaled(10, zoom(s)))
        pad, row, gap, space = (scaled(px, scale) for px in (PAD, ROW, GAP, SPACE))
        # The graph starts under the tallest text line, so it never covers letters (S08b audit #3).
        text_h = max(f.metrics("linespace") for f in (small, big))
        self.width = scaled(s.width, scale)
        left, right = pad, self.width - pad
        avg_x = right - big.measure("100 %") - space
        label_width = avg_x - small.measure(t("avg", value="100 %")) - space - left
        # A narrow window has no room for the mean: drop it, the label takes its place (ISS-048).
        with_mean = label_width >= scaled(LABEL_MIN, scale)
        if not with_mean:
            label_width = avg_x - left
        shown = [m for m in s.metrics if m.visible]
        self.rows: list[Row] = []
        for i, m in enumerate(shown):
            y = top + pad + i * (row + gap)
            name = fit(name_of(m, labels), small, label_width)
            self.rows.append(
                Row(
                    m,
                    canvas.create_text(left, y, text=name, anchor="nw", fill=SECONDARY, font=small),
                    canvas.create_text(
                        avg_x,
                        y,
                        anchor="ne",
                        fill=SECONDARY,
                        font=small,
                        state="normal" if with_mean else "hidden",
                    ),
                    canvas.create_text(right, y, anchor="ne", font=big),
                    (left, y + text_h, right, y + row),
                )
            )
            canvas.create_rectangle(*self.rows[-1].box, fill=GRAPH_BG, width=0)
        self.height = 2 * pad + len(shown) * row + max(len(shown) - 1, 0) * gap
        if not shown:  # as compact and bar do (ISS-050)
            self.height = 2 * pad + show_hint(canvas, left, top + pad, small)[1]

    def update(
        self,
        now: float,
        current: dict[str, float | None],
        means: dict[str, float | None],
        series: dict[str, list[Point]],
    ) -> None:
        """Show the readings at `now`: current %, mean, and the graph of `series`."""
        c = self.canvas
        for row in self.rows:
            value = current.get(row.metric.id)
            colour = colour_for(value, row.metric)
            pct_colour = SECONDARY if value is None else colour
            c.itemconfigure(row.pct, text=fmt_pct(value), fill=pct_colour)
            c.itemconfigure(row.avg, text=t("avg", value=fmt_pct(means.get(row.metric.id))))
            segments = graph_points(series.get(row.metric.id, []), now, self.settings, row.box)
            while len(row.lines) < len(segments):  # new items only when a graph has more breaks
                row.lines.append((c.create_polygon(0, 0, 0, 0, 0, 0), c.create_line(0, 0, 0, 0)))
            bottom = row.box[3]
            for i, (fill, line) in enumerate(row.lines):
                if i >= len(segments):
                    c.itemconfigure(fill, state="hidden")
                    c.itemconfigure(line, state="hidden")
                    continue
                seg = segments[i]
                c.coords(fill, *seg, seg[-2], bottom, seg[0], bottom)
                c.coords(line, *seg)
                c.itemconfigure(fill, state="normal", fill=shade(colour), outline="")
                c.itemconfigure(line, state="normal", fill=colour, width=1)


def show_hint(canvas: tk.Canvas, x: float, y: float, face: font.Font) -> tuple[int, int]:
    """Write "No metric shown" at `x`, `y` (top left); returns its width and height."""
    text = t("no_metric")
    canvas.create_text(x, y, text=text, anchor="nw", fill=SECONDARY, font=face)
    return face.measure(text), face.metrics("linespace")


@dataclass
class Gauge:
    """The canvas items of one metric's gauge."""

    metric: MetricSetting
    fill: int
    tick: int  # the mean
    pct: int
    label: int
    box: tuple[float, float, float, float]  # the gauge area


class CompactView:
    """One vertical gauge per visible metric, side by side below `top` on `canvas` (R5)."""

    def __init__(
        self, canvas: tk.Canvas, s: Settings, labels: dict[str, str], scale: float, top: int
    ) -> None:
        """Make every gauge's items at the size setting; `labels` maps metric ids to names,
        `scale` is the DPI scale."""
        self.canvas, self.settings = canvas, s
        scale *= zoom(s)  # as FullView (R25)
        self.extra = scaled(MARK_EXTRA, scale)
        small = font.Font(canvas, family="Segoe UI", size=scaled(9, zoom(s)))
        big = font.Font(canvas, family="Segoe UI Semibold", size=scaled(9, zoom(s)))
        pad, gauge_w, gauge_h, gap, tick, space = (
            scaled(px, scale) for px in (PAD, GAUGE_W, GAUGE_H, GAUGE_GAP, TICK, TEXT_GAP)
        )
        shown = [m for m in s.metrics if m.visible]
        originals = [name_of(replace(m, name=""), labels, short=True) for m in shown]
        # A column is as wide as "100 %" and the original names, so no text runs into the next
        # gauge; a longer name of the owner's is cut to it (owner, ISS-090).
        column = max([gauge_w, big.measure("100 %")] + [small.measure(n) for n in originals])
        names = [fit(name_of(m, labels, short=True), small, column) for m in shown]
        gauge_top, gauge_bottom = top + pad, top + pad + gauge_h
        pct_y = gauge_bottom + space
        label_y = pct_y + big.metrics("linespace")
        self.rows: list[Gauge] = []
        for i, (m, name) in enumerate(zip(shown, names, strict=True)):
            mid = pad + i * (column + gap) + column / 2
            box = (mid - gauge_w / 2, gauge_top, mid + gauge_w / 2, gauge_bottom)
            canvas.create_rectangle(*box, fill=GRAPH_BG, width=0)
            self.rows.append(
                Gauge(
                    m,
                    canvas.create_rectangle(*box, width=0, state="hidden"),
                    canvas.create_line(box[0], 0, box[2], 0, fill=SECONDARY, width=tick),
                    canvas.create_text(mid, pct_y, anchor="n", font=big),
                    canvas.create_text(
                        mid, label_y, text=name, anchor="n", fill=SECONDARY, font=small
                    ),
                    box,
                )
            )
            canvas.itemconfigure(self.rows[-1].tick, state="hidden")
        self.width = 2 * pad + len(shown) * column + max(len(shown) - 1, 0) * gap
        self.height = label_y + small.metrics("linespace") + pad - top
        if not shown:
            hint_w, hint_h = show_hint(canvas, pad, top + pad, small)
            self.width, self.height = 2 * pad + hint_w, 2 * pad + hint_h

    def update(
        self,
        now: float,
        current: dict[str, float | None],
        means: dict[str, float | None],
        series: dict[str, list[Point]],
    ) -> None:
        """Show the readings: fill to the current %, tick at the mean, drawn as `mean_mark` says
        (`now`, `series` unused)."""
        c = self.canvas
        for g in self.rows:
            value = current.get(g.metric.id)
            colour = colour_for(value, g.metric)
            left, top, right, bottom = g.box
            y = gauge_fill(value, self.settings, top, bottom)
            if y is None:
                c.itemconfigure(g.fill, state="hidden")
            else:
                c.coords(g.fill, left, y, right, bottom)
                c.itemconfigure(g.fill, state="normal", fill=colour)
            mean_value = means.get(g.metric.id)
            mean = gauge_fill(mean_value, self.settings, top, bottom)
            if mean is None:
                c.itemconfigure(g.tick, state="hidden")
            else:
                mark = mean_mark(value, mean_value)
                extra = self.extra if mark == "edge" else 0
                c.coords(g.tick, left - extra, mean, right + extra, mean)
                c.itemconfigure(g.tick, state="normal", fill=MARK_COLOURS[mark])
            pct_colour = SECONDARY if value is None else colour
            c.itemconfigure(g.pct, text=fmt_pct(value), fill=pct_colour)


@dataclass
class Entry:
    """The % and mean items of one metric in the bar."""

    metric: MetricSetting
    pct: int
    avg: int


class BarView:
    """One line "CPU 23 % 18 %  GPU0 7 % 5 %" (current %, then the grey mean) at `top` on
    `canvas`, one entry per visible metric (R6)."""

    lines = 1

    def __init__(
        self, canvas: tk.Canvas, s: Settings, labels: dict[str, str], scale: float, top: int
    ) -> None:
        """Make every entry's items; `labels` maps metric ids to names, `scale` is the DPI scale;
        on two lines the first line takes the odd entry."""
        self.canvas = canvas
        small = font.Font(canvas, family="Segoe UI", size=9)
        big = font.Font(canvas, family="Segoe UI Semibold", size=10)
        pad, gap, space = (scaled(px, scale) for px in (PAD, ENTRY_GAP, LABEL_GAP))
        up = max(f.metrics("ascent") for f in (small, big))
        down = max(f.metrics("descent") for f in (small, big))
        # Two lines are each only as high as the text, so that they fit in a taskbar.
        self.line = up + down if self.lines > 1 else max(scaled(BAR, scale), up + down)
        self.height = self.lines * self.line
        mid = top + self.height / 2
        pct_w = big.measure("100 %")  # every % and mean gets the widest one's room:
        avg_w = small.measure("100 %")  # entries never move
        shown = [m for m in s.metrics if m.visible]
        per_line = max(1, -(-len(shown) // self.lines))  # rounded up
        x: float = pad
        self.width = 0
        self.rows: list[Entry] = []
        for i, m in enumerate(shown):
            if i % per_line == 0:
                x = pad
            # one baseline a line, as much room above as below
            base = top + i // per_line * self.line + (self.line - up - down) // 2 + up
            y_small, y_big = base + small.metrics("descent"), base + big.metrics("descent")
            name = name_of(m, labels, short=True)
            canvas.create_text(x, y_small, text=name, anchor="sw", fill=SECONDARY, font=small)
            x += small.measure(name) + space
            pct = canvas.create_text(x + pct_w, y_big, anchor="se", font=big)  # right-aligned
            avg = canvas.create_text(
                x + pct_w + space + avg_w, y_small, anchor="se", fill=SECONDARY, font=small
            )
            self.rows.append(Entry(m, pct, avg))
            x += pct_w + space + avg_w + gap
            self.width = max(self.width, int(x - gap + pad))
        if not self.rows:
            hint_w, hint_h = show_hint(canvas, pad, mid - small.metrics("linespace") / 2, small)
            self.width = 2 * pad + hint_w

    def update(
        self,
        now: float,
        current: dict[str, float | None],
        means: dict[str, float | None],
        series: dict[str, list[Point]],
    ) -> None:
        """Show the current %s and the means in grey (`now` and `series` unused)."""
        for e in self.rows:
            value = current.get(e.metric.id)
            colour = SECONDARY if value is None else colour_for(value, e.metric)
            self.canvas.itemconfigure(e.pct, text=fmt_pct(value), fill=colour)
            self.canvas.itemconfigure(e.avg, text=fmt_pct(means.get(e.metric.id)))


class TwoLineBar(BarView):
    """The bar's entries shared over two lines: docked in a taskbar too narrow for one line but
    high enough for two (ISS-076)."""

    lines = 2
