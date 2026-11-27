"""Euclid DR1-Foundation: real footprint from the MER tile list, then the sigma_D forecast on it.

Replaces the three-patch model footprint in celestrium/dipole/forecast.py with the footprint ESA
actually released on 2026-11-12. Pulls the VIS MER mosaic tiles from the Euclid archive
(dr1.mosaic_product), treats each tile as its 30'x30' core (0.25 deg2; the 1' overlap margins
are excluded so neighbouring tiles do not double count), bins the coverage into HEALPix, and reruns
the shot-noise Fisher and quadrupole-leakage calculation on the real mask with the same
parameters as the pre-release forecast.

Caveat: this forecast still uses the l=2-only leakage model from forecast.py. A real error bar needs
mocks with the full C_l on this mask (P1 rerun queue item 1). This run only answers whether the
footprint changes the gate verdict.

    python scripts/dipole/euclid_dr1f_footprint_forecast.py [--refresh]
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
from astropy.coordinates import SkyCoord
from astropy.table import Table
import astropy.units as u
from astropy_healpix import HEALPix

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT))
from celestrium.dipole import forecast as fc  # noqa: E402

DATA = ROOT / "data" / "euclid"
TILES = DATA / "dr1f_vis_tiles.ecsv"
OUT = ROOT / "docs" / "results" / "euclid_dr1f_footprint_forecast.json"
TAP = "https://eas.esac.esa.int/tap-server/tap"
CORE_DEG2 = 0.25  # 30' x 30' MER tile core
ADQL = ("SELECT tile_index, ra, dec, category, release_name "
        "FROM dr1.mosaic_product WHERE filter_name='VIS'")


def pull_tiles(refresh: bool) -> Table:
    if TILES.exists() and not refresh:
        return Table.read(TILES)
    import pyvo
    t = pyvo.dal.TAPService(TAP).run_async(ADQL).to_table()
    for c in t.colnames:  # variable-length strings -> plain str for ECSV
        if t[c].dtype.kind == "O":
            t[c] = [str(v) for v in t[c]]
    DATA.mkdir(parents=True, exist_ok=True)
    t.meta.update({"source": TAP, "adql": ADQL, "pulled": date.today().isoformat()})
    t.write(TILES, overwrite=True)
    return t


def coverage_mask(ra, dec, nside: int):
    """ICRS HEALPix (ring) coverage fraction and >=50% mask, matching forecast.py's frame."""
    hp = HEALPix(nside=nside, order="ring")
    pix = hp.lonlat_to_healpix(ra * u.deg, dec * u.deg)
    frac = np.bincount(pix, minlength=hp.npix) * CORE_DEG2 / hp.pixel_area.to_value(u.deg**2)
    return frac, frac >= 0.5


def run(mask, nside, area_deg2, density, c2=5e-5, d_anom=0.012, d_kin=0.0047):
    n_src = density * 3600.0 * area_deg2
    _, s_shot, cond = fc.compute_dipole_fisher(mask, n_src, nside=nside)
    _, s_leak = fc.compute_harmonic_leakage(mask, nside=nside, c2_clustering=c2)
    s_tot = math.hypot(s_shot, s_leak)
    snr = abs(d_anom - d_kin) / s_tot
    return {"density_arcmin2": density, "n_sources": n_src, "sigma_shot": s_shot,
            "sigma_leak": s_leak, "sigma_total": s_tot, "snr": snr,
            "verdict": "MEASUREMENT" if snr >= 3 else "DRESS REHEARSAL",
            "condition_number": cond}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()

    t = pull_tiles(a.refresh)
    _, first = np.unique(np.asarray(t["tile_index"]), return_index=True)
    t = t[first]
    ra, dec = np.asarray(t["ra"], float), np.asarray(t["dec"], float)
    area = len(t) * CORE_DEG2
    gal = SkyCoord(ra * u.deg, dec * u.deg).galactic
    cats = {str(k): int(v) for k, v in zip(*np.unique(np.asarray(t["category"]).astype(str), return_counts=True))}

    res = {"date": date.today().isoformat(), "script": "scripts/dipole/euclid_dr1f_footprint_forecast.py",
           "source": f"{TAP} dr1.mosaic_product (VIS)", "n_tiles": int(len(t)), "tile_categories": cats,
           "area_deg2_tile_cores": area, "f_sky": area / fc.TOTAL_SKY_DEG2,
           "abs_b_deg_percentiles_5_50_95": [float(x) for x in np.percentile(np.abs(gal.b.deg), [5, 50, 95])],
           "dec_range": [float(dec.min()), float(dec.max())],
           "caveat": "l=2-only leakage model (forecast.py), not mocks with the full C_l; gate check only.",
           "by_nside": {}}
    for nside in (32, 64):
        frac, mask = coverage_mask(ra, dec, nside)
        model_mask, _ = fc.build_dr1_footprint(nside=nside, area_deg2=area)
        res["by_nside"][str(nside)] = {
            "n_pix": int(mask.sum()), "mask_area_deg2": float(mask.sum() * HEALPix(nside=nside).pixel_area.to_value(u.deg**2)),
            "real": [run(mask, nside, area, d) for d in (30.0, 0.08)],
            "model_three_patch": [run(model_mask, nside, area, d) for d in (30.0, 0.08)],
        }
    OUT.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
