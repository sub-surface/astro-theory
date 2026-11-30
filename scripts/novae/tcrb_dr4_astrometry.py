"""Score pre-registered prediction P4 (docs/notes/gaia-dr4-preregistration.md): T CrB's DR4 epoch astrometry shows a
photocentre orbit at the spectroscopic period with semi-major axis 0.41-0.62 mas.

Refuted if: no periodic signal at 227.5 d above the noise, or alpha outside the band at > 3 sigma.
Operational reading, fixed here before the data (30 Nov 2026):
  * signal: nested F-test p < 1e-3 at P = 227.5528 d, AND the free period scan (60-1200 d, excluding 330-400 d
    where parallax and a yearly orbit are degenerate) peaks within 227.5 +- 10 d;
  * alpha: refuted if (alpha - 3 sd) > 0.62 or (alpha + 3 sd) < 0.41, sd from the Monte Carlo.
  * held if both pass; "no verdict" if the data are unusable (fewer than 30 transits, or no scan angles).

    python scripts/novae/tcrb_dr4_astrometry.py --dry-run          # synthetic validation, before the release
    python scripts/novae/tcrb_dr4_astrometry.py [--rel gaiadr4]   # after gaia_release_pull.py
Outputs: docs/results/tcrb_dr4_p4.json (real) or docs/results/tcrb_dr4_p4_dryrun.json (SYNTHETIC VALIDATION).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from celestrium.novae import astrometric_orbit as ao  # noqa: E402

P_SPEC = 227.5528
BAND = (0.41, 0.62)
PERIODS = np.exp(np.linspace(np.log(60), np.log(1200), 2500))
YEAR_ALIAS = (330, 400)


def _col(names, *alts):
    low = {c.lower(): c for c in names}
    for keys in alts:
        for lc, c in low.items():
            if all(k in lc for k in keys):
                return c
    return None


def load(path: Path):
    from astropy.table import Table
    t = Table.read(path)
    n = t.colnames
    ct = _col(n, ("obs_time",), ("transit_time",), ("time",), ("epoch",))
    cp = _col(n, ("scan", "angle"), ("scan_pos",), ("position_angle",), ("theta",), ("psi",))
    cf = _col(n, ("parallax_factor",), ("plx_factor",), ("parallax", "fact"))
    cw = _col(n, ("abscissa", "resid"), ("abscissa",), ("along_scan",), ("al_",))
    ce = _col(n, ("abscissa", "err"), ("abscissa", "unc"), ("al", "err"))
    cid = _col(n, ("transit_id",))
    if not all([ct, cp, cf, cw, ce]):
        sys.exit(f"stop: epoch-astrometry columns not recognised; got {n}. Map them in load() and rerun.")
    a = {k: np.asarray(t[c], float) for k, c in dict(t=ct, psi=cp, f=cf, w=cw, s=ce).items()}
    if np.nanmax(np.abs(a["psi"])) > 2 * np.pi + 0.1:
        a["psi"] = np.deg2rad(a["psi"])
    if np.nanmedian(np.abs(a["w"] - np.nanmedian(a["w"]))) > 1e3:
        sys.exit("stop: abscissae look like absolute positions or the wrong unit (median |dw| > 1 arcsec)")
    if a["t"].max() > 2.4e6:            # JD -> days
        a["t"] = a["t"] - 2.4e6
    ok = np.all([np.isfinite(v) for v in a.values()], axis=0) & (a["s"] > 0)
    a = {k: v[ok] for k, v in a.items()}
    if cid:                             # per-CCD rows: combine to one point per transit (weighted mean)
        ids = np.asarray(t[cid])[ok]
        out = {k: [] for k in a}
        for u in np.unique(ids):
            m = ids == u
            wt = 1 / a["s"][m] ** 2
            for k in ("t", "psi", "f", "w"):
                out[k].append(np.sum(a[k][m] * wt) / wt.sum())
            out["s"].append(1 / np.sqrt(wt.sum()))
        a = {k: np.array(v) for k, v in out.items()}
    return a, {"file": str(path.relative_to(ROOT)), "columns": dict(t=ct, psi=cp, f=cf, w=cw, s=ce, id=cid)}


def score(a) -> dict:
    if len(a["t"]) < 30:
        return {"verdict": "no verdict", "reason": f"only {len(a['t'])} transits"}
    r = ao.fit(a["t"], a["psi"], a["f"], a["w"], a["s"], P_SPEC)
    s = np.sqrt(a["s"] ** 2 + r.jitter_mas ** 2)
    d = ao.period_scan(a["t"], a["psi"], a["f"], a["w"], s, PERIODS)
    keep = (PERIODS < YEAR_ALIAS[0]) | (PERIODS > YEAR_ALIAS[1])
    peak = float(PERIODS[keep][np.argmax(d[keep])])
    signal = r.p_value < 1e-3 and abs(peak - 227.5) <= 10
    out_hi = r.alpha_mas - 3 * r.alpha_sd_mas > BAND[1]
    out_lo = r.alpha_mas + 3 * r.alpha_sd_mas < BAND[0]
    verdict = "held" if signal and not (out_hi or out_lo) else "refuted"
    why = []
    if not signal:
        why.append(f"no orbit signal (p = {r.p_value:.2g}, scan peak {peak:.1f} d)")
    if out_hi or out_lo:
        why.append(f"alpha {r.alpha_mas:.3f} +- {r.alpha_sd_mas:.3f} mas outside {BAND} at > 3 sigma")
    i_deg = float(np.degrees(np.arccos(np.clip(abs(r.cos_i), 0, 1))))
    return {"verdict": verdict, "reason": "; ".join(why) or "orbit detected at the spectroscopic period, alpha in band",
            "fit": r.as_dict(), "inclination_deg_from_cos_i": i_deg, "scan_peak_d": peak,
            "scan_top5_d": [float(x) for x in PERIODS[keep][np.argsort(d[keep])[-5:]][::-1]]}


def dry_run() -> dict:
    """SYNTHETIC VALIDATION: the scorer on Gaia-like sampling with the predicted signal, with no signal, and with
    one below the band, at the DR3-implied per-transit noise (0.10-0.30 mas) plus 0.1 mas giant jitter."""
    t, psi, f = ao.synthetic_scan()
    cases = {"predicted_0.5mas": 0.5, "no_orbit": 0.0, "low_0.15mas": 0.15, "high_1.0mas": 1.0}
    out = {}
    for name, alpha in cases.items():
        res = []
        for sig in (0.10, 0.20, 0.30):
            vs = []
            for seed in range(50):
                w, s = ao.inject(t, psi, f, alpha, P_SPEC, float(np.hypot(sig, 0.1)), seed=seed)
                vs.append(score({"t": t, "psi": psi, "f": f, "w": w, "s": np.full_like(w, sig)})["verdict"])
            res.append({"sigma_mas": sig, "held_fraction": vs.count("held") / len(vs)})
        out[name] = res
    return {"label": "SYNTHETIC VALIDATION (not a result)", "transits": len(t), "cases": out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rel", default="gaiadr4")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    stamp = datetime.now(timezone.utc).isoformat(timespec="minutes")
    if a.dry_run:
        res = {"run": stamp, "prediction": "P4", **dry_run()}
        p = ROOT / "docs" / "results" / "tcrb_dr4_p4_dryrun.json"
    else:
        f = ROOT / "data" / "gaia" / a.rel / "tcrb_epoch_astrometry.ecsv"
        if not f.exists():
            cands = sorted((ROOT / "data" / "gaia" / a.rel).glob("tcrb_*astrometry*.ecsv"))
            if not cands:
                sys.exit(f"no epoch astrometry for T CrB under data/gaia/{a.rel}; run gaia_release_pull.py first")
            f = cands[0]
        data, meta = load(f)
        res = {"run": stamp, "prediction": "P4", "release": a.rel, **meta, **score(data)}
        p = ROOT / "docs" / "results" / "tcrb_dr4_p4.json"
    p.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "fit"}, indent=1)[:3000])
    print("wrote", p.relative_to(ROOT))


if __name__ == "__main__":
    main()
