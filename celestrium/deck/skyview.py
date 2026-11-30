"""The Sky screen: a planisphere of the site's sky with every target, the Moon and the dipoles."""
from __future__ import annotations

import json
import random
import time
import webbrowser
from pathlib import Path
from typing import Callable, Dict, List, Optional

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.command import Hit, Hits, Provider
from textual.system_commands import SystemCommandsProvider
from textual.theme import Theme
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Footer, Input, OptionList, Static
from textual.widgets.option_list import Option

from . import chime, model, splash
from .braille import plot, sparkline
from .export import PALETTES
from .fmt import clock, clock_range, countdown, pm  # noqa: F401
from .wire import TCRB, Binary
from .ui import CanvasView  # noqa: F401
from .objects import ObjectScreen


# ======================================================================================================== sky
CLASS_STYLE = {"rn": ("◆", "sig3"), "nova+symbiotic": ("◆", "accent"), "symbiotic": ("•", "accent2"), "nova": ("·", "dim")}


def planisphere(d: Dict, cols: int, rows: int, show: set):
    """Zenith-centred alt/az map: north up, east LEFT (as seen looking up). r = (90 - alt) / 90."""
    import math as m
    from .braille import Canvas
    cv = Canvas(cols, rows)
    R = min(cv.w / 2 - 2, (cv.h / 2 - 2) * 1.0)
    cx, cy = cv.w / 2, cv.h / 2
    asp = 1.0                             # a 2x4-dot cell in a ~1:2 terminal cell gives ~square dots

    def xy(alt, az):
        r = (90 - alt) / 90 * R
        a = m.radians(az)
        return cx - r * m.sin(a) * 1.0, cy - r * m.cos(a) / asp * 1.0

    for ring, col in ((0, "dim"), (30, "grid"), (60, "grid")):
        for k in range(0, 360, 2 if ring == 0 else 4):
            x, y = xy(ring, k)
            cv.dot(x, y, col)
    for alt, az in d.get("galactic_plane", []):
        x, y = xy(max(alt, 0), az)
        cv.dot(x, y, "grid"); cv.dot(x + 1, y, "grid")
    for alt, az, cls, name in ((t["alt"], t["az"], t["cls"], t["name"]) for t in d["targets"]):
        if cls not in show:
            continue
        x, y = xy(alt, az)
        st = CLASS_STYLE.get(cls, ("·", "dim"))[1]
        cv.dot(x, y, st)
        if cls in ("rn", "nova+symbiotic"):
            cv.dot(x + 1, y, st); cv.dot(x, y + 1, st); cv.dot(x + 1, y + 1, st)
    for nm, lab in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
        x, y = xy(-6, lab)
        cv.put(min(max(int(x / 2), 0), cols - 1), min(max(int(y / 4), 0), rows - 1), nm, "dim")
    mo = d["moon"]
    if mo["alt"] > 0:
        x, y = xy(mo["alt"], mo["az"]); cv.put(int(x / 2), int(y / 4), "☾", "bright")
    for di in d["directions"]:
        if di["alt"] > 0:
            x, y = xy(di["alt"], di["az"])
            for k in range(-2, 3):
                cv.dot(x + k, y, "accent2"); cv.dot(x, y + k, "accent2")
            cv.put(int(x / 2) + 2, int(y / 4), di["name"].split()[0], "accent2")
    return cv.runs()


class SkyScreen(Screen):
    BINDINGS = [Binding("escape,q", "app.pop_screen", "back"), Binding("left", "step(-0.5)", "−30 min"),
                Binding("right", "step(0.5)", "+30 min"), Binding("down", "step(-24)", "−1 day", show=False),
                Binding("up", "step(24)", "+1 day", show=False), Binding("n", "now", "now"),
                Binding("f", "filter", "filter"), Binding("o", "object", "open top object")]
    FILTERS = [("recurrent + symbiotic", {"rn", "nova+symbiotic", "symbiotic"}),
               ("recurrent novae", {"rn", "nova+symbiotic"}),
               ("everything", {"rn", "nova+symbiotic", "symbiotic", "nova"})]

    def compose(self) -> ComposeResult:
        yield Static(id="k-head")
        with Horizontal(id="k-main"):
            yield CanvasView(id="k-map")
            with Vertical(id="k-side"):
                yield Static(id="k-key")
                yield Static(id="k-list")
        yield Footer()

    def on_mount(self) -> None:
        from datetime import datetime, timezone
        self.when = datetime.now(timezone.utc)
        self.fi = 0
        self.d: Dict = {}
        self.tn: Dict = {}
        self.query_one("#k-map").border_title = "sky now · zenith centre · north up, east left"
        self.query_one("#k-list").border_title = "up in the dark tonight"
        self._load(); self._tonight()

    def repaint(self) -> None:
        self._draw()
        if self.tn:
            self._show_tonight(self.tn)

    def action_step(self, hours: float) -> None:
        from datetime import timedelta
        self.when += timedelta(hours=hours); self._load()

    def action_now(self) -> None:
        from datetime import datetime, timezone
        self.when = datetime.now(timezone.utc); self._load()

    def action_filter(self) -> None:
        self.fi = (self.fi + 1) % len(self.FILTERS)
        self._draw(); self._tonight()

    def action_object(self) -> None:
        ts = self.tn.get("targets") or []
        if ts:
            self.app.push_screen(ObjectScreen(ts[0]["name"]))

    @work(thread=True, exclusive=True, group="sky")
    def _load(self) -> None:
        d = model._guard(model.sky_at, self.when, -5.0)
        self.app.call_from_thread(self._got, d)

    def _got(self, d) -> None:
        self.d = d
        self._draw()

    def _draw(self) -> None:
        pal = self.app.pal
        d = self.d
        if not d:
            return
        if "error" in d:
            self.query_one("#k-head", Static).update(Text(d["error"], style=pal["sig3"])); return
        name, show = self.FILTERS[self.fi]
        n = sum(1 for t in d["targets"] if t["cls"] in show and t["alt"] > 0)
        t = Text()
        t.append(" SKY ", style=f"bold {pal['bg_inv']} on {pal['ink']}")
        t.append(f"  {d['site']}  {clock(d['utc'], '%Y-%m-%d %H:%M')}  LST {d['lst']}", style=pal["ink"])
        t.append(f"   ☉ {d['sun']['alt']:+.0f}°   ☾ {d['moon']['alt']:+.0f}°   {n} {name} above the horizon",
                 style=pal["dim"])
        self.query_one("#k-head", Static).update(t)
        live = abs((self.when.timestamp() - time.time())) < 120
        self.query_one("#k-map").border_title = ("sky now" if live else "sky at " + clock(d["utc"])) + \
            " · zenith centre · north up, east left · rings 0° 30° 60°"
        self.query_one("#k-map", CanvasView).set_draw(lambda c, r: planisphere(d, c, r, show))
        k = Text()
        for cls, (g, st) in CLASS_STYLE.items():
            if cls in show:
                k.append(f" {g} ", style=pal[st]); k.append(f"{cls}\n", style=pal["dim"])
        k.append(" ☾ ", style=pal["bright"]); k.append("Moon   ", style=pal["dim"])
        k.append(" + ", style=pal["accent2"]); k.append("dipole directions\n", style=pal["dim"])
        k.append(" ←/→ 30 min · ↑/↓ a day · n now · f filter", style=pal["dim"])
        self.query_one("#k-key", Static).update(k)

    @work(thread=True, exclusive=True, group="tonight")
    def _tonight(self) -> None:
        name, show = self.FILTERS[self.fi]
        d = model._guard(model.tonight, 30.0, None, 400)
        if "targets" in d:
            d["targets"] = [x for x in d["targets"] if x["cls"] in show][:22]
        self.app.call_from_thread(self._show_tonight, d)

    def _show_tonight(self, d) -> None:
        pal = self.app.pal
        self.tn = d
        t = Text()
        if "error" in d:
            t.append(d["error"], style=pal["dim"])
        else:
            t.append(f"dark {clock_range(*d['dark_utc'])} · above 30°\n\n", style=pal["dim"])
            for x in d["targets"]:
                g, st = CLASS_STYLE.get(x["cls"], ("·", "dim"))
                t.append(f"{g} ", style=pal[st]); t.append(f"{x['name'][:16]:<17}", style=pal["ink"])
                t.append(f"{x['hours_up']:4.1f} h  ↑{x['peak_alt']:3.0f}°  ☾{x['moon_sep']:4.0f}°\n", style=pal["dim"])
            t.append("\no opens the top one", style=pal["dim"])
        self.query_one("#k-list", Static).update(t)
