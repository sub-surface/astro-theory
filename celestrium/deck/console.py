"""The Console screen: streams, alerts (search, quick filters, load more), T CrB and the calendar."""
from __future__ import annotations

import json
import random
import time
from datetime import datetime, timezone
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
from .ui import CanvasView, kv  # noqa: F401
from .objects import ObjectScreen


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
        t.append(clock(datetime.now(timezone.utc), "%a %d %b %Y  %H:%M"), style=pal["ink"])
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
        from .paths import REPO
        if REPO is None:                              # the poller writes into a checkout's data/alerts
            self.app.notify("alert polling runs from a Celestrium checkout; the installed deck reads the snapshot",
                            title="poll", timeout=6)
            return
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
