"""Euclid DR1-Foundation dipole error from mocks with the full C_l on the real mask (P1 rerun item 1).

Replaces the l=2-only leakage model in euclid_dr1f_footprint_forecast.py. The galaxy angular power spectrum is
computed with CCL (Planck-2018 LCDM, Eisenstein-Hu transfer + halofit, linear bias b(z) = 0.84 / D(z) as a Euclid-like photometric sample) for a
Smail n(z) with median z ~ 0.9, which suits I_E < 24.5. Gaussian full-sky overdensity mocks (healpy synfast,
l <= 3*nside - 1) are Poisson-sampled at the measured density (~16 per arcmin^2, dr1.mer_catalogue_wide_survey),
cut to the real DR1-F mask, and fitted with the same linear estimator as forecast.py (counts on [1, x, y, z]). The
spread of the fitted dipole across mocks is the error bar. A kinematic dipole injection checks for estimator bias.

    PYTHONIOENCODING=utf-8 PYTHONUTF8=1 modal run scripts/dipole/modal_dr1f_mocks.py
Output: docs/results/euclid_dr1f_mocks.json
"""
from __future__ import annotations

import json
from pathlib import Path

import modal

_P = Path(__file__).resolve().parents
ROOT = _P[2] if len(_P) > 2 else Path("/root")  # inside the Modal container the file sits at /root/
image = modal.Image.debian_slim(python_version="3.12").pip_install("numpy", "scipy", "healpy", "pyccl")
app = modal.App("celestrium-dr1f-mocks", image=image)
NSIDE = 64


@app.function(cpu=2.0, memory=4096, timeout=1800)
def cl_gal(nside: int, z_med: float = 0.9):
    import numpy as np
    import pyccl as ccl
    cosmo = ccl.Cosmology(Omega_c=0.2607, Omega_b=0.0490, h=0.6766, sigma8=0.8102, n_s=0.9665,
                          transfer_function="eisenstein_hu", matter_power_spectrum="halofit")
    z = np.linspace(0.01, 3.5, 400)
    z0 = z_med / 1.412  # Smail alpha=2, beta=1.5: median ~ 1.412 z0
    nz = z ** 2 * np.exp(-(z / z0) ** 1.5)
    bz = 0.84 / ccl.growth_factor(cosmo, 1.0 / (1.0 + z))
    tr = ccl.NumberCountsTracer(cosmo, has_rsd=False, dndz=(z, nz), bias=(z, bz))
    ell = np.arange(0, 3 * nside)
    cl = np.zeros(len(ell))
    cl[1:] = ccl.angular_cl(cosmo, tr, tr, ell[1:])
    return cl.tolist()


@app.function(cpu=1.0, memory=2048, timeout=3600)
def mocks(cl, mask, nbar_pix, n, seed, d_inj=0.0, inj_dir=(0.0, 0.0, 1.0)):
    import numpy as np
    import healpy as hp
    cl = np.asarray(cl); mask = np.asarray(mask, bool)
    nside = hp.npix2nside(len(mask))
    x, y, z = hp.pix2vec(nside, np.arange(len(mask)))
    X = np.column_stack([np.ones(mask.sum()), x[mask], y[mask], z[mask]])
    XtXi = np.linalg.inv(X.T @ X)
    dip = d_inj * (inj_dir[0] * x + inj_dir[1] * y + inj_dir[2] * z)
    rng = np.random.default_rng(seed)
    np.random.seed(seed)
    out = []
    for _ in range(n):
        delta = hp.synfast(cl, nside, lmax=3 * nside - 1, new=True)
        lam = nbar_pix * np.clip(1.0 + delta + dip, 0.0, None)
        cnt = rng.poisson(lam)[mask].astype(float)
        beta = XtXi @ (X.T @ cnt)
        out.append((beta[1:] / beta[0]).tolist())
    return out


@app.local_entrypoint()
def main(n_mocks: int = 2000, per: int = 100):
    import sys
    import numpy as np
    sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts" / "dipole"))
    import euclid_dr1f_footprint_forecast as F
    from astropy.table import Table
    from astropy_healpix import HEALPix
    import astropy.units as u
    t = Table.read(F.TILES)
    _, i = np.unique(np.asarray(t["tile_index"]), return_index=True)
    t = t[i]
    # healpy uses RING ordering with theta = colatitude: same as astropy_healpix order="ring" on (lon, lat)
    _, mask = F.coverage_mask(np.asarray(t["ra"], float), np.asarray(t["dec"], float), NSIDE)
    density = 15.95  # per arcmin^2, measured (euclid_dr1f_footprint_forecast.json measured_density_check)
    pix_arcmin2 = HEALPix(nside=NSIDE).pixel_area.to_value(u.arcmin ** 2)
    nbar = density * pix_arcmin2
    cl = cl_gal.remote(NSIDE)
    k = n_mocks // per
    null = [d for part in mocks.starmap([(cl, mask.tolist(), nbar, per, 100 + j) for j in range(k)]) for d in part]
    inj_dir = (0.0, 0.0, 1.0)
    inj = [d for part in mocks.starmap([(cl, mask.tolist(), nbar, per, 900 + j, 0.012, inj_dir) for j in range(5)]) for d in part]
    null = np.asarray(null); inj = np.asarray(inj)
    sd = null.std(axis=0)
    sigma_D = float(np.sqrt((sd ** 2).sum() / 3))
    amp = np.linalg.norm(null, axis=1)
    res = {"date": "2026-11-27", "script": "scripts/dipole/modal_dr1f_mocks.py", "nside": NSIDE, "n_mocks": int(len(null)),
           "density_per_arcmin2": density, "mask_pixels": int(mask.sum()),
           "cl_model": "CCL Planck18, Smail n(z) z_med 0.9, b(z)=0.84/D(z), Gaussian field, l<=191",
           "cl_l2": cl[2], "cl_l10": cl[10], "cl_l50": cl[50],
           "sigma_per_component": sd.tolist(), "sigma_D": sigma_D,
           "null_amplitude_percentiles_50_95_99": [float(x) for x in np.percentile(amp, [50, 95, 99])],
           "snr_anom_vs_kin": (0.012 - 0.0047) / sigma_D,
           "injection": {"d_inj": 0.012, "dir_icrs_xyz": inj_dir, "mean_recovered": inj.mean(axis=0).tolist(),
                         "n": int(len(inj)), "bias_z": float(inj[:, 2].mean() - 0.012),
                         "bias_z_err": float(inj[:, 2].std() / np.sqrt(len(inj)))},
           "verdict": "MEASUREMENT" if (0.012 - 0.0047) / sigma_D >= 3 else "DRESS REHEARSAL"}
    (ROOT / "docs" / "results" / "euclid_dr1f_mocks.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
