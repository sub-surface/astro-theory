"""The Settings screen."""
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
from .fmt import countdown, pm
from .wire import TCRB, Binary
from .ui import save_settings  # noqa: F401
from .paths import SETTINGS, MODE
from .sky import parse_site


# =================================================================================================== settings
class Settings(Screen):
    BINDINGS = [Binding("escape", "back", "back"), Binding("q", "app.pop_screen", "back", show=False)]
    ITEMS = [("theme", list(PALETTES)), ("sound", [False, True]), ("splash", [True, False]),
             ("splash_variant", ["random"] + list(splash.VARIANTS)), ("reduced_motion", [False, True]),
             ("refresh_s", [60, 120, 300, 900]), ("image_mode", ["dither", "tone", "true"]),
             ("clock", ["utc", "local"]), ("site", None), ("test_chime", None)]

    def compose(self) -> ComposeResult:
        yield Static(id="s-head")
        yield OptionList(id="s-list")
        yield Input(id="s-site", placeholder="lat, lon[, height m][, name]   e.g. 51.48N, 0.01W, 40, Greenwich · "
                                            "blank clears · esc cancels")
        yield Static(id="s-note")
        yield Footer()

    def on_mount(self) -> None:
        pal = self.app.pal
        self.query_one("#s-head", Static).update(Text(f" settings · enter cycles a value · saved to {SETTINGS}",
                                                      style=pal["dim"]))
        self.query_one("#s-site", Input).display = False
        self.query_one("#s-note", Static).update(Text(
            " your site is stored only in that file, rounded to 0.01° (about 1 km), and is never sent anywhere: "
            "altitudes and dark windows are computed on this machine", style=pal["dim"]))
        self._fill()
        self.query_one("#s-list").focus()

    def _fill(self, keep: int = 0) -> None:
        pal = self.app.pal
        ol = self.query_one("#s-list", OptionList)
        ol.clear_options()
        for k, opts in self.ITEMS:
            t = Text()
            t.append(f"  {k.replace('_', ' '):<18}", style=pal["ink"])
            if k == "site":
                v = self.app.settings.get("site")
                t.append(f"{v['name']}  {v['lat']:+.2f}, {v['lon']:+.2f}" if isinstance(v, dict) else "not set",
                         style=pal["accent"] if v else pal["dim"])
                t.append("   enter to edit", style=pal["dim"])
            elif opts is None:
                t.append("enter plays the alert chime (soft, synthesised)", style=pal["dim"])
            else:
                v = self.app.settings.get(k)
                for o in opts:
                    if k == "theme":                      # a swatch of each palette: bg, ink, accent, accent2
                        Q = PALETTES[o]
                        t.append(" ")
                        for c in ("bg", "ink", "acc", "acc2"):
                            t.append("▌", style=f"{Q[c]} on {Q['bg']}")
                    t.append(f" {o} ", style=f"bold {pal['bg_inv']} on {pal['accent']}" if o == v else pal["dim"])
            ol.add_option(Option(t, id=k))
        ol.highlighted = keep

    @on(OptionList.OptionSelected, "#s-list")
    def _sel(self, ev) -> None:
        k = ev.option.id
        idx = ev.option_index
        if k == "site":
            inp = self.query_one("#s-site", Input)
            v = self.app.settings.get("site")
            inp.value = f"{v['lat']}, {v['lon']}, {v.get('height', 0):g}, {v['name']}" if isinstance(v, dict) else ""
            inp.display = True
            inp.focus()
            return
        if k == "test_chime":
            ok = chime.play("alert")
            self.app.notify("played" if ok else "no audio route found", timeout=3)
            return
        opts = dict(self.ITEMS)[k]
        cur = self.app.settings.get(k)
        nxt = opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else opts[0]
        if k == "theme":
            self.app.apply_theme(nxt)                 # saves, repaints every open screen
        else:
            self.app.settings[k] = nxt
            save_settings(self.app.settings)
        self._fill(idx)

    @on(Input.Submitted, "#s-site")
    def _site(self, ev) -> None:
        try:
            v = parse_site(ev.value)
        except ValueError as e:
            self.app.notify(str(e), severity="warning", timeout=4)
            return
        self.app.settings["site"] = v
        save_settings(self.app.settings)
        ev.input.display = False
        self.app.notify("site cleared" if v is None else f"site set: {v['lat']:+.2f}, {v['lon']:+.2f}", timeout=3)
        self._fill(len(self.ITEMS) - 2)
        self.query_one("#s-list").focus()

    def action_back(self) -> None:
        inp = self.query_one("#s-site", Input)
        if inp.display:
            inp.display = False
            self.query_one("#s-list").focus()
        else:
            self.app.pop_screen()

    def repaint(self) -> None:
        self._fill(self.query_one("#s-list", OptionList).highlighted or 0)
