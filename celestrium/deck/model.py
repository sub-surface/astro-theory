"""View models: plain dicts built from the repo's state and public archives.

The rule (borrowed from p(doom)'s agent mode): an agent may know anything the screen shows, as a number instead
of a picture, and the screen shows nothing an agent cannot get. Each function is safe to call without a network:
a failed source becomes {"error": "..."} in its slot, never an exception.
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
import subprocess
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
ALERTS = ROOT / "data" / "alerts"
WATCHLIST = ROOT / "celestrium" / "watchlist.json"
SOURCES = ROOT / "celestrium" / "sources.json"
TARGETS = ROOT / "data" / "rn" / "targets.csv"
TCRB_SITE = ROOT / "site" / "src" / "data" / "tcrb.json"


def _guard(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception as e:  # noqa: BLE001 - views report failures, they do not raise
        return {"error": f"{type(e).__name__}: {str(e)[:160]}"}


def _git(*args) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


# ----------------------------------------------------------------------------------------------- console pieces
def streams(now: Optional[float] = None) -> List[Dict]:
    now = now or time.time()
    reg = json.loads(SOURCES.read_text(encoding="utf-8"))["sources"] if SOURCES.exists() else []
    polled = json.loads((ALERTS / "polled.json").read_text()) if (ALERTS / "polled.json").exists() else {}
    groups: Dict[str, Dict] = {}
    for s in reg:
        g = s["id"].split("-")[0]
        cad = float(s.get("cadence_h", 24)) or 1.0
        t = polled.get(s["id"])
        st = groups.setdefault(g, {"stream": g, "last": None, "fresh": False, "sources": 0})
        st["sources"] += 1
        if t:
            st["last"] = max(st["last"] or 0, t)
            if now - t < 3600 * max(cad * 1.5, 26):
                st["fresh"] = True
    out = []
    for g in sorted(groups.values(), key=lambda x: (not x["fresh"], x["stream"])):
        g["age_h"] = round((now - g["last"]) / 3600, 1) if g["last"] else None
        out.append(g)
    return out


def keys() -> Dict[str, bool]:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    return {k: bool(os.environ.get(v)) for k, v in
            [("ads", "ADS_DEV_KEY"), ("gcn", "GCN_CLIENT_SECRET"), ("lasair", "LASAIR_TOKEN"), ("aavso", "AAVSO_TOKEN")]}


def alerts(days: int = 7, limit: int = 60) -> Dict:
    f = ALERTS / "items.jsonl"
    rows = []
    if f.exists():
        cut = (datetime.now(timezone.utc).date().toordinal() - days)
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            try:
                d = date.fromisoformat(r.get("day", "1970-01-01")).toordinal()
            except ValueError:
                continue
            if d >= cut:
                rows.append(r)
    from celestrium.alerts import ACT
    seen, items = set(), []
    for r in sorted(rows, key=lambda r: (-r.get("score", 0), r.get("day", "")), reverse=False):
        key = r.get("title", "")[:90]
        if key in seen:
            continue
        seen.add(key)
        items.append({"title": r.get("title", ""), "source": r.get("source", ""), "score": r.get("score", 0),
                      "act": r.get("score", 0) >= ACT, "day": r.get("day", ""), "link": r.get("link", ""),
                      "hits": r.get("hits", {}), "summary": (r.get("summary") or "")[:1200]})
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return {"days": days, "n": len(items), "act": sum(i["act"] for i in items),
            "today": sum(i["day"] == today for i in items), "items": items[:limit]}


def calendar(horizon_days: int = 400) -> Dict:
    ev = json.loads(WATCHLIST.read_text(encoding="utf-8")) if WATCHLIST.exists() else {}
    ev = ev.get("events", ev) if isinstance(ev, dict) else ev
    today = datetime.now(timezone.utc).date()
    out = []
    for e in ev:
        try:
            s = date.fromisoformat(e["start"]) if e.get("start") else None
            en = date.fromisoformat(e["end"]) if e.get("end") else s
        except ValueError:
            continue
        if s is None or (e.get("outcome") or "").strip():
            continue
        if en and en < today:
            continue
        if (s - today).days > horizon_days:
            continue
        out.append({"id": e.get("id"), "title": e.get("title", ""), "kind": e.get("kind", ""),
                    "target": e.get("target", ""), "start": s.isoformat(), "end": en.isoformat() if en else None,
                    "days_to_start": (s - today).days, "open": s <= today})
    out.sort(key=lambda x: x["start"])
    nxt = next((x for x in out if x["kind"] == "release" and not x["open"]), None) or \
        next((x for x in out if not x["open"]), None)
    return {"events": out, "next": nxt}


def tcrb() -> Dict:
    from astropy.time import Time
    from .wire import TCRB, orbit_phase
    jd = Time.now().jd
    ph = float(orbit_phase(jd, TCRB["t0"], TCRB["period"]))
    out = {"phase": round(ph, 3), "phase_note": "0 = giant in front (deeper ellipsoidal minimum)",
           "days_to_conjunction": round((1 - ph) * TCRB["period"], 1),
           "days_to_half": round(((0.5 - ph) % 1) * TCRB["period"], 1),
           "model": {"q": round(TCRB["q"], 3), "incl_deg": TCRB["incl"], "period_d": TCRB["period"]}}
    if TCRB_SITE.exists():
        d = json.loads(TCRB_SITE.read_text(encoding="utf-8"))
        v = d.get("V", {})
        keys_ = [k for k in v if k != "t"]
        if v.get("t") and keys_:
            t, m = v["t"], v[keys_[0]]
            out["V"] = {"t": t[-400:], "mag": m[-400:], "latest": m[-1], "latest_year": t[-1],
                        "source": "AAVSO/ANS V via site/src/data/tcrb.json"}
        n = d.get("n", {})
        out["uv_latest"] = n.get("uv_latest")
    return out


def repo() -> Dict:
    led = {}
    lp = ROOT / "docs" / "ledger.md"
    if lp.exists():
        txt = lp.read_text(encoding="utf-8")
        for k in ("SOUND", "NEEDS RERUN", "SYNTHETIC ONLY", "PLANNED", "WITHDRAWN"):
            led[k.lower()] = len(re.findall(rf"\*\*{k}", txt))
    return {"commit": _git("rev-parse", "--short", "HEAD"),
            "dirty": len([l for l in _git("status", "--porcelain", "--untracked-files=no").splitlines() if l]),
            "unpushed": len(_git("log", "@{u}..", "--oneline").splitlines()),
            "ledger": led,
            "notes": len(list((ROOT / "docs" / "notes").glob("*.md"))),
            "watch": len(list((ROOT / "docs" / "watch").glob("*.md")))}


def console() -> Dict:
    from . import sky
    return {"view": "console", "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sky": _guard(sky.now), "streams": _guard(streams), "keys": _guard(keys), "alerts": _guard(alerts),
            "calendar": _guard(calendar), "tcrb": _guard(tcrb), "repo": _guard(repo)}


# ------------------------------------------------------------------------------------------------ object pieces
def resolve(name: str) -> Dict:
    from celestrium.archives import resolvers
    t = resolvers.resolve_target(name)
    if t is None:
        return {"error": f"could not resolve '{name}'"}
    from astropy.coordinates import SkyCoord
    import astropy.units as u
    c = SkyCoord(t.ra * u.deg, t.dec * u.deg)
    from .fmt import sexa
    return {"name": t.display_name, "query": name, "ra": t.ra, "dec": t.dec, "sexa": sexa(t.ra, t.dec),
            "l": round(float(c.galactic.l.deg), 4), "b": round(float(c.galactic.b.deg), 4),
            "constellation": c.get_constellation(), "otype": t.otype, "class": t.object_class,
            "match": t.match_kind, "aliases": list(t.aliases)[:12]}


def _gaia_esa(ra, dec, radius_arcsec):
    import pyvo
    q = (f"SELECT TOP 3 source_id, ra, dec, parallax, parallax_error, pmra, pmra_error, pmdec, pmdec_error, "
         f"phot_g_mean_mag, bp_rp, ruwe, radial_velocity, radial_velocity_error, phot_variable_flag, "
         f"DISTANCE(POINT(ra, dec), POINT({ra}, {dec})) AS sep FROM gaiadr3.gaia_source "
         f"WHERE 1 = CONTAINS(POINT(ra, dec), CIRCLE({ra}, {dec}, {radius_arcsec / 3600})) ORDER BY sep")
    t = pyvo.dal.TAPService("https://gea.esac.esa.int/tap-server/tap").run_sync(q).to_table()
    rows = []
    for r in t:
        rows.append({k: r[k] for k in t.colnames})
    for r in rows:
        r["sep_arcsec"] = float(r.pop("sep")) * 3600
    return rows, "ESA Gaia archive"


_VIZ = {"Source": "source_id", "RA_ICRS": "ra", "DE_ICRS": "dec", "Plx": "parallax", "e_Plx": "parallax_error",
        "pmRA": "pmra", "e_pmRA": "pmra_error", "pmDE": "pmdec", "e_pmDE": "pmdec_error", "Gmag": "phot_g_mean_mag",
        "BP-RP": "bp_rp", "RUWE": "ruwe", "RV": "radial_velocity", "e_RV": "radial_velocity_error",
        "VarFlag": "phot_variable_flag"}


def _gaia_vizier(ra, dec, radius_arcsec):
    import astropy.units as u
    from astropy.coordinates import SkyCoord
    from astroquery.vizier import Vizier
    err = None
    for server in ("vizier.cds.unistra.fr", "vizier.cfa.harvard.edu"):
        try:
            v = Vizier(columns=list(_VIZ), row_limit=3)
            v.VIZIER_SERVER = server
            c = SkyCoord(ra * u.deg, dec * u.deg)
            res = v.query_region(c, radius=radius_arcsec * u.arcsec, catalog="I/355/gaiadr3")
            if not res:
                return [], f"VizieR I/355 ({server})"
            t = res[0]
            rows = []
            for r in t:
                d = {_VIZ[k]: r[k] for k in t.colnames if k in _VIZ}
                d["sep_arcsec"] = float(SkyCoord(d["ra"] * u.deg, d["dec"] * u.deg).separation(c).arcsec)
                rows.append(d)
            rows.sort(key=lambda d: d["sep_arcsec"])
            return rows, f"VizieR I/355 ({server})"
        except Exception as e:  # noqa: BLE001 - next mirror
            err = e
    raise err


def _clean(v):
    if v is None or getattr(v, "mask", False) is True:
        return None
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, bytes):
        v = v.decode()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def gaia(ra: float, dec: float, radius_arcsec: float = 3.0) -> Dict:
    """Gaia DR3 at a position: the ESA archive first, VizieR (CDS, then the CfA mirror) when it is down."""
    errors = []
    for fn in (_gaia_esa, _gaia_vizier):
        try:
            rows, via = fn(ra, dec, radius_arcsec)
            break
        except Exception as e:  # noqa: BLE001
            errors.append(f"{fn.__name__}: {type(e).__name__}")
    else:
        return {"error": "Gaia DR3 unreachable (" + "; ".join(errors) + ")"}
    if not rows:
        return {"error": f"no Gaia DR3 source within {radius_arcsec}\"", "via": via}
    r = {k: _clean(v) for k, v in rows[0].items()}
    r["source_id"] = str(r["source_id"]); r["sep_arcsec"] = round(r["sep_arcsec"], 2)
    r["n_within"] = len(rows); r["via"] = via
    if errors:
        r["fallback_from"] = errors
    p, pe = r.get("parallax"), r.get("parallax_error")
    if p and pe and p / pe > 5:
        r["distance_pc"] = 1000 / p; r["distance_err_pc"] = 1000 * pe / p ** 2
        r["distance_note"] = "1/parallax (S/N > 5); no zero-point correction"
    else:
        r["distance_note"] = "parallax S/N < 5: no simple distance"
    return r


def ztf(ra: float, dec: float, radius_deg: float = 0.0005) -> Dict:
    import requests
    url = ("https://irsa.ipac.caltech.edu/cgi-bin/ZTF/nph_light_curves"
           f"?POS=CIRCLE+{ra}+{dec}+{radius_deg}&BAD_CATFLAGS_MASK=32768&FORMAT=csv")
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    from astropy.io import ascii
    t = ascii.read(r.text, format="csv")
    if len(t) == 0:
        return {"error": "no unflagged ZTF photometry within 1.8\" (objects brighter than ~12.5 mag saturate)"}
    out = {"n": len(t), "bands": {}}
    for f in sorted(set(t["filtercode"])):
        s = t[t["filtercode"] == f]
        s.sort("mjd")
        out["bands"][str(f)] = {"mjd": [round(float(x), 5) for x in s["mjd"]], "mag": [round(float(x), 4) for x in s["mag"]],
                                "err": [round(float(x), 4) for x in s["magerr"]]}
    allm = [m for b in out["bands"].values() for m in b["mag"]]
    med = sorted(allm)[len(allm) // 2]
    out["median_mag"] = med
    if med < 13.0:
        out["warning"] = "median brighter than 13 mag: ZTF photometry is likely saturated"
    return out


def context(name: str, ra: float, dec: float) -> Dict:
    """What the programmes already know about this object."""
    from .wire import _BUILTIN_HINTS
    out: Dict = {"targets": [], "mentions": [], "calendar": []}
    if TARGETS.exists():
        with open(TARGETS, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                try:
                    dra = (float(r["ra"]) - ra) * math.cos(math.radians(dec)); dde = float(r["dec"]) - dec
                except ValueError:
                    continue
                if math.hypot(dra, dde) * 3600 < 10:
                    out["targets"].append({k: r[k] for k in ("tid", "name", "cls", "year", "porb_d", "known_eruptions")})
    words = {name.lower()} | {n.lower() for n in [t["name"] for t in out["targets"]]}
    for sub in ("notes", "watch", "programmes"):
        for p in sorted((ROOT / "docs" / sub).glob("*.md")):
            txt = p.read_text(encoding="utf-8").lower()
            hits = sum(txt.count(w) for w in words if len(w) > 2)
            if hits:
                out["mentions"].append({"file": f"docs/{sub}/{p.name}", "count": hits})
    cal = calendar(horizon_days=4000).get("events", [])
    out["calendar"] = [e for e in cal if any(w in (e["target"] + " " + e["title"]).lower() for w in words if len(w) > 2)]
    names = [name] + [t["name"] for t in out["targets"]]
    out["binary"] = next((_BUILTIN_HINTS[k] for k in (re.sub(r"^v\*\s*", "", n.lower()).replace(" ", "") for n in names)
                          if k in _BUILTIN_HINTS), None)
    if not out["binary"]:
        for t in out["targets"]:
            try:
                p = float(t["porb_d"])
                out["binary"] = {"period_d": p, "q": 0.7, "incl_deg": 60.0, "assumed": "q and i assumed (0.7, 60 deg)"}
                break
            except (TypeError, ValueError):
                continue
    return out


def visibility(ra: float, dec: float) -> Dict:
    from . import sky
    return sky.altitude_curve(ra, dec)


def object_view(name: str) -> Dict:
    """Everything, sequentially (the TUI runs the same pieces in parallel workers)."""
    res = _guard(resolve, name)
    out = {"view": "object", "query": name, "resolve": res}
    if "error" in res:
        return out
    ra, dec = res["ra"], res["dec"]
    out["gaia"] = _guard(gaia, ra, dec)
    out["ztf"] = _guard(ztf, ra, dec)
    out["visibility"] = _guard(visibility, ra, dec)
    out["context"] = _guard(context, res["name"], ra, dec)
    return out
