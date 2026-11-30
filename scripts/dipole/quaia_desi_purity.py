"""Is Quaia's z >= 2.5 dipole excess stellar contamination? Measure purity against DESI DR1 spectra.

Pulls every DESI DR1 primary spectrum with ZWARN = 0 classified STAR or QSO (Astro Data Lab TAP, 5-degree RA strips
in parallel), matches Quaia G < 20 at 1 arcsec, and reports per Quaia-redshift bin and per |b| band:
  f_star  fraction spectroscopically STAR
  f_cat   fraction QSO with |z_quaia - z_desi| / (1 + z_desi) > 0.2 (catastrophic redshift)
with Wilson 95 % intervals.

Selection caveat: DESI observes a non-random subset of Quaia. QSO targets are colour-selected (Legacy Surveys), which
under-observes stellar interlopers; the MWS bright programme observes stars with 16 < r < 19 regardless of colour,
so the G < 19 subset is the less biased estimate. Both are reported, with the DESI-observed fraction per bin.

    python scripts/dipole/quaia_desi_purity.py [--refresh]
Output: docs/results/p1_quaia_desi_purity.json; cache data/dipole/desi_dr1_star_qso.npz
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import astropy.units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "dipole" / "desi_dr1_star_qso.npz"
QUAIA = ROOT / "Archive" / "2026-06-G-dipole" / "data" / "quaia" / "quaia_G20.5.fits"
OUT = ROOT / "docs" / "results" / "p1_quaia_desi_purity.json"
ZB = [(0.0, 1.0), (1.0, 1.5), (1.5, 2.0), (2.0, 2.5), (2.5, 4.5)]
TAP = "https://datalab.noirlab.edu/tap"


STRIPS = CACHE.parent / "desi_dr1_strips"
STEP = 2.5


def _strip(ra0):
    """One RA strip, cached to disk so a failed run resumes where it stopped."""
    import time
    import pyvo
    f = STRIPS / f"ra{ra0:06.2f}.npz"
    if f.exists():
        d = np.load(f); return d["ra"], d["dec"], d["z"], d["star"]
    s = pyvo.dal.TAPService(TAP)
    q = ("SELECT mean_fiber_ra, mean_fiber_dec, z, spectype FROM desi_dr1.zpix WHERE zcat_primary='t' AND zwarn=0 "
         f"AND spectype IN ('STAR','QSO') AND mean_fiber_ra >= {ra0} AND mean_fiber_ra < {ra0 + STEP}")
    err = None
    for attempt in range(6):
        try:
            t = s.run_sync(q, maxrec=5_000_000).to_table()
            out = (np.asarray(t["mean_fiber_ra"], float), np.asarray(t["mean_fiber_dec"], float),
                   np.asarray(t["z"], float), np.asarray(t["spectype"]).astype("U4") == "STAR")
            np.savez_compressed(f, ra=out[0], dec=out[1], z=out[2], star=out[3])
            return out
        except Exception as e:                       # transient TAP failures (502, timeouts)
            err = e; time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"strip {ra0}: {err}")


def pull():
    STRIPS.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as ex:
        parts = list(ex.map(_strip, np.arange(0, 360, STEP)))
    ra, dec, z, star = (np.concatenate([p[i] for p in parts]) for i in range(4))
    np.savez_compressed(CACHE, ra=ra, dec=dec, z=z, star=star)
    return ra, dec, z, star


def wilson(k, n):
    if n == 0:
        return [None, None, None]
    p = k / n; zz = 1.96; den = 1 + zz**2 / n
    c = (p + zz**2 / (2 * n)) / den; h = zz * np.sqrt(p * (1 - p) / n + zz**2 / (4 * n**2)) / den
    return [p, max(0.0, c - h), min(1.0, c + h)]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--refresh", action="store_true"); a = ap.parse_args()
    if CACHE.exists() and not a.refresh:
        d = np.load(CACHE); ra, dec, z, star = d["ra"], d["dec"], d["z"], d["star"]
    else:
        ra, dec, z, star = pull()
    print(f"DESI DR1 STAR+QSO spectra: {len(ra):,} ({star.sum():,} STAR)")
    qt = fits.open(QUAIA, memmap=True)[1].data
    g = np.asarray(qt["phot_g_mean_mag"], float)
    s = g < 20.0
    q_ra, q_dec, q_g, q_z = (np.asarray(qt[c], float)[s] for c in ("ra", "dec", "phot_g_mean_mag", "redshift_quaia"))
    cq = SkyCoord(q_ra * u.deg, q_dec * u.deg)
    q_b = np.abs(cq.galactic.b.deg)
    idx, sep, _ = cq.match_to_catalog_sky(SkyCoord(ra * u.deg, dec * u.deg))
    m = sep.arcsec < 1.0
    d_star = np.where(m, star[idx], False); d_z = np.where(m, z[idx], np.nan)
    cat = m & ~d_star & (np.abs(q_z - d_z) / (1 + d_z) > 0.2)
    res = {"n_quaia_g20": int(s.sum()), "n_matched": int(m.sum()), "bins": {}}
    for bname, bsel in [("b30_40", (q_b > 30) & (q_b <= 40)), ("b40", q_b > 40), ("all_b30", q_b > 30)]:
        for gname, gsel in [("G<20", np.ones_like(m)), ("G<19", q_g < 19)]:
            for i, (z0, z1) in enumerate(ZB):
                sel = bsel & gsel & (q_z >= z0) & (q_z < z1)
                n_all = int(sel.sum()); mm = sel & m; n = int(mm.sum())
                rec = {"n_quaia": n_all, "n_desi": n, "f_observed": n / max(n_all, 1),
                       "f_star": wilson(int((mm & d_star).sum()), n), "f_catastrophic_z": wilson(int((mm & cat).sum()), n)}
                res["bins"][f"{bname}|{gname}|z{i}"] = rec
                if gname == "G<20" or i == 4:
                    fs = rec["f_star"]; fc = rec["f_catastrophic_z"]
                    print(f"{bname:7s} {gname:5s} z{i} [{z0},{z1}) N={n_all:7d} DESI={n:6d} "
                          f"star={fs[0] if fs[0] is None else round(100*fs[0],2)}% "
                          f"cat-z={fc[0] if fc[0] is None else round(100*fc[0],2)}%")
    res["caveat"] = __doc__.split("Selection caveat: ")[1].split("\n\n")[0].replace("\n", " ")
    OUT.write_text(json.dumps(res, indent=1)); print("wrote", OUT)


if __name__ == "__main__":
    main()
