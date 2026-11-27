"""T CrB with Gaia DR4 (2 Dec 2026): spectroscopic orbit from epoch RVs, orbital photometry through the 2015
super-active onset, and the hot component's colour history. Run after gaia_release_pull.py.

PRE-REGISTERED (written 2026-11-27, before DR4 exists; commit hash dates it):
  P1. Epoch-RV orbit at fixed P = 227.5528 d (Munari+25): K_giant = 23.8 +- 1.5 km/s (fiducial 1.35 + 0.93 Msun,
      i = 61 deg gives 23.77; literature spectroscopic K ~ 23-24). |K - 23.8| > 3 sigma would mean the adopted
      masses/inclination are wrong.
  P2. The giant's inferior conjunction from the RVs and the ellipsoidal ephemeris used for the calendar test
      (deeper photometric minimum, JD 2461061.17 + n * 227.6) agree to within 0.05 in phase, modulo 0.5.
      A larger offset means the photometric minimum is shifted by the hot spot / irradiation, not geometry.
  P3. Free-period RV scan: best period within 227.46-227.61 d (the spread of published values).
  P4. G-band orbital modulation over 2014.6-2020.0, detrended with a free spline: second-harmonic semi-amplitude
      in [0.05, 0.20] mag (ellipsoidal from a Roche-filling M3 III at i ~ 60 deg).
  NOTE (same day): P4 and P5 were then dry-run on the DR3 epoch photometry (2014.6-2017.4), which already holds the
  whole P5 window: G a2 = 0.105, BP-RP slope -0.32 +- 0.03 mag/yr. So P4/P5 are NOT blind for DR4; they are DR3
  results that DR4 extends to 2020. P1-P3 (epoch RVs, new in DR4) remain the blind predictions.
  P5. BP-RP gets bluer through 2015 (super-active onset, hot-component flux rising): slope of BP-RP vs time over
      2015.0-2016.5 < 0 at > 3 sigma after removing the orbital term.

    python scripts/novae/tcrb_gaia_dr4.py [--rel gaiadr4]
Output: docs/results/tcrb_gaia_dr4.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from astropy.table import Table

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from celestrium.novae import orbit, tcrb  # noqa: E402

P_FIX = 227.5528
T_MIN_PHOT = 2461061.17
P_PHOT = 227.6
OUT = ROOT / "docs" / "results" / "tcrb_gaia_dr4.json"


def _col(t: Table, *keys):
    """First column whose name contains all keys (case-insensitive)."""
    for c in t.colnames:
        lc = c.lower()
        if all(k in lc for k in keys):
            return c
    return None


def rv_part(path: Path):
    t = Table.read(path)
    ct, cv, ce = _col(t, "time"), _col(t, "radial_velocity"), _col(t, "radial_velocity", "error")
    if ce == cv:
        ce = next((c for c in t.colnames if "radial_velocity" in c.lower() and "err" in c.lower()), None)
    if not (ct and cv and ce):
        sys.exit(f"stop: RV columns not recognised in {path.name}: {t.colnames}")
    tt = np.asarray(t[ct], float); vv = np.asarray(t[cv], float); ee = np.asarray(t[ce], float)
    ok = np.isfinite(tt) & np.isfinite(vv) & np.isfinite(ee) & (ee > 0)
    tt, vv, ee = tt[ok], vv[ok], ee[ok]
    if tt.max() < 2.4e6:            # Gaia times are BJD - 2455197.5 (TCB)
        tt = tt + 2455197.5
    fit = orbit.circular_orbit(tt, vv, ee, P_FIX)
    scan = orbit.period_scan(tt, vv, ee, np.linspace(200.0, 260.0, 6001))
    # phase offset between RV conjunction and the photometric deeper minimum, modulo half a period
    d = ((fit["T_conj_giant"] - T_MIN_PHOT) / P_PHOT) % 0.5
    d = min(d, 0.5 - d)
    fit.update({"p_scan_best": scan["p_best"], "mass_function": orbit.mass_function(P_FIX, fit["K"]),
                "phase_offset_vs_phot_min_mod_half": float(d),
                "checks": {"P1_K_within_3sigma_of_23.8": abs(fit["K"] - 23.8) < 3 * max(fit["K_err"], 1e-9),
                           "P2_phase_offset_lt_0.05": d < 0.05,
                           "P3_period_in_published_range": 227.46 <= scan["p_best"] <= 227.61}})
    return fit


def phot_part(path: Path):
    g = tcrb.load_gaia_epoch(path)
    out = {}
    for band, d in g.items():
        t, m, e = d["jd"], d["mag"], d["err"]
        f = tcrb.fit_ephemeris(t, m, e, np.array([P_FIX]), knot_spacing_d=150.0)
        a2 = float(np.hypot(f["harm"][2], f["harm"][3]))
        out[band] = {"n": int(len(t)), "a1": float(np.hypot(f["harm"][0], f["harm"][1])), "a2": a2,
                     "chi2_dof": float(np.sum((f["resid"] / e) ** 2) / f["dof"])}
    if "G" in out:
        out["checks"] = {"P4_G_a2_in_0.05_0.20": 0.05 <= out["G"]["a2"] <= 0.20}
    if "BP" in g and "RP" in g:
        tb, mb = g["BP"]["jd"], g["BP"]["mag"]
        tr, mr = g["RP"]["jd"], g["RP"]["mag"]
        mr_i = np.interp(tb, tr, mr)
        col = mb - mr_i
        yr = tcrb.jd_to_year(tb)
        sel = (yr >= 2015.0) & (yr <= 2016.5)
        if sel.sum() > 5:
            ph = 2 * np.pi * (tb[sel] - T_MIN_PHOT) / P_PHOT
            X = np.column_stack([np.ones(sel.sum()), yr[sel] - 2015.75, np.cos(ph), np.sin(ph), np.cos(2 * ph), np.sin(2 * ph)])
            beta, res, *_ = np.linalg.lstsq(X, col[sel], rcond=None)
            r = col[sel] - X @ beta
            s2 = float(r @ r / max(sel.sum() - X.shape[1], 1))
            cov = s2 * np.linalg.inv(X.T @ X)
            slope, se = float(beta[1]), float(np.sqrt(cov[1, 1]))
            out["bp_rp_slope_2015_2016_5"] = {"slope_mag_per_yr": slope, "err": se, "n": int(sel.sum())}
            out.setdefault("checks", {})["P5_bluer_gt_3sigma"] = slope < -3 * se
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rel", default="gaiadr4")
    ap.add_argument("--epoch", help="override epoch-photometry file (e.g. data/tcrb/gaia_dr3_epoch.ecsv)")
    a = ap.parse_args()
    d = ROOT / "data" / "gaia" / a.rel
    res = {"release": a.rel, "script": "scripts/novae/tcrb_gaia_dr4.py", "preregistered": "2026-11-27"}
    rv = next(iter(sorted(d.glob("tcrb_*rv*.ecsv"))), None) if d.exists() else None
    ep = Path(a.epoch) if a.epoch else (d / "tcrb_epoch.ecsv")
    if rv:
        res["rv_orbit"] = rv_part(rv)
    if ep.exists():
        res["photometry"] = phot_part(ep)
    if len(res) == 3:
        sys.exit(f"no inputs found under {d}; run gaia_release_pull.py first")
    if not a.epoch:
        OUT.write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
