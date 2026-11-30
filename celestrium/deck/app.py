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
from .fmt import countdown, pm
from .wire import TCRB, Binary

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / "data" / "deck" / "settings.json"
DEFAULTS = {"theme": "ink", "sound": False, "splash": True, "splash_variant": "random", "reduced_motion": False,
            "refresh_s": 120, "image_mode": "dither"}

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


# ======================================================================================================= menu
MENU = [("console", "Console", "the morning view: alerts, streams, sky, T CrB, calendar"),
        ("object", "Object", "resolve anything: identity, tonight, Gaia, light curve, context, exports"),
        ("wallpaper", "Wallpaper", "an all-sky map of the programmes' sky, new palette each time"),
        ("sky", "Sky", "the sky over the site: every target, the Moon, the dipoles; ←/→ moves time"),
        ("gallery", "Gallery", "every export in the terminal: wallpapers, finding charts, light curves"),
        ("settings", "Settings", "theme · sound · splash · motion"),
        ("quit", "Quit", "")]


KEYS = {"sky": "k"}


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
                kv(t, "dark", "–".join(s["dark_window_utc"]) + " UTC", pal)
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


# ==================================================================================================== console
# load-more ladder: widen the window, then open the wide net (items that matched no programme)
WINDOWS = [(7, False, "7 days"), (14, False, "14 days"), (30, False, "30 days"), (90, False, "90 days"),
           (365, False, "a year"), (365, True, "everything seen")]
QUICK = [("all", None), ("act", "act"), ("P1 dipole", "P1"), ("P2 novae", "P2"), ("P3 transients", "P3"),
         ("P4 theory", "P4"), ("P5 particles", "P5"), ("GCN", "gcn"), ("Lasair", "lasair")]


class Console(Screen):
    BINDINGS = [Binding("escape,q", "back", "back"), Binding("slash", "search", "search"),
                Binding("f", "quick", "filter"), Binding("m", "more", "load more"),
                Binding("r", "reload", "reload"), Binding("p", "poll", "poll feeds"),
                Binding("enter", "open", "open link", show=False),
                Binding("o", "object", "object"), Binding("w", "app.wallpaper", "wallpaper")]

    def compose(self) -> ComposeResult:
        yield Static(id="c-head")
        yield Static(id="c-streams")
        with Horizontal(id="c-main"):
            with Vertical(id="c-left"):
                yield Input(placeholder="filter › words in title, source or programme (esc clears)", id="c-filter")
                yield OptionList(id="c-alerts")
            with VerticalScroll(id="c-detail-wrap"):
                yield Static(id="c-detail")
        with Horizontal(id="c-bottom"):
            yield CanvasView(id="c-binary")
            yield Static(id="c-tcrb")
            yield Static(id="c-cal")
        yield Footer()

    def on_mount(self) -> None:
        self.data: Dict = {}
        self.seen: set = set()
        self.first = True
        self.win = 0                    # index into WINDOWS
        self.quick = 0                  # index into QUICK
        self.text = ""
        self.shown: List[Dict] = []
        self.query_one("#c-filter").display = False
        self.query_one("#c-alerts").focus()
        self.query_one("#c-detail-wrap").border_title = "detail"
        self.query_one("#c-binary").border_title = "T CrB · model"
        self.query_one("#c-tcrb").border_title = "T CrB · measured"
        self.query_one("#c-cal").border_title = "calendar"
        self.query_one("#c-head", Static).update(Text(" loading the morning view …", style=self.app.pal["dim"]))
        self.action_reload()
        self.set_interval(self.app.settings.get("refresh_s", 120), self.action_reload)
        self.set_interval(20, self._clock)

    def action_reload(self) -> None:
        self._load_view()

    @work(thread=True, exclusive=True, group="console")
    def _load_view(self) -> None:
        d = model.console()
        days, wide, _ = WINDOWS[self.win]
        d["alerts"] = model._guard(model.alerts, days, 3000, wide)
        self.app.call_from_thread(self._show, d)

    # ---- filtering -------------------------------------------------------------------------------------
    def _match(self, it: Dict) -> bool:
        q = QUICK[self.quick][1]
        if q == "act" and not it["act"]:
            return False
        if q in ("gcn", "lasair") and not it["source"].lower().startswith(q):
            return False
        if q and q.startswith("P") and not any(k.startswith(q) for k in (it.get("hits") or {})):
            return False
        if self.text:
            hay = " ".join([it["title"], it["source"], " ".join(it.get("hits") or {}),
                            " ".join(w for ws in (it.get("hits") or {}).values() for w in ws)]).lower()
            return all(w in hay for w in self.text.lower().split())
        return True

    def _list(self) -> None:
        pal = self.app.pal
        a = self.data.get("alerts", {}) or {}
        items = a.get("items", []) or []
        self.shown = [it for it in items if self._match(it)]
        ol = self.query_one("#c-alerts", OptionList)
        prev = ol.highlighted
        ol.clear_options()
        for i, it in enumerate(self.shown):
            uid = it["link"] or it["title"]
            mark = "◆" if it["act"] else "◇" if it["score"] >= 3 else "·" if it["score"] >= 1 else " "
            line = Text()
            line.append(f" {mark} ", style=pal["sig3"] if it["act"] else pal["sig1"] if it["score"] >= 3 else pal["sig0"])
            line.append(f"{it['day'][5:]} ", style=pal["dim"])
            line.append(f"{it['source'][:13]:<13} ", style=pal["dim"])
            line.append(it["title"][:140], style=f"bold {pal['ink']}" if uid in self.fresh else pal["ink"])
            ol.add_option(Option(line, id=f"a{i}"))
        title = [f"alerts · {WINDOWS[self.win][2]}"]
        if self.quick:
            title.append(QUICK[self.quick][0])
        if self.text:
            title.append(f"“{self.text}”")
        title.append(f"{len(self.shown)} of {len(items)}")
        more = "m: load more" if self.win < len(WINDOWS) - 1 else "all loaded"
        self.query_one("#c-alerts").border_title = " · ".join(title)
        self.query_one("#c-alerts").border_subtitle = f"/ search · f filter · {more}"
        if self.shown:
            ol.highlighted = min(prev or 0, len(self.shown) - 1)
            self._detail(self.shown[ol.highlighted])
        else:
            self.query_one("#c-detail", Static).update(Text("nothing matches; f cycles filters, esc clears the search",
                                                            style=pal["dim"]))

    def action_search(self) -> None:
        inp = self.query_one("#c-filter", Input)
        inp.display = True
        inp.focus()

    @on(Input.Changed, "#c-filter")
    def _typed(self, ev: Input.Changed) -> None:
        self.text = ev.value.lstrip("/").strip()
        self._list()

    @on(Input.Submitted, "#c-filter")
    def _done(self, ev) -> None:
        self.query_one("#c-alerts").focus()
        if not self.text:
            self.query_one("#c-filter").display = False

    def action_back(self) -> None:
        inp = self.query_one("#c-filter", Input)
        if inp.display:
            inp.value = ""; self.text = ""; inp.display = False
            self.query_one("#c-alerts").focus(); self._list()
        else:
            self.app.pop_screen()

    def action_quick(self) -> None:
        self.quick = (self.quick + 1) % len(QUICK)
        self._list()

    def action_more(self) -> None:
        if self.win < len(WINDOWS) - 1:
            self.win += 1
            self.app.notify(f"loading {WINDOWS[self.win][2]}" + (" (unscored items too)" if WINDOWS[self.win][1] else ""),
                            timeout=3)
            self.action_reload()

    def repaint(self) -> None:
        if self.data:
            self._show(self.data)

    def _clock(self) -> None:
        if self.data:
            self._head(self.data)

    def _head(self, d) -> None:
        pal = self.app.pal
        s = d.get("sky", {})
        t = Text()
        t.append(" CELESTRIUM ", style=f"bold {pal['bg_inv']} on {pal['ink']}")
        t.append("  console   ", style=pal["dim"])
        t.append(time.strftime("%a %d %b %Y  %H:%M", time.gmtime()) + " UTC", style=pal["ink"])
        if s.get("site"):
            t.append(f"   LST {s['lst']}", style=pal["ink"])
            t.append(f"   ☉ {s['sun_alt']:+.0f}° {s['twilight']}", style=pal["dim"])
            t.append(f"   {s['moon_glyph']} {s['moon_illum'] * 100:.0f}%", style=pal["ink"])
            if s.get("dark_window_utc"):
                t.append(f"   dark {s['dark_window_utc'][0]}–{s['dark_window_utc'][1]}", style=pal["dim"])
        self.query_one("#c-head", Static).update(t)

    def _show(self, d) -> None:
        pal = self.app.pal
        self.data = d
        self._head(d)
        # streams: status by form
        t = Text(" ")
        for st in d.get("streams", []) if isinstance(d.get("streams"), list) else []:
            t.append("● " if st["fresh"] else "○ ", style=pal["ink"] if st["fresh"] else pal["dim"])
            t.append(st["stream"] + "  ", style=pal["dim"])
        r = d.get("repo", {})
        a = d.get("alerts", {})
        t.append(f"│ repo {r.get('commit', '?')}", style=pal["dim"])
        if r.get("dirty"):
            t.append(f" +{r['dirty']}", style=pal["accent"])
        t.append(f"  │ {a.get('n', 0)} items · {WINDOWS[self.win][2]} · ", style=pal["dim"])
        t.append(f"{a.get('act', 0)} act", style=pal["accent"] if a.get("act") else pal["dim"])
        self.query_one("#c-streams", Static).update(t)
        # alerts: arrivals are new uids since the last refresh (bold until the next one)
        items = a.get("items", []) or []
        new = []
        self.fresh = set()
        for it in items:
            uid = it["link"] or it["title"]
            if not self.first and uid not in self.seen:
                new.append(it); self.fresh.add(uid)
            self.seen.add(uid)
        self._list()
        if new and not self.first:
            self.app.notify(f"{len(new)} new item(s): {new[0]['title'][:60]}", title="arrived", timeout=8)
            urgent = any("supernova" in (i["source"] + i["title"]).lower() or "snews" in i["source"].lower() for i in new)
            if any(i["act"] for i in new) and self.app.settings.get("sound"):
                chime.play("urgent" if urgent else "alert")
        self.first = False
        # T CrB
        tc = d.get("tcrb", {})
        ph = tc.get("phase", 0.0)
        self.query_one("#c-binary", CanvasView).set_draw(
            lambda c, r: Binary(q=TCRB["q"], incl_deg=TCRB["incl"], phase=ph).draw(c, r).runs())
        t = Text()
        kv(t, "phase φ", f"{ph:.3f} ± {tc.get('phase_err', 0):.3f}", pal)
        kv(t, "giant front", f"in {tc.get('days_to_conjunction', 0):.0f} d", pal)
        V = tc.get("V")
        if V:
            kv(t, "V latest", f"{V['latest']:.2f} mag  ({V['latest_year']:.2f})", pal)
            t.append(sparkline(V["mag"], 30, invert=True) + "\n", style=pal["accent"])
            t.append("V, last 30 points · brighter is up\n", style=pal["dim"])
        if tc.get("uv_latest") is not None:
            kv(t, "UVM2", f"{tc['uv_latest']:.2f} mag", pal)
        t.append("no eruption in the streams", style=pal["dim"])
        self.query_one("#c-tcrb", Static).update(t)
        # calendar
        cal = d.get("calendar", {})
        t = Text()
        for e in (cal.get("events") or [])[:9]:
            dd = e["days_to_start"]
            t.append(f"{'open' if e['open'] else countdown(dd):>7} ", style=pal["accent"] if e["open"] or dd <= 7 else pal["dim"])
            # proximity over a 90-day horizon: the marker walks right as the date approaches; open = full line
            n = 12 if e["open"] else max(1, min(12, round(12 * (1 - dd / 90))))
            t.append("━" * n, style=pal["accent"] if e["open"] or dd <= 7 else pal["ink"])
            t.append("─" * (12 - n) + " ", style=pal["grid"])
            t.append(e["title"][:44] + "\n", style=pal["ink"])
        self.query_one("#c-cal", Static).update(t or Text("no open windows", style=pal["dim"]))

    def _detail(self, it) -> None:
        pal = self.app.pal
        t = Text()
        t.append(it["title"] + "\n\n", style=f"bold {pal['ink']}")
        kv(t, "source", it["source"], pal)
        kv(t, "day", it["day"], pal)
        kv(t, "score", f"{it['score']}" + ("  · act" if it["act"] else ""), pal, pal["sig3"] if it["act"] else None)
        for prog, words in (it.get("hits") or {}).items():
            kv(t, "hit", f"{prog}: {', '.join(words)[:80]}", pal, pal["accent"])
        if it.get("summary"):
            t.append("\n" + it["summary"][:1100] + "\n", style=pal["ink"])
        if it.get("link"):
            t.append("\n" + it["link"] + "\n", style=pal["dim"]); t.append("enter opens the link", style=pal["dim"])
        self.query_one("#c-detail", Static).update(t)

    @on(OptionList.OptionHighlighted, "#c-alerts")
    def _hl(self, ev) -> None:
        items = self.shown
        i = ev.option_index
        if 0 <= i < len(items):
            self._detail(items[i])

    @on(OptionList.OptionSelected, "#c-alerts")
    def _selected(self, ev) -> None:
        self.action_open()

    def action_open(self) -> None:
        items = self.shown
        i = self.query_one("#c-alerts", OptionList).highlighted
        if i is not None and 0 <= i < len(items) and items[i].get("link"):
            webbrowser.open(items[i]["link"])

    def action_object(self) -> None:
        self.app.push_screen(ObjectScreen())

    def action_poll(self) -> None:
        self.app.notify("polling feeds (GCN listens up to 4 min) …", title="poll", timeout=6)
        self._poll()

    @work(thread=True, exclusive=True, group="poll")
    def _poll(self) -> None:
        from celestrium import alerts
        try:
            r = alerts.run()
            msg = f"{r['kept']} new relevant, {r['act']} to act on"
        except Exception as e:  # noqa: BLE001
            msg = f"poll failed: {type(e).__name__}: {e}"
        self.app.call_from_thread(self.app.notify, msg, title="poll done", timeout=10)
        self.app.call_from_thread(self.action_reload)
        if self.app.settings.get("sound"):
            chime.play("soft")


# ===================================================================================================== object
class ObjectScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back"), Binding("ctrl+l", "export('lightcurve')", "light curve png"),
                Binding("ctrl+f", "export('finding')", "finding chart"), Binding("ctrl+b", "export('binary')", "binary png"),
                Binding("ctrl+w", "app.wallpaper", "wallpaper")]

    def __init__(self, name: str = ""):
        super().__init__()
        self.initial = name

    def compose(self) -> ComposeResult:
        yield Input(placeholder="resolve › a name (T CrB, RS Oph, M31, NGC 6543, Gaia DR3 …, 'ra dec')", id="o-in")
        with Horizontal(classes="o-row"):
            yield Static(id="o-id", classes="o-card")
            yield CanvasView(id="o-alt", classes="o-plot")
        with Horizontal(classes="o-row"):
            yield Static(id="o-gaia", classes="o-card")
            yield CanvasView(id="o-lc", classes="o-plot")
        with Horizontal(classes="o-row"):
            yield Static(id="o-ctx", classes="o-card")
            yield CanvasView(id="o-bin", classes="o-plot")
        yield Footer()

    def on_mount(self) -> None:
        for wid, title in (("#o-id", "identity"), ("#o-alt", "tonight · altitude"), ("#o-gaia", "Gaia DR3"),
                           ("#o-lc", "ZTF light curve · measured"), ("#o-ctx", "in the programmes"),
                           ("#o-bin", "binary · model")):
            self.query_one(wid).border_title = title
        self.view: Dict = {}
        inp = self.query_one("#o-in", Input)
        inp.focus()
        if self.initial:
            inp.value = self.initial
            self._go(self.initial)

    @on(Input.Submitted, "#o-in")
    def _submit(self, ev: Input.Submitted) -> None:
        if ev.value.strip():
            self._go(ev.value.strip())

    def _pending(self, wid: str, what: str) -> None:
        w = self.query_one(wid)
        if isinstance(w, CanvasView):
            w.draw_fn = None
        w.update(Text(f"◌ {what}", style=self.app.pal["dim"]))

    def _go(self, name: str) -> None:
        self.view = {"query": name}
        for wid, what in (("#o-id", "resolving (SIMBAD → mirrors)"), ("#o-alt", "waiting for a position"),
                          ("#o-gaia", "waiting"), ("#o-lc", "waiting"), ("#o-ctx", "waiting"), ("#o-bin", "waiting")):
            self._pending(wid, what)
        self._resolve(name)

    @work(thread=True, exclusive=True, group="resolve")
    def _resolve(self, name: str) -> None:
        r = model.cached("resolve", name.strip().lower(), lambda: model.resolve(name))
        self.app.call_from_thread(self._got_resolve, r)

    def _paint_identity(self, r) -> bool:
        pal = self.app.pal
        t = Text()
        if "error" in r:
            t.append(r["error"], style=pal["sig3"])
            self.query_one("#o-id", Static).update(t)
            return False
        t.append(r["name"] + "\n", style=f"bold {pal['ink']}")
        kv(t, "type", f"{r.get('otype') or '?'}  ({r.get('class') or '?'})", pal)
        kv(t, "ICRS", r["sexa"], pal)
        kv(t, "deg", f"{r['ra']:.5f} {r['dec']:+.5f}", pal)
        kv(t, "Galactic", f"l {r['l']:.3f}  b {r['b']:+.3f}", pal)
        kv(t, "const.", r.get("constellation", ""), pal)
        kv(t, "match", r.get("match", ""), pal, pal["dim"])
        self.query_one("#o-id", Static).update(t)
        return True

    def repaint(self) -> None:
        if "resolve" in self.view:
            self._paint_identity(self.view["resolve"])
        for part in ("visibility", "gaia", "ztf", "context"):
            if part in self.view:
                self._got(part, self.view[part])

    def _got_resolve(self, r) -> None:
        self.view["resolve"] = r
        if not self._paint_identity(r):
            return
        ra, dec = r["ra"], r["dec"]
        self._pending("#o-alt", "computing tonight from the site in .env")
        self._pending("#o-gaia", "querying Gaia DR3 (ESA → VizieR CDS → VizieR CfA)")
        self._pending("#o-lc", "querying ZTF (IRSA)")
        self._pending("#o-ctx", "reading targets, notes, calendar")
        self._fetch("visibility", lambda: model.visibility(ra, dec))
        key = f"{ra:.6f},{dec:.6f}"
        self._fetch("gaia", lambda: model.cached("gaia_dr3", key, lambda: model.gaia(ra, dec)))
        self._fetch("ztf", lambda: model.cached("ztf", key, lambda: model.ztf(ra, dec)))
        self._fetch("context", lambda: model.context(r["name"], ra, dec))

    @work(thread=True)
    def _fetch(self, part: str, fn) -> None:
        out = model._guard(fn)
        self.app.call_from_thread(self._got, part, out)

    def _got(self, part: str, d: Dict) -> None:
        pal = self.app.pal
        self.view[part] = d
        if part == "visibility":
            w = self.query_one("#o-alt", CanvasView)
            if not d or "error" in d:
                w.draw_fn = None; w.update(Text(d.get("error", "no site set in .env") if d else "no site", style=pal["dim"]))
                return
            h0 = int(d["start_utc"][11:13]) + int(d["start_utc"][14:16]) / 60
            xs = [(h0 + h) for h in d["hours"]]
            dark = [a if s < -18 else float("nan") for a, s in zip(d["alt"], d["sun_alt"])]
            mx = d.get("max_alt_dark")
            w.border_title = f"tonight · altitude · best in dark {mx:.0f}°" if mx is not None else "tonight · never dark-visible"
            w.set_draw(lambda c, r: plot([
                {"x": xs, "y": d["sun_alt"], "kind": "model", "colour": "dim"},
                {"x": xs, "y": d["alt"], "kind": "line", "colour": "grid"},
                {"x": xs, "y": dark, "kind": "line", "colour": "accent"},
                {"x": [xs[0], xs[-1]], "y": [0, 0], "kind": "line", "colour": "dim"}],
                cols=c, rows=r, ylim=(-30, 90), xlabel="UTC hour (24+ is after midnight) · accent = dark & up · dotted = Sun"))
        elif part == "gaia":
            t = Text()
            if "error" in d:
                t.append(d["error"], style=pal["dim"])
            else:
                t.append(f"DR3 {d['source_id']}\n", style=f"bold {pal['ink']}")
                kv(t, "sep", f"{d['sep_arcsec']}″  ({d['n_within']} within 3″)", pal)
                kv(t, "G", f"{d['phot_g_mean_mag']:.3f}" if d.get("phot_g_mean_mag") else "—", pal)
                kv(t, "BP−RP", f"{d['bp_rp']:.3f}" if d.get("bp_rp") is not None else "—", pal)
                if d.get("parallax") is not None:
                    snr = d["parallax"] / d["parallax_error"] if d.get("parallax_error") else 0
                    kv(t, "ϖ", f"{pm(d['parallax'], d['parallax_error'], 'mas')}  (S/N {snr:.0f})", pal)
                if d.get("distance_pc"):
                    kv(t, "1/ϖ", pm(d["distance_pc"], d["distance_err_pc"], "pc"), pal)
                if d.get("pmra") is not None:
                    kv(t, "μα*", pm(d["pmra"], d["pmra_error"], "mas/yr"), pal)
                    kv(t, "μδ", pm(d["pmdec"], d["pmdec_error"], "mas/yr"), pal)
                ru = d.get("ruwe")
                if ru is not None:
                    kv(t, "RUWE", f"{ru:.2f}" + ("  > 1.4: astrometry suspect" if ru > 1.4 else ""), pal,
                       pal["sig3"] if ru > 1.4 else None)
                if d.get("radial_velocity"):
                    kv(t, "RV", pm(d["radial_velocity"], d.get("radial_velocity_error") or 0, "km/s"), pal)
                kv(t, "var", str(d.get("phot_variable_flag") or "—"), pal)
                t.append(f"via {d.get('via', '')}" + (" (ESA archive down)" if d.get("fallback_from") else ""), style=pal["dim"])
            self.query_one("#o-gaia", Static).update(t)
        elif part == "ztf":
            w = self.query_one("#o-lc", CanvasView)
            if "error" in d:
                w.draw_fn = None; w.update(Text(d["error"], style=pal["dim"]))
                return
            col = {"zg": "accent2", "zr": "accent", "zi": "ink"}
            series = [{"x": b["mjd"], "y": b["mag"], "yerr": b["err"], "colour": col.get(k, "ink"), "kind": "points"}
                      for k, b in d["bands"].items()]
            n = " ".join(f"{k} {len(b['mjd'])}" for k, b in d["bands"].items())
            w.border_title = f"ZTF light curve · measured · {n}" + (" · SATURATED?" if d.get("warning") else "")
            w.set_draw(lambda c, r: plot(series, cols=c, rows=r, invert_y=True, xlabel="MJD · g blue-ish, r accent"))
        elif part == "context":
            t = Text()
            if "error" in d:
                t.append(d["error"], style=pal["dim"])
            else:
                for tg in d.get("targets", []):
                    kv(t, "target", f"{tg['tid']} {tg['name']} ({tg['cls']})", pal, pal["accent"])
                    if tg.get("porb_d"):
                        kv(t, "P_orb", f"{tg['porb_d']} d", pal)
                    if tg.get("known_eruptions"):
                        kv(t, "eruptions", tg["known_eruptions"].replace(";", " "), pal)
                for m in d.get("mentions", [])[:6]:
                    kv(t, "mentioned", f"{m['file']} ×{m['count']}", pal)
                for e in d.get("calendar", [])[:3]:
                    kv(t, "calendar", f"{countdown(e['days_to_start'])} {e['title'][:50]}", pal, pal["accent"])
                if not (d.get("targets") or d.get("mentions") or d.get("calendar")):
                    t.append("not in any programme yet", style=pal["dim"])
            self.query_one("#o-ctx", Static).update(t)
            w = self.query_one("#o-bin", CanvasView)
            b = d.get("binary") if isinstance(d, dict) else None
            if b:
                from astropy.time import Time
                from .wire import orbit_phase
                ph = orbit_phase(Time.now().jd, b["t0_jd"], b["period_d"]) if b.get("t0_jd") else 0.25
                w.border_title = f"binary · model · P {b['period_d']} d · q {b['q']:.2f} · i {b['incl_deg']:.0f}°" + \
                    (f" · φ {ph:.2f}" if b.get("t0_jd") else " · phase unknown")
                w.set_draw(lambda c, r: Binary(q=b["q"], incl_deg=b["incl_deg"], phase=ph).draw(c, r).runs())
            else:
                w.draw_fn = None
                w.update(Text("no binary model for this object", style=pal["dim"]))

    def action_export(self, kind: str) -> None:
        if "resolve" not in self.view or "error" in self.view.get("resolve", {}):
            self.app.notify("resolve an object first", severity="warning")
            return
        self.app.notify(f"rendering {kind} …", timeout=4)
        self._export(kind)

    @work(thread=True)
    def _export(self, kind: str) -> None:
        from . import export
        try:
            if kind == "lightcurve":
                p = export.lightcurve(self.view, palette="paper" if self.app.settings["theme"] in ("paper", "plate") else "ink")
            elif kind == "finding":
                p = export.finding(self.view)
            else:
                b = (self.view.get("context") or {}).get("binary")
                if not b:
                    raise ValueError("no binary model for this object")
                from astropy.time import Time
                from .wire import orbit_phase
                ph = orbit_phase(Time.now().jd, b["t0_jd"], b["period_d"]) if b.get("t0_jd") else 0.25
                p = export.binary(b, ph, self.view["resolve"]["name"])
            self.app.call_from_thread(self.app.notify, str(p), title=f"{kind} saved", timeout=8)
            self.app.call_from_thread(self.app.push_screen, ImageScreen(p))
            if self.app.settings.get("sound"):
                chime.play("soft")
        except Exception as e:  # noqa: BLE001
            self.app.call_from_thread(self.app.notify, f"{type(e).__name__}: {e}", title=f"{kind} failed",
                                      severity="error", timeout=10)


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
        t.append(f"  {d['site']}  {d['utc']} UTC  LST {d['lst']}", style=pal["ink"])
        t.append(f"   ☉ {d['sun']['alt']:+.0f}°   ☾ {d['moon']['alt']:+.0f}°   {n} {name} above the horizon",
                 style=pal["dim"])
        self.query_one("#k-head", Static).update(t)
        live = abs((self.when.timestamp() - time.time())) < 120
        self.query_one("#k-map").border_title = ("sky now" if live else "sky at " + d["utc"][11:] + " UTC") + \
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
            t.append(f"dark {d['dark_utc'][0]}–{d['dark_utc'][1]} UTC · above 30°\n\n", style=pal["dim"])
            for x in d["targets"]:
                g, st = CLASS_STYLE.get(x["cls"], ("·", "dim"))
                t.append(f"{g} ", style=pal[st]); t.append(f"{x['name'][:16]:<17}", style=pal["ink"])
                t.append(f"{x['hours_up']:4.1f} h  ↑{x['peak_alt']:3.0f}°  ☾{x['moon_sep']:4.0f}°\n", style=pal["dim"])
            t.append("\no opens the top one", style=pal["dim"])
        self.query_one("#k-list", Static).update(t)


# ===================================================================================================== images
MODE_NOTE = {"dither": "braille dither in theme ink", "tone": "half-blocks toned to the theme",
             "true": "half-blocks, true colour"}


class ImageView(Widget):
    """An image drawn with Textual's line API. Each row is built as a Strip of Segments in a worker thread, so the UI
    thread only copies finished lines: no Rich Text measuring and no layout pass per frame. Renders are cached in
    imageview; a new path or size keeps the previous frame on screen until the next one is ready."""

    DEFAULT_CSS = "ImageView { height: 1fr; }"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.path: Optional[Path] = None
        self.fit = "contain"
        self.mode: Optional[str] = None          # None: the gallery preview setting
        self._gen = 0
        self._strips: List[Strip] = []

    def show(self, path, fit: Optional[str] = None) -> None:
        self.path = Path(path) if path else None
        if fit:
            self.fit = fit
        self.redraw()

    def message(self, text: str) -> None:
        from rich.segment import Segment
        from rich.style import Style
        self.path = None
        self._strips = [Strip([Segment(text, Style.parse(self.app.pal["dim"]))])]
        self.refresh()

    def on_resize(self) -> None:
        self.redraw()

    def redraw(self) -> None:
        w, h = self.content_size.width, self.content_size.height
        if not self.path or w < 4 or h < 2:
            return
        self._gen += 1
        name = self.app.settings.get("theme", "ink")
        self._job(self._gen, self.path, w, h, self.mode or self.app.settings.get("image_mode", "dither"),
                  dict(PALETTES[name]), self.fit)

    @work(thread=True, exclusive=True, group="image")
    def _job(self, gen, path, w, h, mode, pal, fit) -> None:
        from rich.segment import Segment
        from rich.style import Style
        from . import imageview
        try:
            rows = imageview.render(path, w, h, mode, pal, fit)
            strips = [Strip([Segment(s, Style.parse(c)) for s, c in row]) for row in rows]
        except Exception as e:  # noqa: BLE001
            strips = [Strip([Segment(f"cannot show {Path(path).name}: {type(e).__name__}: {e}",
                                     Style.parse(self.app.pal["dim"]))])]
        self.app.call_from_thread(self._done, gen, strips)

    def _done(self, gen, strips) -> None:
        if gen == self._gen:                     # a newer request superseded this one
            self._strips = strips
            self.refresh()

    def render_line(self, y: int) -> Strip:
        if 0 <= y < len(self._strips):
            return self._strips[y]
        return Strip.blank(self.size.width)


def _cycle_mode(app) -> str:
    from . import imageview
    cur = app.settings.get("image_mode", "dither")
    nxt = imageview.MODES[(imageview.MODES.index(cur) + 1) % len(imageview.MODES)] if cur in imageview.MODES \
        else "dither"
    app.settings["image_mode"] = nxt
    save_settings(app.settings)
    return nxt


def _open_external(path: Path) -> None:
    import os
    try:
        os.startfile(str(path))                          # Windows
    except AttributeError:
        webbrowser.open(Path(path).as_uri())


class ImageScreen(Screen):
    """One image, full screen, in true colour. c fills or fits; enter opens the original file."""
    BINDINGS = [Binding("escape,q", "app.pop_screen", "back"), Binding("c", "toggle_fit", "fill / fit"),
                Binding("enter", "external", "open original")]

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        self.fit = "contain"

    def compose(self) -> ComposeResult:
        yield ImageView(id="img")
        yield Footer()

    def on_mount(self) -> None:
        self._titles()
        v = self.query_one("#img", ImageView)
        v.mode = "true"
        v.show(self.path, self.fit)

    def _titles(self) -> None:
        from . import imageview
        w = self.query_one("#img")
        w.border_title = f"{self.path.name} · {imageview.size_info(self.path) or ''}"
        w.border_subtitle = "half-block preview, contrast-stretched · enter opens the full image"

    def action_toggle_fit(self) -> None:
        self.fit = "cover" if self.fit == "contain" else "contain"
        self.query_one("#img", ImageView).show(self.path, self.fit)

    def action_external(self) -> None:
        _open_external(self.path)

    def repaint(self) -> None:
        self._titles()
        self.query_one("#img", ImageView).redraw()


class Gallery(Screen):
    BINDINGS = [Binding("escape,q", "app.pop_screen", "back"), Binding("enter", "view", "view"),
                Binding("d", "mode", "preview style"), Binding("o", "external", "open original"),
                Binding("w", "paint", "new wallpaper"), Binding("r", "reload", "reload")]

    def compose(self) -> ComposeResult:
        with Horizontal(id="g-main"):
            yield OptionList(id="g-list")
            yield ImageView(id="g-preview")
        yield Footer()

    def on_mount(self) -> None:
        self.files: List[Path] = []
        self._timer = None
        self.action_reload()
        self.query_one("#g-list").focus()
        self._warm()

    @work(thread=True, group="warm")
    def _warm(self) -> None:
        from . import imageview
        imageview.warm(list(self.files))

    def action_reload(self) -> None:
        from . import imageview
        pal = self.app.pal
        self.files = imageview.gallery()
        ol = self.query_one("#g-list", OptionList)
        keep = ol.highlighted
        ol.clear_options()
        day = None
        for p in self.files:
            t = Text()
            kind = imageview.describe(p)
            parts = p.stem.split("-")
            stamp = parts[-2:] if len(parts) >= 3 and parts[-2].isdigit() else [p.stem]
            what = parts[1] if kind in ("wallpaper",) and len(parts) > 3 else \
                " ".join(parts[1:-2]) if len(parts) > 3 else ""
            when = f"{stamp[0][6:8]}/{stamp[0][4:6]} {stamp[1][:2]}:{stamp[1][2:4]}" if len(stamp) == 2 else stamp[0]
            t.append(" ▪ " if kind == "wallpaper" else " ◦ ", style=pal["accent"] if kind == "wallpaper" else pal["dim"])
            t.append(f"{kind:<13}", style=pal["ink"])
            t.append(f"{what[:12]:<13}", style=pal["accent2"] if "accent2" in pal else pal["dim"])
            t.append(when, style=pal["dim"])
            ol.add_option(Option(t))
        self.query_one("#g-list").border_title = f"exports · {len(self.files)}"
        self.query_one("#g-list").border_subtitle = "data/deck/exports"
        self._subtitle()
        if self.files:
            ol.highlighted = min(keep or 0, len(self.files) - 1)
            self._show_now(ol.highlighted)
        else:
            self.query_one("#g-preview", ImageView).message("nothing exported yet: w paints a wallpaper")

    def _subtitle(self) -> None:
        self.query_one("#g-preview").border_subtitle = \
            f"preview: {MODE_NOTE[self.app.settings.get('image_mode', 'dither')]} · enter opens it in true colour"

    def _show_now(self, i: int) -> None:
        from . import imageview
        if not (0 <= i < len(self.files)):
            return
        p = self.files[i]
        w = self.query_one("#g-preview", ImageView)
        w.border_title = f"{p.name} · {imageview.size_info(p) or ''}"
        w.show(p)

    @on(OptionList.OptionHighlighted, "#g-list")
    def _hl(self, ev) -> None:
        # debounce: holding an arrow key should not queue a render per row
        if self._timer is not None:
            self._timer.stop()
        i = ev.option_index
        self._timer = self.set_timer(0.09, lambda: self._show_now(i))

    @on(OptionList.OptionSelected, "#g-list")
    def _sel(self, ev) -> None:
        self.action_view()

    def _cur(self) -> Optional[Path]:
        i = self.query_one("#g-list", OptionList).highlighted
        return self.files[i] if i is not None and 0 <= i < len(self.files) else None

    def action_view(self) -> None:
        if self._cur():
            self.app.push_screen(ImageScreen(self._cur()))

    def action_mode(self) -> None:
        _cycle_mode(self.app)
        self._subtitle()
        self.query_one("#g-preview", ImageView).redraw()

    def action_external(self) -> None:
        if self._cur():
            _open_external(self._cur())

    def action_paint(self) -> None:
        self.app.make_wallpaper(then=self.action_reload)

    def repaint(self) -> None:
        self.action_reload()


# =================================================================================================== settings
class Settings(Screen):
    BINDINGS = [Binding("escape,q", "app.pop_screen", "back")]
    ITEMS = [("theme", list(PALETTES)), ("sound", [False, True]), ("splash", [True, False]),
             ("splash_variant", ["random"] + list(splash.VARIANTS)), ("reduced_motion", [False, True]),
             ("refresh_s", [60, 120, 300, 900]), ("image_mode", ["dither", "tone", "true"]),
             ("test_chime", None)]

    def compose(self) -> ComposeResult:
        yield Static(id="s-head")
        yield OptionList(id="s-list")
        yield Footer()

    def on_mount(self) -> None:
        pal = self.app.pal
        self.query_one("#s-head", Static).update(Text(" settings · enter cycles a value · saved to data/deck/settings.json",
                                                      style=pal["dim"]))
        self._fill()
        self.query_one("#s-list").focus()

    def _fill(self, keep: int = 0) -> None:
        pal = self.app.pal
        ol = self.query_one("#s-list", OptionList)
        ol.clear_options()
        for k, opts in self.ITEMS:
            t = Text()
            t.append(f"  {k.replace('_', ' '):<18}", style=pal["ink"])
            if opts is None:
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

    def repaint(self) -> None:
        self._fill(self.query_one("#s-list", OptionList).highlighted or 0)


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
