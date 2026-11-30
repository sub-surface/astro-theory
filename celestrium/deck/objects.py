"""The Object screen: identity, tonight, Gaia, ZTF, context and exports for any resolvable name."""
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
from .ui import CanvasView, kv  # noqa: F401
from .images import ImageScreen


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
                w.draw_fn = None; w.update(Text(d.get("error", "no site set (settings → site)") if d else "no site", style=pal["dim"]))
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
