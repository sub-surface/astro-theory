"""Shared pieces of the deck: settings, semantic colours, the Braille canvas widget, the menu table."""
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


from .paths import ROOT, MODE, SETTINGS as _SETTINGS  # noqa: F401


SETTINGS = _SETTINGS


DEFAULTS = {"theme": "ink", "sound": False, "splash": True, "splash_variant": "random", "reduced_motion": False,
            "refresh_s": 120, "image_mode": "dither", "clock": "utc", "site": None}


# extra semantic colours per palette: bright, significance ramp (sig0 quiet .. sig3 loud)
SEM = {
    "paper": {"bright": "#000000", "sig0": "#9a9384", "sig1": "#5f5a50", "sig2": "#b8452c", "sig3": "#d11f0b"},
    "ink": {"bright": "#ffffff", "sig0": "#5d5a52", "sig1": "#a9a395", "sig2": "#e07a4f", "sig3": "#ff4f3a"},
    "nocturne": {"bright": "#ffffff", "sig0": "#3a4560", "sig1": "#8796b8", "sig2": "#f2c46d", "sig3": "#ff7a59"},
    "plate": {"bright": "#000000", "sig0": "#8c857a", "sig1": "#4c463d", "sig2": "#25221d", "sig3": "#8a1c10"},
    "aurora": {"bright": "#ffffff", "sig0": "#2f5149", "sig1": "#8fbfae", "sig2": "#7cf2b4", "sig3": "#ff6fa5"},
}


def load_settings() -> Dict:
    try:
        return {**DEFAULTS, **json.loads(SETTINGS.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_settings(s: Dict) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=1), encoding="utf-8")


def colours(name: str) -> Dict[str, str]:
    P = PALETTES[name]
    return {"ink": P["ink"], "dim": P["dim"], "accent": P["acc"], "accent2": P["acc2"], "grid": P["grid"],
            **SEM[name], None: P["ink"]}


def runs_text(rows, pal: Dict[str, str]) -> Text:
    t = Text(no_wrap=True, overflow="crop")
    for i, row in enumerate(rows):
        for s, c in row:
            t.append(s, style=c if c and c.startswith("#") else pal.get(c, pal["ink"]) if c else pal["ink"])
        if i < len(rows) - 1:
            t.append("\n")
    return t


class CanvasView(Static):
    """A Static that redraws a Braille drawing at its own size. draw(cols, rows) -> rows of runs."""

    def __init__(self, draw: Optional[Callable] = None, **kw):
        super().__init__(**kw)
        self.draw_fn = draw

    def set_draw(self, draw: Callable) -> None:
        self.draw_fn = draw
        self.redraw()

    def on_resize(self) -> None:
        self.redraw()

    def redraw(self) -> None:
        if not self.draw_fn:
            return
        w, h = self.content_size.width, self.content_size.height
        if w < 4 or h < 2:
            return
        try:
            self.update(runs_text(self.draw_fn(w, h), self.app.pal))
        except Exception as e:  # noqa: BLE001 - a broken plot must not take down the screen
            self.update(Text(f"draw failed: {type(e).__name__}: {e}", style=self.app.pal["dim"]))


def kv(t: Text, k: str, v: str, pal, vstyle: Optional[str] = None) -> None:
    t.append(f"{k:<12}", style=pal["dim"]); t.append(f"{v}\n", style=vstyle or pal["ink"])


# ======================================================================================================= menu
MENU = [("console", "Console", "the morning view: alerts, streams, sky, T CrB, calendar"),
        ("object", "Object", "resolve anything: identity, tonight, Gaia, light curve, context, exports"),
        ("wallpaper", "Wallpaper", "an all-sky map of the programmes' sky, new palette each time"),
        ("sky", "Sky", "the sky over the site: every target, the Moon, the dipoles; ←/→ moves time"),
        ("gallery", "Gallery", "every export in the terminal: wallpapers, finding charts, light curves"),
        ("settings", "Settings", "theme · sound · splash · motion"),
        ("quit", "Quit", "")]


KEYS = {"sky": "k"}
