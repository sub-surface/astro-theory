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

from .paths import ROOT, CACHE as _CACHE, HEALTH as _HEALTH, REPO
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
    if REPO is None:                                  # an installed deck must not report whatever repo it sits in
        return ""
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
    if REPO is None:                                  # API keys are a repo-mode concern; the public deck needs none
        return {}
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    return {k: bool(os.environ.get(v)) for k, v in
            [("ads", "ADS_DEV_KEY"), ("gcn", "GCN_CLIENT_SECRET"), ("lasair", "LASAIR_TOKEN"), ("aavso", "AAVSO_TOKEN")]}


_TEX = [(r"\rightarrow", "→"), (r"\to", "→"), (r"\pm", "±"), (r"\sim", "~"), (r"\times", "×"),
        (r"\gamma", "γ"), (r"\mu", "μ"), (r"\nu", "ν"), (r"\alpha", "α"), (r"\sigma", "σ"),
        (r"\Lambda", "Λ"), (r"\odot", "⊙"), (r"\lesssim", "≲"), (r"\gtrsim", "≳"), (r"~", " ")]


def detex(s: str) -> str:
    """Light LaTeX clean-up for feed titles and abstracts: common macros to Unicode, drop $ { } and sub/superscript
    markers. Display only; the stored item keeps the original."""
    if "$" not in s and "\\" not in s:
        return s
    for a, b in _TEX:
        s = re.sub(re.escape(a) + r"(?![A-Za-z])", b, s)
    s = re.sub(r"\\(mathrm|rm|textrm|mathit|text|mathbf|bf)\s*", "", s)
    s = s.replace("$", "").replace("{", "").replace("}", "").replace("~", " ")
    s = re.sub(r"(?<=\w)[_^](?=\w)", "", s)
    return re.sub(r"\s+", " ", s).strip()


def alerts(days: int = 7, limit: int = 60, unscored: bool = False) -> Dict:
    """Scored items from the last `days` (newest and loudest first); unscored=True adds the wide net."""
    rows = []
    for f in [ALERTS / "items.jsonl"] + ([ALERTS / "unscored.jsonl"] if unscored else []):
        if not f.exists():
            continue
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
    for r in sorted(rows, key=lambda r: (r.get("score", 0), r.get("day", "")), reverse=True):   # loudest, newest
        key = r.get("title", "")[:90]
        if key in seen:
            continue
        seen.add(key)
        items.append({"title": detex(r.get("title", "")), "source": r.get("source", ""), "score": r.get("score", 0),
                      "act": r.get("score", 0) >= ACT, "day": r.get("day", ""), "link": r.get("link", ""),
                      "hits": r.get("hits", {}), "summary": detex((r.get("summary") or "")[:1200])})
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return {"days": days, "unscored": unscored, "n": len(items), "act": sum(i["act"] for i in items),
            "today": sum(i["day"] == today for i in items), "items": items[:limit]}


def calendar(horizon_days: int = 400) -> Dict:
    ev = None
    if REPO is None:                                  # installed: the feed's copy of the calendar is the freshest
        from . import feed
        ev = feed.get().get("events")
    if ev is None:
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
    # Uncertainty (CLAUDE.md 3A, no naked numbers): the period error (0.064 d, bootstrap in EXP-2026-Y) propagated
    # over the cycles since t0, in quadrature with the 0.011-cycle offset between our minimum and the literature
    # light-minimum ephemeris, taken as the systematic floor until DR4's RVs fix the conjunction (prediction P2).
    n_cyc = abs(jd - TCRB["t0"]) / TCRB["period"]
    ph_err = float(((n_cyc * 0.064 / TCRB["period"]) ** 2 + 0.011 ** 2) ** 0.5)
    out = {"phase": round(ph, 3), "phase_err": round(ph_err, 3),
           "phase_note": "0 = giant in front (deeper ellipsoidal minimum); error: period + ephemeris offset",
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


def ledger_counts(path: Path) -> Dict[str, int]:
    """Experiments per status, one per ledger row (the same parsing as site/scripts/sync.mjs, so the deck, the
    snapshot and the site agree). A status word mentioned in an audit note does not count."""
    if not path.exists():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    try:
        head = next(i for i, l in enumerate(lines) if l.startswith("| ID | Title & Focus |"))
    except StopIteration:
        return {}
    cols = [c.strip() for c in lines[head].split("|")[1:-1]]
    col = next(i for i, c in enumerate(cols) if c.startswith("Status"))
    statuses = []
    for l in lines[head + 2:]:
        if not l.startswith("| **EXP-"):
            break
        c = l.split(" | ")
        m = re.search(r"\*\*([^*]+)\*\*", c[col]) if col < len(c) else None
        statuses.append((m.group(1) if m else (c[col] if col < len(c) else "")).strip().upper())
    return {k.lower(): sum(k in s for s in statuses) for k in ("SOUND", "NEEDS RERUN", "SYNTHETIC ONLY", "PLANNED", "WITHDRAWN")}


def repo() -> Dict:
    if REPO is None:                                  # installed: the site's feed (or the bundled snapshot)
        from . import feed
        f = feed.get()
        return {"feed_from": f.get("_from"), "commit": f.get("commit", ""), "dirty": 0, "unpushed": 0, "ledger": f.get("ledger", {}),
                "notes": f.get("notes", 0), "watch": f.get("watch", 0), "latest_watch": f.get("latest_watch"),
                "snapshot_utc": f.get("generated_utc"), "site": f.get("site")}
    led = ledger_counts(ROOT / "docs" / "ledger.md")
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
            "match": t.match_kind, "aliases": list(t.aliases)[:12], "via": _simbad_server()}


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
    if dec < -31:
        return {"error": "outside the ZTF footprint (Palomar reaches dec ≈ −31°); try Rubin/Lasair or ASAS-SN"}
    import requests
    url = ("https://irsa.ipac.caltech.edu/cgi-bin/ZTF/nph_light_curves"
           f"?POS=CIRCLE+{ra}+{dec}+{radius_deg}&BAD_CATFLAGS_MASK=32768&FORMAT=csv")
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    from astropy.io import ascii
    t = ascii.read(r.text, format="csv")
    if len(t) == 0:
        return {"error": "no unflagged ZTF photometry within 1.8\" (sources brighter than ~12.5 mag saturate; "
                         "fainter ones may sit in a chip gap)"}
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


# ------------------------------------------------------------------------------------------------- cache
CACHE = _CACHE
TTL_DAYS = {"resolve": 30, "gaia_dr3": 3650, "ztf": 3}      # DR3 never changes; ZTF grows nightly


def cached(kind: str, key: str, fn, refresh: bool = False):
    """Disk cache for archive answers. Errors are never cached, so an outage is retried next time."""
    import hashlib
    f = CACHE / kind / (hashlib.sha1(key.encode()).hexdigest()[:16] + ".json")
    if not refresh and f.exists() and time.time() - f.stat().st_mtime < TTL_DAYS.get(kind, 1) * 86400:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            d["_cached"] = True
            return d
        except ValueError:
            pass
    t0 = time.time()
    d = _guard(fn)
    _log_health(kind, d, time.time() - t0)
    if isinstance(d, dict) and "error" not in d:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, default=str), encoding="utf-8")
    return d


HEALTH = _HEALTH


def _simbad_server() -> str:
    try:
        from celestrium.archives.resolvers import _SIMBAD_OK
        return str(_SIMBAD_OK[0]).replace("https://", "").split("/")[0]
    except Exception:  # noqa: BLE001
        return ""


def _log_health(kind: str, d, seconds: float) -> None:
    """One line per real archive call (cache misses only): which service answered, how fast, or what failed.
    A slow mirror then shows up as a number in `health()` instead of as a hang nobody can explain."""
    try:
        ok = isinstance(d, dict) and "error" not in d
        via = (d.get("via") or d.get("source") or "") if isinstance(d, dict) else ""
        row = {"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": kind, "ok": ok,
               "s": round(seconds, 2), "via": str(via)[:60],
               "error": "" if ok else str((d or {}).get("error", "") if isinstance(d, dict) else d)[:120]}
        HEALTH.parent.mkdir(parents=True, exist_ok=True)
        with open(HEALTH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except Exception:  # noqa: BLE001 - logging must never break a lookup
        pass


def health(days: int = 7) -> Dict:
    """Archive calls over the last `days`, per kind: count, success rate, median and worst latency, last error."""
    import statistics
    out: Dict = {"days": days, "kinds": {}}
    if not HEALTH.exists():
        return out
    cut = datetime.now(timezone.utc).timestamp() - days * 86400
    rows = []
    for line in HEALTH.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            if datetime.fromisoformat(r["t"]).timestamp() >= cut:
                rows.append(r)
        except (ValueError, KeyError):
            continue
    for kind in sorted({r["kind"] for r in rows}):
        rs = [r for r in rows if r["kind"] == kind]
        secs = [r["s"] for r in rs]
        errs = [r for r in rs if not r["ok"]]
        out["kinds"][kind] = {"n": len(rs), "ok_rate": round(1 - len(errs) / len(rs), 3),
                              "median_s": round(statistics.median(secs), 2), "max_s": round(max(secs), 2),
                              "last_via": next((r["via"] for r in reversed(rs) if r["ok"] and r["via"]), ""),
                              "last_error": errs[-1]["error"] if errs else ""}
    return out


PARTS = ("resolve", "gaia", "ztf", "visibility", "context")


def object_view(name: str, parts=PARTS, refresh: bool = False) -> Dict:
    """Resolve, then fetch the other parts concurrently (archive calls are I/O-bound). Cached per object."""
    from concurrent.futures import ThreadPoolExecutor
    res = cached("resolve", name.strip().lower(), lambda: resolve(name), refresh)
    out = {"view": "object", "query": name, "resolve": res}
    if "error" in res:
        return out
    ra, dec = res["ra"], res["dec"]
    key = f"{ra:.6f},{dec:.6f}"
    jobs = {"gaia": lambda: cached("gaia_dr3", key, lambda: gaia(ra, dec), refresh),
            "ztf": lambda: cached("ztf", key, lambda: ztf(ra, dec), refresh),
            "visibility": lambda: _guard(visibility, ra, dec),
            "context": lambda: _guard(context, res["name"], ra, dec)}
    want = [p for p in parts if p in jobs]
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {p: ex.submit(jobs[p]) for p in want}
        for p in want:
            out[p] = futs[p].result()
    return out


def table(names: List[str], parts=("resolve", "gaia"), workers: int = 6) -> Dict:
    """Many objects, one flat row each: the survey verb. Values keep their errors as separate columns."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as ex:
        views = list(ex.map(lambda n: object_view(n, parts), names))
    rows = []
    for v in views:
        r, g = v.get("resolve", {}), v.get("gaia", {}) or {}
        row = {"query": v["query"], "name": r.get("name"), "ra": r.get("ra"), "dec": r.get("dec"),
               "l": r.get("l"), "b": r.get("b"), "otype": r.get("otype"), "error": r.get("error") or g.get("error")}
        for k in ("source_id", "phot_g_mean_mag", "bp_rp", "parallax", "parallax_error", "pmra", "pmra_error",
                  "pmdec", "pmdec_error", "ruwe", "radial_velocity", "radial_velocity_error", "phot_variable_flag"):
            row[k] = g.get(k)
        if "ztf" in v:
            z = v["ztf"]
            row["ztf_n"] = z.get("n"); row["ztf_median_mag"] = z.get("median_mag")
        if "visibility" in v:
            row["max_alt_dark"] = (v["visibility"] or {}).get("max_alt_dark")
        rows.append(row)
    return {"view": "table", "n": len(rows), "columns": list(rows[0]) if rows else [], "rows": rows}


def tonight(min_alt: float = 30.0, cls: Optional[str] = None, limit: int = 40) -> Dict:
    """Which programme targets are up in the dark tonight from the .env site: hours above min_alt while the Sun is
    below -18 deg, peak altitude, and Moon separation. Vectorised over all ~1,300 targets."""
    import numpy as np
    import astropy.units as u
    from astropy.coordinates import AltAz, get_body, get_sun
    from astropy.time import Time
    from . import sky
    s = sky.site()
    if s is None:
        return {"error": "no observing site (settings → site, or OBS_LAT/OBS_LON in .env)"}
    rows = []
    with open(TARGETS, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                rows.append((r["name"], float(r["ra"]), float(r["dec"]), r["cls"], r.get("porb_d", ""),
                             r.get("known_eruptions", "")))
            except ValueError:
                continue
    if cls:
        rows = [r for r in rows if r[3] == cls]
    curve = sky.altitude_curve(0.0, 0.0, s, step_min=15)       # reuse its noon-to-morning grid and Sun
    start = datetime.strptime(curve["start_utc"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    grid = Time(start) + np.array(curve["hours"]) * u.hour
    dark = np.array(curve["sun_alt"]) < -18
    if not dark.any():
        return {"error": "no astronomical darkness tonight at this site", "site": s.name}
    lst = grid[dark].sidereal_time("apparent", longitude=s.lon * u.deg).deg
    ra = np.radians([r[1] for r in rows])[:, None]; dec = np.radians([r[2] for r in rows])[:, None]
    lat = math.radians(s.lat)
    H = np.radians(lst)[None, :] - ra
    alt = np.degrees(np.arcsin(np.sin(lat) * np.sin(dec) + np.cos(lat) * np.cos(dec) * np.cos(H)))
    step_h = 0.25
    hours_up = (alt > min_alt).sum(axis=1) * step_h
    peak = alt.max(axis=1)
    mid = grid[dark][len(lst) // 2]
    moon = get_body("moon", mid)
    from astropy.coordinates import SkyCoord
    tc = SkyCoord([r[1] for r in rows] * u.deg, [r[2] for r in rows] * u.deg)
    msep = tc.separation(SkyCoord(moon.ra, moon.dec)).deg
    order = np.argsort(-(hours_up + peak / 90))
    out = []
    for i in order:
        if hours_up[i] <= 0:
            break
        n, r_, d_, c_, p_, e_ = rows[i]
        out.append({"name": n, "cls": c_, "ra": r_, "dec": d_, "hours_up": float(hours_up[i]),
                    "peak_alt": round(float(peak[i]), 1), "moon_sep": round(float(msep[i]), 1),
                    "porb_d": p_ or None, "eruptions": len([x for x in e_.split(";") if x])})
    t_dark = grid[dark]
    return {"view": "tonight", "site": s.name, "min_alt": min_alt,
            "dark_utc": [t_dark[0].datetime.strftime("%H:%M"), t_dark[-1].datetime.strftime("%H:%M")],
            "n_up": len(out), "n_targets": len(rows), "targets": out[:limit]}


def sky_at(when: Optional[datetime] = None, min_alt: float = 0.0) -> Dict:
    """Alt/az of every programme target, the Sun, the Moon and the two dipole directions at `when` for the .env
    site: the data behind the planisphere. Azimuth from north through east."""
    import numpy as np
    import astropy.units as u
    from astropy.coordinates import AltAz, SkyCoord, get_body, get_sun
    from astropy.time import Time
    from . import sky
    s = sky.site()
    if s is None:
        return {"error": "no observing site (settings → site)"}
    when = when or datetime.now(timezone.utc)
    t = Time(when)
    lst = float(t.sidereal_time("apparent", longitude=s.lon * u.deg).deg)
    lat = math.radians(s.lat)

    def altaz(ra, dec):
        ra = np.radians(np.atleast_1d(ra)); dec = np.radians(np.atleast_1d(dec))
        H = math.radians(lst) - ra
        alt = np.arcsin(np.sin(lat) * np.sin(dec) + np.cos(lat) * np.cos(dec) * np.cos(H))
        az = np.arctan2(-np.sin(H) * np.cos(dec), np.cos(lat) * np.sin(dec) - np.sin(lat) * np.cos(dec) * np.cos(H))
        return np.degrees(alt), np.degrees(az) % 360

    names, ra, dec, cls = [], [], [], []
    with open(TARGETS, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                ra.append(float(r["ra"])); dec.append(float(r["dec"])); names.append(r["name"]); cls.append(r["cls"])
            except ValueError:
                continue
    alt, az = altaz(ra, dec)
    targets = [{"name": n, "cls": c, "alt": round(float(a), 2), "az": round(float(z), 2)}
               for n, c, a, z in zip(names, cls, alt, az) if a > min_alt]
    fr = AltAz(obstime=t, location=sky._loc(s))
    sun = get_sun(t).transform_to(fr); moon = get_body("moon", t, sky._loc(s)).transform_to(fr)
    dirs = []
    for nm, l, b in (("CMB dipole", 264.021, 48.253), ("CatWISE dipole", 238.2, 28.8)):
        c = SkyCoord(l * u.deg, b * u.deg, frame="galactic").icrs
        a, z = altaz(c.ra.deg, c.dec.deg)
        dirs.append({"name": nm, "alt": round(float(a[0]), 1), "az": round(float(z[0]), 1)})
    gp = SkyCoord(np.arange(0, 360, 2.0) * u.deg, np.zeros(180) * u.deg, frame="galactic").icrs
    ga, gz = altaz(gp.ra.deg, gp.dec.deg)
    plane = [[round(float(a), 1), round(float(z), 1)] for a, z in zip(ga, gz) if a > -2]
    return {"view": "sky", "utc": when.strftime("%Y-%m-%d %H:%M"), "site": s.name, "galactic_plane": plane,
            "lst": f"{int(lst / 15):02d}:{int((lst / 15) % 1 * 60):02d}",
            "sun": {"alt": round(float(sun.alt.deg), 1), "az": round(float(sun.az.deg), 1)},
            "moon": {"alt": round(float(moon.alt.deg), 1), "az": round(float(moon.az.deg), 1)},
            "directions": dirs, "n_up": len(targets), "targets": targets}
