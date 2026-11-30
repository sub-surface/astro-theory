"""EXP-2026-05 step 1: eRASS1 point-source surface density against Galactic latitude (raw counts, no counterparts).

The eRASS1 Main catalogue (Merloni et al. 2024, v1.2) is 0.2-2.3 keV, so Galactic gas absorbs it in the plane. This
measures how much before any matching: counts of point sources (EXT = 0, DET_LIKE_0 > 6) per deg^2 in |b| bins of the
German half-sky (l > 180 deg), with Poisson errors and with the median exposure per bin so that a scan-pattern
difference is not mistaken for absorption. Streams the 1 GB FITS with memmap (CLAUDE.md 3D).

    python scripts/dipole/zoa_erass1_counts.py [path/to/eRASS1_Main.v1.2.fits]
Download: https://erosita.mpe.mpg.de/dr1/AllSkySurveyData_dr1/Catalogues_dr1/MerloniA_DR1/eRASS1_Main.v1.2.fits.tar.gz
Output: docs/results/p1_zoa_erass1_counts.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from astropy.io import fits

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "data" / "dipole" / "zoa" / "download-20261130" / "eRASS1_Main.v1.2.fits"
BINS = [(0, 5), (5, 10), (10, 15), (15, 20), (20, 30), (30, 40), (40, 60), (60, 90)]


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    with fits.open(path, memmap=True) as h:
        d = h[1].data
        b = np.asarray(d["BII"], float)
        pt = (np.asarray(d["EXT"]) == 0) & (np.asarray(d["DET_LIKE_0"]) > 6)
        pe = np.asarray(d["POS_ERR"], float)
        ex = np.asarray(d["ML_EXP_1"], float)
        ra_raw_n = len(d)
    rows = []
    hi_ref = None
    for lo, hi in BINS:
        m = pt & (np.abs(b) >= lo) & (np.abs(b) < hi)
        area = 2 * 180 * np.degrees(np.sin(np.radians(hi)) - np.sin(np.radians(lo)))   # both hemispheres, l 180-360
        n = int(m.sum())
        rows.append({"abs_b": [lo, hi], "n": n, "area_deg2": round(float(area), 1),
                     "per_deg2": round(n / area, 2), "per_deg2_err": round(np.sqrt(n) / area, 2),
                     "median_pos_err_arcsec": round(float(np.median(pe[m])), 2),
                     "median_exposure_s": round(float(np.median(ex[m])), 1)})
        if (lo, hi) == (40, 60):
            hi_ref = n / area
    for r in rows:
        r["ratio_to_40_60"] = round(r["per_deg2"] / hi_ref, 3)
    out = {"experiment": "EXP-2026-05 step 1 (raw X-ray counts; no counterparts, no star veto)",
           "catalogue": "eRASS1 Main v1.2 (Merloni+2024), 0.2-2.3 keV", "n_rows": ra_raw_n,
           "selection": "EXT == 0 and DET_LIKE_0 > 6", "n_selected": int(pt.sum()), "bins": rows,
           "caveat": "Area assumes full coverage of l = 180-360 deg; eRASS1 exposure varies with ecliptic latitude, "
                     "so the median exposure per bin is reported to show whether the trend is absorption or scan."}
    p = ROOT / "docs" / "results" / "p1_zoa_erass1_counts.json"
    p.write_text(json.dumps(out, indent=1))
    for r in rows:
        print(f"|b| {r['abs_b'][0]:2d}-{r['abs_b'][1]:2d}: {r['per_deg2']:6.2f} +- {r['per_deg2_err']:.2f} /deg2"
              f"  ratio {r['ratio_to_40_60']:.3f}  exp {r['median_exposure_s']:6.1f} s")
    print("wrote", p.relative_to(ROOT))


if __name__ == "__main__":
    main()
