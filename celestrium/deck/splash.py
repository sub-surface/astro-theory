"""Boot splash: one of several animations, chosen at random, and a boot crawl of real checks.

Animations are pure functions frame(t, cols, rows, rng) -> Canvas, so they are testable and the app only times them.
Every crawl line is a measured fact about this machine and this repo right now; a check that fails says so
("—"), it is never faked to look busy.
"""
from __future__ import annotations

import json
import math
import os
import platform
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Tuple

from .braille import Canvas, mollweide

from .paths import ROOT, REPO

LOGO = [
    "┌─┐┌─┐┬  ┌─┐┌─┐┌┬┐┬─┐┬┬ ┬┌┬┐",
    "│  ├┤ │  ├┤ └─┐ │ ├┬┘││ ││││",
    "└─┘└─┘┴─┘└─┘└─┘ ┴ ┴└─┴└─┘┴ ┴",
]

TIPS = [
    "every number on screen carries its error bar; a bare number is a bug",
    "measured things are drawn solid, models dotted — and the models say so",
    "o opens an object · c the console · s settings · q steps back",
    "`celestrium deck --agent` speaks JSON lines: anything on screen is one command away",
    "the chime is off by default; settings → sound",
    "wallpapers: `w` anywhere — a different palette each time",
    "T CrB phase 0 = the giant in front; the deeper ellipsoidal minimum",
    "Gaia DR4 lands 2 Dec 2026: three predictions are already filed",
    "a stream dot that goes hollow has missed its cadence",
    "the dark window is Sun below −18°, computed for the site in .env",
    "z ≥ 2.5 Quaia excess: not stars (DESI says 0.07 %). Still unexplained",
    "pre-registered tests are not swapped after the data arrive",
    "the Roche lobe here is solved from the potential, not drawn as a sphere",
    "press any key to skip the boot",
]


# ---------------------------------------------------------------------------------------------- animations
def warp(t: float, cols: int, rows: int, rng: random.Random, _state={}) -> Canvas:
    """Stars streaming outward from the centre; streak length grows with speed."""
    cv = Canvas(cols, rows)
    key = (cols, rows)
    if _state.get("key") != key:
        _state["key"] = key
        _state["stars"] = [(rng.uniform(0, 2 * math.pi), rng.uniform(0.02, 1.0), rng.uniform(0.3, 1.0)) for _ in range(160)]
    cx, cy = cv.w / 2, cv.h / 2
    R = math.hypot(cx, cy)
    speed = 0.25 + 1.6 * min(t / 2.0, 1.0) ** 2
    for ang, r0, br in _state["stars"]:
        r = ((r0 + speed * t * 0.35 * br) % 1.0) ** 2
        r1 = max(0.0, r - 0.04 * speed)
        x0, y0 = cx + math.cos(ang) * r1 * R, cy + math.sin(ang) * r1 * R * 0.9
        x1, y1 = cx + math.cos(ang) * r * R, cy + math.sin(ang) * r * R * 0.9
        cv.line(x0, y0, x1, y1, "bright" if r > 0.5 else "ink" if r > 0.15 else "dim")
    return cv


def roche(t: float, cols: int, rows: int, rng: random.Random) -> Canvas:
    """T CrB's geometry turning through a full orbit (model)."""
    from .wire import Binary
    b = Binary(q=0.69, incl_deg=61, phase=(t * 0.18) % 1.0)
    cv = b.draw(cols, rows)
    cv.put(1, rows - 1, "T CrB · Roche model · q 0.69 · i 61°", "dim")
    return cv


def dipole(t: float, cols: int, rows: int, rng: random.Random, _state={}) -> Canvas:
    """The sky filling with sources whose density carries a dipole; the direction arrives last."""
    cv = Canvas(cols, rows)
    if "pts" not in _state:
        r2 = random.Random(11)
        dl, db = math.radians(238.2), math.radians(28.8)
        d = (math.cos(db) * math.cos(dl), math.cos(db) * math.sin(dl), math.sin(db))
        pts = []
        while len(pts) < 2600:
            z = r2.uniform(-1, 1); ph = r2.uniform(0, 2 * math.pi)
            v = (math.sqrt(1 - z * z) * math.cos(ph), math.sqrt(1 - z * z) * math.sin(ph), z)
            if abs(z) < 0.17:                                     # the Galactic mask
                continue
            if r2.random() < 0.5 * (1 + 0.35 * (v[0] * d[0] + v[1] * d[1] + v[2] * d[2])):   # exaggerated x23
                pts.append((math.degrees(ph), math.degrees(math.asin(z))))
        _state["pts"] = pts
    sx, sy = cv.w / 4.2, cv.h / 2.2
    cx, cy = cv.w / 2, cv.h / 2
    for k in range(0, 361, 3):                                    # outline
        for lon in (-180, 180):
            x, y = mollweide(lon if lon < 180 else 179.999, -90 + k / 2)
            cv.dot(cx + x * sx, cy - y * sy, "dim")
    n = int(len(_state["pts"]) * min(1.0, t / 2.2))
    for lon, lat in _state["pts"][:n]:
        x, y = mollweide(lon, lat)
        cv.dot(cx + x * sx, cy - y * sy, "ink")
    if t > 2.4:
        x, y = mollweide(238.2, 28.8)
        X, Y = cx + x * sx, cy - y * sy
        for dx in range(-3, 4):
            cv.dot(X + dx, Y, "accent"); cv.dot(X, Y + dx, "accent")
        cv.put(int(X / 2) + 3, int(Y / 4), "dipole", "accent")
    cv.put(1, rows - 1, "number-count dipole · amplitude exaggerated for the eye", "dim")
    return cv


def lyman(t: float, cols: int, rows: int, rng: random.Random) -> Canvas:
    """A schematic quasar spectrum redshifting: Lyα emission with the forest growing blueward of it."""
    cv = Canvas(cols, rows)
    z = 0.5 + 3.0 * min(t / 3.0, 1.0)
    lo, hi = 3500.0, 9500.0
    r3 = random.Random(5)
    forest = sorted(r3.uniform(912, 1215.67) for _ in range(90))
    pts = []
    for i in range(cv.w):
        lam = lo + (hi - lo) * i / (cv.w - 1)
        rest = lam / (1 + z)
        f = 0.55 * (rest / 1500) ** -0.6
        for line, amp, w in ((1215.67, 1.6, 18), (1549, 0.55, 22), (1909, 0.3, 25), (2798, 0.25, 30)):
            f += amp * math.exp(-0.5 * ((rest - line) / w) ** 2)
        if rest < 1215.67:
            for c in forest:
                f *= 1 - 0.8 * math.exp(-0.5 * ((rest - c) / 0.9) ** 2)
        if rest < 912:
            f *= 0.05
        pts.append(f)
    m = max(pts) or 1
    prev = None
    for i, f in enumerate(pts):
        y = cv.h - 2 - (f / m) * (cv.h - 6)
        if prev is not None:
            cv.line(i - 1, prev, i, y, "ink")
        prev = y
    lya = 1215.67 * (1 + z)
    if lo < lya < hi:
        X = (lya - lo) / (hi - lo) * (cv.w - 1)
        cv.line(X, 0, X, cv.h - 1, "accent", dash=1)
        cv.put(min(int(X / 2) + 1, cols - 9), 0, "Lyα", "accent")
    cv.put(1, rows - 1, f"schematic quasar · z = {z:.2f}", "dim")
    return cv


def lightcurve(t: float, cols: int, rows: int, rng: random.Random, _state={}) -> Canvas:
    """T CrB's measured V light curve (site data) drawing in, left to right."""
    cv = Canvas(cols, rows)
    if "v" not in _state:
        p = ROOT / "site" / "src" / "data" / "tcrb.json"
        try:
            d = json.loads(p.read_text(encoding="utf-8"))["V"]
            k = [x for x in d if x != "t"][0]
            _state["v"] = list(zip(d["t"], d[k]))
        except Exception:  # noqa: BLE001
            _state["v"] = []
    v = _state["v"]
    if not v:
        return warp(t, cols, rows, rng)
    t0, t1 = v[0][0], v[-1][0]
    ms = [m for _, m in v]; m0, m1 = min(ms), max(ms)
    n = int(len(v) * min(1.0, t / 2.6))
    for tt, m in v[:n]:
        cv.dot((tt - t0) / (t1 - t0) * (cv.w - 1), 2 + (m - m0) / (m1 - m0 or 1) * (cv.h - 8), "ink")
    if n:
        tt, m = v[n - 1]
        cv.put(cols - 18, 0, f"{tt:7.2f}  V {m:5.2f}", "accent")
    cv.put(1, rows - 1, f"T CrB · V · {t0:.0f}–{t1:.1f} · measured (AAVSO/ANS)", "dim")
    return cv


VARIANTS: Dict[str, Callable] = {"warp": warp, "roche": roche, "dipole": dipole, "lyman": lyman, "lightcurve": lightcurve}


def pick(rng: random.Random, fixed: str = "random") -> str:
    return fixed if fixed in VARIANTS else rng.choice(list(VARIANTS))


# ---------------------------------------------------------------------------------------------- boot crawl
def _run(args, timeout=4) -> str:
    if REPO is None and args and args[0] == "git":
        return ""
    try:
        return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def _size(p: Path) -> str:
    try:
        b = p.stat().st_size
    except OSError:
        return ""
    for unit in ("B", "kB", "MB", "GB"):
        if b < 1024:
            return f"{b:.0f} {unit}"
        b /= 1024
    return f"{b:.1f} TB"


def checks() -> List[Callable[[], Tuple[str, str, bool]]]:
    """Each check returns (label, value, ok). Run in a worker; the splash prints them as they land."""
    def py():
        import textual
        return "runtime", f"python {platform.python_version()} · textual {textual.__version__}", True

    def git():
        c = _run(["git", "log", "-1", "--format=%h %cs %s"])
        return "repo", (c[:60] + "…") if len(c) > 60 else c or "—", bool(c)

    def ledger():
        from . import model
        r = model.repo()
        led = r["ledger"]
        return "ledger", f"{led.get('sound', 0)} sound · {led.get('planned', 0)} planned · {led.get('needs rerun', 0)} rerun · " \
                         f"{r['notes']} notes · {r['watch']} watch", True

    def streams():
        from . import model
        s = model.streams()
        fresh = sum(x["fresh"] for x in s)
        return "streams", f"{fresh}/{len(s)} fresh", fresh > 0

    def alerts():
        from . import model
        a = model.alerts()
        return "alerts", f"{a['n']} this week · {a['act']} to act on", True

    def keys():
        from . import model
        k = model.keys()
        return "keys", " ".join(f"{n}{'✓' if v else '·'}" for n, v in k.items()), all(k.values())

    def targets():
        p = ROOT / "data" / "rn" / "targets.csv"
        if not p.exists():
            return "targets", "—", False
        n = sum(1 for _ in open(p, encoding="utf-8")) - 1
        return "targets", f"{n} accreting white dwarfs on file", True

    def desi():
        p = ROOT / "data" / "dipole" / "desi_dr1_star_qso.npz"
        return "caches", f"DESI DR1 {_size(p)}" if p.exists() else "DESI DR1 not cached", p.exists()

    def gpu():
        if not shutil.which("nvidia-smi"):
            return "gpu", "none", False
        o = _run(["nvidia-smi", "--query-gpu=name,memory.total,temperature.gpu", "--format=csv,noheader"])
        parts = [x.strip() for x in o.split(",")]
        if len(parts) == 3:
            return "gpu", f"{parts[0].replace('NVIDIA GeForce ', '')} · {parts[1]} · {parts[2]} °C", True
        return "gpu", o or "—", bool(o)

    def sky():
        from . import sky as S
        s = S.now()
        if not s.get("site"):
            return "sky", "no site yet (settings → site)", False
        return "sky", f"LST {s['lst']} · sun {s['sun_alt']:+.0f}° {s['twilight']} · moon {s['moon_glyph']} {s['moon_illum']*100:.0f}%", True

    def nxt():
        from . import model
        c = model.calendar()
        n = c.get("next")
        if not n:
            return "next", "—", False
        t = n["title"] if len(n["title"]) <= 46 else n["title"][:45] + "…"
        return "next", f"{t} · T−{n['days_to_start']}d", True

    if REPO is None:                                  # installed: only what an installed deck can know
        return [py, ledger, targets, gpu, sky, nxt]
    return [py, git, ledger, targets, streams, alerts, keys, desi, gpu, sky, nxt]


def crawl() -> List[Tuple[str, str, bool]]:
    out = []
    for c in checks():
        try:
            out.append(c())
        except Exception as e:  # noqa: BLE001
            out.append((c.__name__, f"— {type(e).__name__}", False))
    return out
