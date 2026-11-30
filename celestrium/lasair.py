"""Lasair (Rubin/LSST alert broker) -> alert Items for the celestrium digest.

Two queries per run through the Lasair-LSST SQL API (token: LASAIR_TOKEN in .env, from lasair.lsst.ac.uk):
  targets  Rubin objects with a detection in the last `days` days within 2 arcsec of any programme target (the
           Galactic novae and symbiotics of data/rn/targets.csv, or the built-in recurrent-nova list), queried as
           RA/Dec boxes in batches, so no hand-made Lasair watchlist is needed. Listed at base 3; ACT (base 6) if the
           latest difference flux is brighter than 16.5 mag, i.e. an eruption-sized change.
  galactic New objects (first detection in the last `days` days) at |b| < 20 deg, brighter than 18.5 mag in the latest
           difference flux, with >= 2 detections: Galactic nova / outburst candidates. Base 2; ACT if brighter than
           16.5 mag.
Rubin saturates near 16-17 mag, so very bright targets (T CrB at quiescence) are not measurable here.
"""
from __future__ import annotations

import math
import os
import time
from typing import Dict, List

from .gcn import targets, _load_env

API = "https://lasair.lsst.ac.uk/api"
MJD_UNIX0 = 40587.0


def _mag(njy):
    return 31.4 - 2.5 * math.log10(njy) if njy and njy > 0 else None


def _post(path: str, data: Dict, timeout=90):
    import requests
    r = requests.post(API + path, data=data, timeout=timeout,
                      headers={"Authorization": f"Token {os.environ['LASAIR_TOKEN']}", "Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def available() -> bool:
    _load_env()
    return bool(os.environ.get("LASAIR_TOKEN"))


def _item(o: Dict, kind: str, label: str = ""):
    from .alerts import Item
    flux = o.get("latest_psfFlux")
    m = _mag(abs(flux)) if flux else None
    sign = "brightened" if (flux or 0) > 0 else "faded"
    last = o.get("lastDiaSourceMjdTai") or 0
    bright = flux is not None and flux > 0 and m is not None and m < 16.5
    base = (6 if bright else 3) if kind == "targets" else (6 if bright else 2)
    oid = o.get("diaObjectId")
    what = f"{label}: Rubin {sign}" if label else f"New Galactic transient (b = {o.get('glat', 0):+.1f})"
    title = (f"{what}, difference flux {m:.1f} mag" if m else what) + f", {o.get('nDiaSources')} detections" + \
        (" — eruption-sized change" if bright else "")
    return Item(f"lasair:{kind}", title, f"https://lasair.lsst.ac.uk/objects/{oid}/#{last:.2f}",
                time.strftime("%Y-%m-%d", time.gmtime((last - MJD_UNIX0) * 86400)) if last else "",
                f"ra={o.get('ra'):.5f} dec={o.get('decl'):.5f} tns={o.get('tns_name')}", 0, {"P2 novae": [label or "Galactic transient"]}, base, False)


def fetch(src: Dict, days: float = 8, batch: int = 40) -> list:
    _load_env()
    mode = src.get("mode", "targets")
    since = time.time() / 86400 + MJD_UNIX0 - days
    sel = "diaObjectId, ra, decl, glat, latest_psfFlux, nDiaSources, lastDiaSourceMjdTai, tns_name"
    items = []
    if mode == "galactic":
        cond = (f"firstDiaSourceMjdTai > {since:.3f} AND ABS(glat) < 20 AND latest_psfFlux > 145000 "
                f"AND nDiaSources >= 2")
        for o in _post("/query/", {"selected": sel, "tables": "objects", "conditions": cond, "limit": 200}):
            items.append(_item(o, "galactic"))
        return items
    tl = [t for t in targets() if t[2] < 35]                      # Rubin sky
    r = 2 / 3600
    for i in range(0, len(tl), batch):
        chunk = tl[i:i + batch]
        boxes = " OR ".join(
            f"(decl BETWEEN {d - r:.6f} AND {d + r:.6f} AND ra BETWEEN {a - r / max(math.cos(math.radians(d)), 0.05):.6f}"
            f" AND {a + r / max(math.cos(math.radians(d)), 0.05):.6f})" for _, a, d in chunk)
        cond = f"lastDiaSourceMjdTai > {since:.3f} AND ({boxes})"
        for o in _post("/query/", {"selected": sel, "tables": "objects", "conditions": cond, "limit": 500}):
            name = min(chunk, key=lambda t: (t[1] - o["ra"]) ** 2 + (t[2] - o["decl"]) ** 2)[0]
            items.append(_item(o, "targets", name))
    return items
