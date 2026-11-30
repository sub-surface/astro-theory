"""Is the Gaia DR3 astrometric excess (RUWE) of the symbiotic recurrent novae their orbit?

For a binary with period P, total mass M and separation a = (M P^2)^(1/3) AU, the photocentre moves on an ellipse of
semi-major axis a_phot = a |B - beta| (B = companion mass fraction, beta = companion light fraction in G) and of
angular size alpha = a_phot * parallax. With random scan angles, the 1-D rms along scan is
alpha * sqrt((1 + cos^2 i) / 4) for a circular orbit, provided P is well inside the 34-month DR3 baseline and not
near 1 yr (parallax absorbs it) or longer than the baseline (proper motion absorbs it).

The excess the single-star fit leaves is estimated from RUWE as delta_theta = sigma_AL(G) sqrt(RUWE^2 - 1)
(Belokurov et al. 2020). sigma_AL for G < 13 is taken as 0.10-0.30 mas per transit: an assumption, carried as a band.
Red giants also have photocentre jitter from convection, which this does not model: the comparison is a consistency
test, not a measurement. The output is a pre-data prediction for the DR4 epoch astrometry (released 2 Dec 2026).

Writes docs/results/p2_rn_astrometric_wobble.json.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Gaia DR3 values pulled with `celestrium deck --agent` on 2026-11-30 (VizieR I/355; ESA archive offline pre-DR4)
SYSTEMS = {
    #            P (d)   M_WD  M_g   i (deg)        plx (mas)  e_plx   RUWE   G       beta range (hot-component light)
    "T CrB":    (227.57, 1.35, 0.93, (55, 67),      1.092, 0.0275, 1.639, 8.72,  (0.0, 0.2)),
    "RS Oph":   (453.6,  1.35, 0.68, (40, 60),      0.3732, 0.0228, 1.286, 10.43, (0.1, 0.3)),
}
SIGMA_AL = (0.10, 0.30)          # mas per transit, G < 13 (assumption band)
DR3_BASELINE_D = 1038


def predict(P, mwd, mg, irange, plx, beta):
    M = mwd + mg
    a = (M * (P / 365.25) ** 2) ** (1 / 3)
    B = mwd / M                   # the photocentre follows the giant; companion = WD + disc
    lo_hi = []
    for b in beta:
        aph = a * abs(B - b)
        for i in irange:
            f = math.sqrt((1 + math.cos(math.radians(i)) ** 2) / 4)
            lo_hi.append((aph * plx, aph * plx * f))
    alpha = [x for x, _ in lo_hi]; rms = [y for _, y in lo_hi]
    return {"a_AU": a, "B": B, "alpha_mas": [min(alpha), max(alpha)], "rms_along_scan_mas": [min(rms), max(rms)]}


def main():
    out = {"method": __doc__.strip().splitlines()[0], "sigma_AL_assumed_mas": SIGMA_AL, "systems": {}}
    for name, (P, mwd, mg, irange, plx, eplx, ruwe, G, beta) in SYSTEMS.items():
        p = predict(P, mwd, mg, irange, plx, beta)
        k = math.sqrt(max(ruwe ** 2 - 1, 0))
        obs = [SIGMA_AL[0] * k, SIGMA_AL[1] * k]
        lo = max(p["rms_along_scan_mas"][0], obs[0]); hi = min(p["rms_along_scan_mas"][1], obs[1])
        regime = ("inside baseline, away from 1 yr" if P < 0.8 * 365.25 or 1.25 * 365.25 < P < DR3_BASELINE_D
                  else "near 1 yr: partly absorbed by parallax" if P < 1.25 * 365.25 else "beyond baseline")
        out["systems"][name] = {
            "P_d": P, "masses": [mwd, mg], "incl_range_deg": irange, "parallax_mas": [plx, eplx], "ruwe": ruwe, "G": G,
            "beta_range": beta, **p, "excess_from_ruwe_mas": obs, "overlap": hi >= lo, "regime": regime,
            "dr4_prediction": f"orbital photocentre at P={P} d with semi-major axis {p['alpha_mas'][0]:.2f}-"
                              f"{p['alpha_mas'][1]:.2f} mas",
        }
    f = ROOT / "docs" / "results" / "p2_rn_astrometric_wobble.json"
    f.write_text(json.dumps(out, indent=1))
    for n, s in out["systems"].items():
        print(f"{n:7s} a={s['a_AU']:.3f} AU  alpha={s['alpha_mas'][0]:.2f}-{s['alpha_mas'][1]:.2f} mas  "
              f"pred rms={s['rms_along_scan_mas'][0]:.2f}-{s['rms_along_scan_mas'][1]:.2f}  "
              f"RUWE excess={s['excess_from_ruwe_mas'][0]:.2f}-{s['excess_from_ruwe_mas'][1]:.2f}  "
              f"overlap={s['overlap']}  [{s['regime']}]")
    print("->", f)


if __name__ == "__main__":
    main()
