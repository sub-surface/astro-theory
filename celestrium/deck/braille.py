"""Braille canvas (2x4 dots per cell) with per-cell colour, and small plots built on it.

The canvas is pure: it returns rows of (text, colour) runs, which the Textual layer turns into Rich Text and the
agent layer ignores. Plots mark measured points with filled dots and modelled curves with a sparse dotted line,
so measurement and model are never drawn the same way.
"""
from __future__ import annotations

import math
from typing import Iterable, List, Optional, Sequence, Tuple

_BITS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))   # [row][col] inside a cell
BLOCKS = " ▁▂▃▄▅▆▇█"


class Canvas:
    def __init__(self, cols: int, rows: int):
        self.cols, self.rows = max(1, cols), max(1, rows)
        self.w, self.h = self.cols * 2, self.rows * 4
        self.bits = [[0] * self.cols for _ in range(self.rows)]
        self.colour: List[List[Optional[str]]] = [[None] * self.cols for _ in range(self.rows)]
        self.text: dict = {}

    def dot(self, x: float, y: float, colour: Optional[str] = None):
        xi, yi = int(round(x)), int(round(y))
        if 0 <= xi < self.w and 0 <= yi < self.h:
            r, c = yi // 4, xi // 2
            self.bits[r][c] |= _BITS[yi % 4][xi % 2]
            if colour:
                self.colour[r][c] = colour

    def line(self, x0, y0, x1, y1, colour=None, dash: int = 0):
        n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        for i in range(n + 1):
            if dash and (i // dash) % 2:
                continue
            t = i / max(n, 1)
            self.dot(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, colour)

    def put(self, col: int, row: int, s: str, colour: Optional[str] = None):
        """Overlay plain text at a cell position (labels)."""
        for i, ch in enumerate(s):
            if 0 <= col + i < self.cols and 0 <= row < self.rows:
                self.text[(row, col + i)] = (ch, colour)

    def runs(self) -> List[List[Tuple[str, Optional[str]]]]:
        out = []
        for r in range(self.rows):
            row, cur, buf = [], None, []
            for c in range(self.cols):
                if (r, c) in self.text:
                    ch, col = self.text[(r, c)]
                else:
                    b = self.bits[r][c]
                    ch, col = (chr(0x2800 + b) if b else " "), self.colour[r][c]
                if col != cur and buf:
                    row.append(("".join(buf), cur)); buf = []
                cur = col; buf.append(ch)
            if buf:
                row.append(("".join(buf), cur))
            out.append(row)
        return out

    def lines(self) -> List[str]:
        return ["".join(t for t, _ in row) for row in self.runs()]


def sparkline(values: Sequence[float], width: int = 24, invert: bool = False) -> str:
    """Block sparkline of the last `width` values (invert=True for magnitudes: brighter is up)."""
    v = [x for x in values if x is not None and math.isfinite(x)][-width:]
    if not v:
        return ""
    lo, hi = min(v), max(v)
    span = (hi - lo) or 1.0
    out = []
    for x in v:
        f = (x - lo) / span
        if invert:
            f = 1 - f
        out.append(BLOCKS[1 + int(round(f * 7))])
    return "".join(out)


def _nice_ticks(lo, hi, n=4):
    span = hi - lo
    if span <= 0:
        return [lo]
    step = 10 ** math.floor(math.log10(span / n))
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= n:
            step *= m
            break
    t = math.ceil(lo / step) * step
    out = []
    while t <= hi + 1e-12:
        out.append(round(t, 10)); t += step
    return out


def plot(series: Iterable[dict], cols: int = 60, rows: int = 12, invert_y: bool = False,
         xlim=None, ylim=None, xlabel: str = "", ylabel: str = "") -> List[List[Tuple[str, Optional[str]]]]:
    """Scatter/line plot. Each series: {x, y, yerr?, colour?, kind: 'points'|'line'|'model'}.
    Returns rows of runs including a left axis gutter (8 cells) and a bottom tick row."""
    series = [s for s in series if len(s.get("x", [])) > 0]
    gut = 8
    cv = Canvas(cols - gut, rows - 1)
    xs = [x for s in series for x in s["x"] if math.isfinite(x)]
    ys = [y for s in series for y in s["y"] if math.isfinite(y)]
    if not xs:
        return [[("no data", "dim")]]
    x0, x1 = xlim or (min(xs), max(xs))
    y0, y1 = ylim or (min(ys), max(ys))
    if x1 == x0: x1 = x0 + 1
    if y1 == y0: y1 = y0 + 1
    pad = (y1 - y0) * 0.06; y0 -= pad; y1 += pad

    def px(x): return (x - x0) / (x1 - x0) * (cv.w - 1)
    def py(y):
        f = (y - y0) / (y1 - y0)
        return (f if invert_y else 1 - f) * (cv.h - 1)

    for s in series:
        col, kind = s.get("colour"), s.get("kind", "points")
        pts = [(a, b) for a, b in zip(s["x"], s["y"]) if math.isfinite(a) and math.isfinite(b)]
        if kind in ("line", "model"):
            for (a, b), (c, d) in zip(pts, pts[1:]):
                cv.line(px(a), py(b), px(c), py(d), col, dash=2 if kind == "model" else 0)
        else:
            errs = s.get("yerr")
            for i, (a, b) in enumerate(pts):
                if errs is not None and i < len(errs) and errs[i] and math.isfinite(errs[i]):
                    cv.line(px(a), py(b - errs[i]), px(a), py(b + errs[i]), col)
                cv.dot(px(a), py(b), col)
    body = cv.runs()
    yt = _nice_ticks(min(y0, y1), max(y0, y1), max(2, rows // 4))
    labels = {}
    for t in yt:
        r = int(round(py(t) / 4))
        if 0 <= r < cv.rows:
            labels[r] = f"{t:g}"
    out = []
    for r, row in enumerate(body):
        lab = labels.get(r, "")
        out.append([(f"{lab:>{gut - 1}}┤" if lab else " " * (gut - 1) + "│", "dim")] + row)
    xt = _nice_ticks(x0, x1, max(2, (cols - gut) // 14))
    axis = [" "] * (cols - gut)
    for t in xt:
        c = int(round(px(t) / 2)); s = f"{t:g}"
        for i, ch in enumerate(s):
            if 0 <= c + i < len(axis):
                axis[c + i] = ch
    out.append([(" " * (gut - 1) + "└", "dim"), ("".join(axis), "dim")])
    if xlabel or ylabel:
        out.append([(f"{'':>{gut}}{xlabel}   {('y: ' + ylabel) if ylabel else ''}", "dim")])
    return out


def mollweide(lon_deg: float, lat_deg: float) -> Tuple[float, float]:
    """Mollweide projection -> (x in [-2, 2], y in [-1, 1]); longitude increases to the left (sky convention)."""
    lam = -math.radians(((lon_deg + 180) % 360) - 180)
    phi = math.radians(lat_deg)
    th = phi
    for _ in range(20):
        f = 2 * th + math.sin(2 * th) - math.pi * math.sin(phi)
        d = 2 + 2 * math.cos(2 * th)
        if abs(d) < 1e-12:
            break
        th -= f / d
    return 2 / math.pi * lam * math.cos(th), math.sin(th)
