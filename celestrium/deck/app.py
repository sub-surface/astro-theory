"""The Celestrium deck: a terminal instrument (Textual).

Screens: splash (random animation + real boot crawl) -> menu -> console | object | settings.
Design rules (after p(doom)'s DESIGN.md, adapted to science):
  * ink on paper: one foreground, one dim, one accent; colour carries meaning, never decoration.
  * measured = solid marks, model = dotted marks labelled "model". Every number keeps its error bar.
  * status by form: ● fresh / ○ stale streams; ◆ act / ◇ note / · routine alerts.
  * motion means arrival: nothing moves on screen unless something new has arrived (the splash is an arrival).
  * parity: anything shown here is one `celestrium deck --agent` command away (agent.py).
"""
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
from .ui import (ROOT, SETTINGS, DEFAULTS, SEM, load_settings, save_settings, colours, runs_text,  # noqa: F401
                 CanvasView, kv, MENU, KEYS)
from .images import MODE_NOTE, ImageView, ImageScreen, Gallery  # noqa: F401
from .objects import ObjectScreen  # noqa: F401
from .console import WINDOWS, QUICK, Console  # noqa: F401
from .skyview import CLASS_STYLE, planisphere, SkyScreen  # noqa: F401
from .prefs import Settings  # noqa: F401


# ===================================================================================================== splash
class Splash(Screen):

    def compose(self) -> ComposeResult:
        with Vertical(id="splash"):
            yield CanvasView(id="anim")
            yield Static(id="logo")
            yield Static(id="crawl")
            yield Static(id="tip")

    def on_mount(self) -> None:
        s = self.app.settings
        self.rng = random.Random()
        self.variant = splash.pick(self.rng, s.get("splash_variant", "random"))
        self.t0 = time.time()
        self.lines: List = []
        self.done = False
        self.leaving = False
        pal = self.app.pal
        logo = Text("\n".join(splash.LOGO), style=f"bold {pal['ink']}")
        logo.append("\n an astrophysics instrument · P1 dipole · P2 novae · P3 triage · P4 theory · P5 particles",
                    style=pal["dim"])
        self.query_one("#logo", Static).update(logo)
        self.query_one("#tip", Static).update(Text("tip  " + self.rng.choice(splash.TIPS), style=pal["dim"]))
        fn = splash.VARIANTS[self.variant]
        self.query_one("#anim", CanvasView).draw_fn = lambda c, r: fn(self._t(), c, r, self.rng).runs()
        self.timer = self.set_interval(1 / 15 if not s.get("reduced_motion") else 1 / 2, self._tick)
        self._crawl()

    def _t(self) -> float:
        return time.time() - self.t0

    def _tick(self) -> None:
        self.query_one("#anim", CanvasView).redraw()
        if self.done and self._t() > 3.4 and not self.leaving:
            self.leaving = True
            self.set_timer(0.9, self.action_go)

    @work(thread=True, exclusive=True)
    def _crawl(self) -> None:
        for c in splash.checks():
            try:
                line = c()
            except Exception as e:  # noqa: BLE001
                line = (c.__name__, f"— {type(e).__name__}", False)
            self.app.call_from_thread(self._add, line)
        self.done = True

    def _add(self, line) -> None:
        self.lines.append(line)
        pal = self.app.pal
        t = Text()
        for label, val, ok in self.lines[-11:]:
            t.append("  ok  " if ok else "  --  ", style=pal["accent"] if ok else pal["dim"])
            t.append(f"{label:<9}", style=pal["dim"]); t.append(val + "\n", style=pal["ink"])
        self.query_one("#crawl", Static).update(t)

    def on_key(self, event) -> None:
        self.action_go()

    def action_go(self) -> None:
        if getattr(self, "_gone", False) or self.app.screen is not self:
            return                         # only leave the splash if it is still what the user is looking at
        self._gone = True
        self.timer.stop()
        self.app.switch_screen(Menu())


class Menu(Screen):
    BINDINGS = [Binding("c", "pick('console')", "console"), Binding("o", "pick('object')", "object"),
                Binding("w", "pick('wallpaper')", "wallpaper"), Binding("k", "pick('sky')", "sky"),
                Binding("g", "pick('gallery')", "gallery"), Binding("s", "pick('settings')", "settings"),
                Binding("q", "pick('quit')", "quit")]

    def compose(self) -> ComposeResult:
        with Horizontal(id="menu"):
            with Vertical(id="menu-left"):
                yield Static(id="menu-logo")
                yield OptionList(*[Option(self._label(k, n, d), id=k) for k, n, d in MENU], id="menu-list")
            with Vertical(id="menu-right"):
                yield CanvasView(id="menu-binary")
                yield Static(id="menu-tonight")
        yield Footer()

    def _label(self, key, name, desc) -> Text:
        pal = self.app.pal
        t = Text()
        t.append(f" {KEYS.get(key, key[0])}  ", style=pal["accent"]); t.append(f"{name:<11}", style=f"bold {pal['ink']}")
        t.append(desc, style=pal["dim"])
        return t

    def on_mount(self) -> None:
        pal = self.app.pal
        logo = Text("\n".join(splash.LOGO) + "\n", style=f"bold {pal['ink']}")
        logo.append("Leon Patrick Morgan & Claude · astro.subsurfaces.net\n", style=pal["dim"])
        self.query_one("#menu-logo", Static).update(logo)
        self.query_one("#menu-list", OptionList).focus()
        self._tonight()

    def repaint(self) -> None:
        ol = self.query_one("#menu-list", OptionList)
        keep = ol.highlighted
        ol.clear_options()
        for k, n, d in MENU:
            ol.add_option(Option(self._label(k, n, d), id=k))
        ol.highlighted = keep
        self.on_mount()

    @work(thread=True)
    def _tonight(self) -> None:
        from . import sky
        s = model._guard(sky.now); tc = model._guard(model.tcrb); cal = model._guard(model.calendar)
        self.app.call_from_thread(self._show_tonight, s, tc, cal)

    def _show_tonight(self, s, tc, cal) -> None:
        pal = self.app.pal
        ph = tc.get("phase", 0.0)
        self.query_one("#menu-binary", CanvasView).set_draw(
            lambda c, r: Binary(q=TCRB["q"], incl_deg=TCRB["incl"], phase=ph).draw(c, r).runs())
        t = Text()
        t.append("T CrB now", style=f"bold {pal['ink']}"); t.append(f"   φ {ph:.3f} ± {tc.get('phase_err', 0):.3f} · model geometry\n\n", style=pal["dim"])
        if s.get("site"):
            kv(t, "site", s["site"], pal)
            kv(t, "LST", s["lst"], pal)
            kv(t, "sun", f"{s['sun_alt']:+.1f}°  {s['twilight']}", pal)
            kv(t, "moon", f"{s['moon_glyph']} {s['moon_illum'] * 100:.0f}% {'waxing' if s['moon_waxing'] else 'waning'}", pal)
            if s.get("dark_window_utc"):
                kv(t, "dark", clock_range(*s["dark_window_utc"]), pal)
        n = (cal or {}).get("next")
        if n:
            title = n["title"] if len(n["title"]) <= 44 else n["title"][:43] + "…"
            kv(t, "next", f"{countdown(n['days_to_start'])}  {title}", pal, pal["accent"])
        self.query_one("#menu-tonight", Static).update(t)

    @on(OptionList.OptionSelected, "#menu-list")
    def _sel(self, ev: OptionList.OptionSelected) -> None:
        self.action_pick(ev.option.id)

    def action_pick(self, key: str) -> None:
        if key == "console":
            self.app.push_screen(Console())
        elif key == "object":
            self.app.push_screen(ObjectScreen())
        elif key == "settings":
            self.app.push_screen(Settings())
        elif key == "sky":
            self.app.push_screen(SkyScreen())
        elif key == "gallery":
            self.app.push_screen(Gallery())
        elif key == "wallpaper":
            self.app.make_wallpaper()
        elif key == "quit":
            self.app.exit()


# ======================================================================================================== app
CSS = """
Screen { background: $background; color: $foreground; }
#splash { padding: 1 3; }
#anim { height: 1fr; }
#logo { height: 4; margin-top: 1; }
#crawl { height: 12; }
#tip { height: 1; }
#menu { padding: 1 3; }
#menu-left { width: 3fr; }
#menu-right { width: 2fr; padding-left: 2; }
#menu-logo { height: 6; }
#menu-list { height: auto; max-height: 12; border: none; background: $background; }
#menu-binary { height: 18; margin-top: 2; }
#menu-tonight { height: auto; }
#c-head, #c-streams { height: 1; padding: 0 1; }
#c-main { height: 1fr; }
#c-left { width: 3fr; }
#c-filter { height: 3; border: tall $accent; background: $background; margin: 0; }
#c-alerts { height: 1fr; border: round $panel; background: $background; }
#c-detail-wrap { width: 2fr; border: round $panel; padding: 0 1; }
#c-bottom { height: 13; }
#c-binary { width: 34; height: 100%; border: round $panel; }
#c-tcrb { width: 38; border: round $panel; padding: 0 1; }
#c-cal { width: 1fr; border: round $panel; padding: 0 1; }
#o-in { margin: 0 1; border: tall $panel; background: $background; }
.o-row { height: 1fr; }
.o-card { width: 2fr; border: round $panel; padding: 0 1; }
.o-plot { width: 3fr; height: 100%; border: round $panel; }
#s-list { border: round $panel; background: $background; margin: 1 2; }
#s-head { height: 1; padding: 0 1; margin-top: 1; }
#s-site { margin: 0 2; }
#s-note { height: auto; padding: 0 1; }
#k-head { height: 1; padding: 0 1; }
#g-main { height: 1fr; }
#g-list { width: 52; border: round $panel; background: $background; }
#g-preview { width: 1fr; height: 100%; border: round $panel; }
#img { height: 1fr; border: round $panel; }
#k-main { height: 1fr; }
#k-map { width: 3fr; height: 100%; border: round $panel; }
#k-side { width: 2fr; }
#k-key { height: auto; border: round $panel; padding: 0 1; }
#k-list { height: 1fr; border: round $panel; padding: 0 1; }
OptionList > .option-list--option-highlighted { background: $boost; }
"""


class DeckCommands(Provider):
    """The ^p palette, in the deck's own terms: its five themes (the same list as Settings), its screens, and its
    toggles. Textual's own theme list is not offered, so there is one theme system."""

    def _commands(self):
        app = self.app
        for name in PALETTES:
            cur = " (current)" if app.settings.get("theme") == name else ""
            yield f"theme: {name}{cur}", (lambda n=name: app.apply_theme(n)), "colour theme, saved to settings"
        for key, title, desc in MENU:
            if key != "quit":
                yield f"go: {title.lower()}", (lambda k=key: app.go(k)), desc
        snd = "off" if app.settings.get("sound") else "on"
        yield f"sound: turn {snd}", app.toggle_sound, "the soft chime on arrivals and finished jobs"
        yield "sound: test the chime", (lambda: chime.play("alert")), "plays the alert chime once"
        yield "wallpaper: paint a new one", app.make_wallpaper, "3840x2160, random palette"

    async def discover(self) -> Hits:
        for title, fn, help_ in self._commands():
            yield Hit(1.0, title, fn, help=help_)

    async def search(self, query: str) -> Hits:
        m = self.matcher(query)
        for title, fn, help_ in self._commands():
            sc = m.match(title)
            if sc > 0:
                yield Hit(sc, m.highlight(title), fn, help=help_)


class Deck(App):
    CSS = CSS
    TITLE = "celestrium deck"
    COMMANDS = {SystemCommandsProvider, DeckCommands}
    BINDINGS = [Binding("ctrl+q", "quit", "quit", show=False), Binding("f2", "settings", "settings", show=False)]

    def __init__(self, start: str = "", obj: str = ""):
        super().__init__()
        self.settings = load_settings()
        self.start, self.obj = start, obj
        for name, P in PALETTES.items():
            dark = name not in ("paper", "plate")
            self.register_theme(Theme(name=f"cel-{name}", primary=P["acc"], secondary=P["acc2"], accent=P["acc"],
                                      foreground=P["ink"], background=P["bg"], surface=P["bg"], panel=P["dim"],
                                      boost=P["grid"], dark=dark, warning=P["acc"], error=SEM[name]["sig3"],
                                      success=P["acc2"]))
        self.apply_theme(self.settings.get("theme", "ink"), refresh=False)

    def get_system_commands(self, screen):
        """Textual's system commands minus its theme picker: themes come from DeckCommands only."""
        for c in super().get_system_commands(screen):
            if c.title != "Theme":
                yield c

    def apply_theme(self, name: str, refresh: bool = True) -> None:
        """The one way the theme changes (settings, ^p, startup): palette, Textual theme, saved setting, and a
        repaint of every screen on the stack (text colours are baked into Rich Text, so each screen repaints)."""
        if name not in PALETTES:
            name = "ink"
        self.pal = colours(name)
        self.pal["bg_inv"] = PALETTES[name]["bg"]
        self.theme = f"cel-{name}"
        if self.settings.get("theme") != name:
            self.settings["theme"] = name
            save_settings(self.settings)
        if refresh:
            for scr in self.screen_stack:
                if hasattr(scr, "repaint"):
                    try:
                        scr.repaint()
                    except Exception:  # noqa: BLE001 - a screen mid-load may not have its data yet
                        pass
                for w in scr.query(CanvasView):
                    w.redraw()

    def go(self, key: str) -> None:
        screens = {"console": Console, "object": ObjectScreen, "sky": SkyScreen, "gallery": Gallery,
                   "settings": Settings}
        if key == "wallpaper":
            self.make_wallpaper()
        elif key in screens:
            self.push_screen(screens[key]())

    def toggle_sound(self) -> None:
        self.settings["sound"] = not self.settings.get("sound")
        save_settings(self.settings)
        self.notify(f"sound {'on' if self.settings['sound'] else 'off'}", timeout=2)
        if self.settings["sound"]:
            chime.play("soft")
        for scr in self.screen_stack:
            if isinstance(scr, Settings):
                scr.repaint()

    def on_mount(self) -> None:
        if self.start == "object":
            self.push_screen(Menu()); self.push_screen(ObjectScreen(self.obj))
        elif self.start == "console":
            self.push_screen(Menu()); self.push_screen(Console())
        elif self.start in ("sky", "gallery"):
            self.push_screen(Menu()); self.go(self.start)
        elif self.start == "view" and self.obj:
            self.push_screen(Menu()); self.push_screen(ImageScreen(self.obj))
        elif self.settings.get("splash", True):
            self.push_screen(Splash())
        else:
            self.push_screen(Menu())

    def action_settings(self) -> None:
        self.push_screen(Settings())

    def action_wallpaper(self) -> None:
        self.make_wallpaper()

    def make_wallpaper(self, then=None) -> None:
        self.notify("painting a 3840×2160 wallpaper …", timeout=5)
        self._wallpaper(then)

    @work(thread=True, group="wallpaper")
    def _wallpaper(self, then=None) -> None:
        from . import export
        try:
            p = export.wallpaper()
            self.call_from_thread(self.notify, str(p), title="wallpaper saved", timeout=8)
            self.call_from_thread(then or (lambda: self.push_screen(ImageScreen(p))))
            if self.settings.get("sound"):
                chime.play("soft")
        except Exception as e:  # noqa: BLE001
            self.call_from_thread(self.notify, f"{type(e).__name__}: {e}", title="wallpaper failed", severity="error")


def run(start: str = "", obj: str = "") -> None:
    Deck(start=start, obj=obj).run()
