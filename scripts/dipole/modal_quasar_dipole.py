"""P1 rerun item 1, step 2: CatWISE + Quaia number-count dipoles with clustering-aware errors (Modal).

For each sample (maps from quasar_dipole_maps.py):
  1. Estimator: Poisson linear model per unmasked pixel, mu_p = S_p * (a0 + a . n_p + sum_k c_k t_k,p), fitted by
     IRLS (identity link). The dipole vector is d = a / a0 (ICRS). S_p is the selection function (1 for CatWISE).
  2. Clustering template: CCL C_l (Planck 18, EH + halofit) for the sample's n(z) (CatWISE has no redshifts: it
     borrows the Quaia G < 20.5 n(z) shape, caveat) and quasar bias b(z) = 0.278((1+z)^2 - 6.565) + 2.393
     (Laurent+17). C_l starts at l = 1, so the intrinsic clustering dipole is in the mocks.
  3. Amplitude calibration on the data itself: the pseudo-C_l of the dipole-subtracted residual map over
     8 <= l <= 60 is compared with clustering+shot mocks and shot-only mocks run through the same pipeline;
     r = (C_data - C_shot) / (C_mock - C_shot) rescales the template (r = b_eff^2 / b_template^2).
  4. H0 mocks: Gaussian field with r * C_l + the kinematic dipole D_kin along the CMB direction, Poisson-sampled
     with S_p, masked, fitted with the same estimator. p-value of the observed amplitude = fraction of H0 mocks
     with |d| >= |d_obs|. Covariance of d from the mocks gives the excess-dipole significance.

    PYTHONIOENCODING=utf-8 PYTHONUTF8=1 modal run scripts/dipole/modal_quasar_dipole.py
Output: docs/results/p1_quasar_dipole_rerun.json
"""
from __future__ import annotations

import json
from pathlib import Path

import modal

_P = Path(__file__).resolve().parents
ROOT = _P[2] if len(_P) > 2 else Path("/root")
image = modal.Image.debian_slim(python_version="3.12").pip_install("numpy", "scipy", "healpy", "pyccl")
app = modal.App("celestrium-quasar-dipole", image=image)
NSIDE = 64
CMB_ICRS = None  # filled locally (unit vector of l=264.021, b=48.253 in ICRS)


def _design(nside, mask, tmpls):
    import numpy as np
    import healpy as hp
    x, y, z = hp.pix2vec(nside, np.arange(12 * nside * nside))
    cols = [np.ones(mask.sum()), x[mask], y[mask], z[mask]] + [t[mask] for t in tmpls]
    return np.column_stack(cols)


def _fit(cnt, sel, X, iters=12):
    """IRLS for mu = S * (X theta). Returns theta and d = theta[1:4]/theta[0]."""
    import numpy as np
    w = np.ones(len(cnt))
    theta = np.linalg.lstsq(X * sel[:, None], cnt, rcond=None)[0]
    for _ in range(iters):
        mu = np.clip(sel * (X @ theta), 1e-6, None)
        w = sel ** 2 / mu
        A = X.T @ (X * w[:, None]); bvec = X.T @ (w * cnt / sel)
        theta = np.linalg.solve(A, bvec)
    return theta, theta[1:4] / theta[0]


def _resid_cl(cnt_full, sel_full, mask, theta, X, nside, lmax):
    import numpy as np
    import healpy as hp
    mu = sel_full[mask] * (X @ theta)
    m = np.zeros(12 * nside * nside)
    # residual overdensity relative to the full model (monopole + dipole + templates removed)
    m[mask] = cnt_full[mask] / np.clip(mu, 1e-6, None) - 1.0
    cl = hp.anafast(m, lmax=lmax)
    return cl / mask.mean()


@app.function(cpu=2.0, memory=4096, timeout=1800)
def cl_template(zedges, nz, nside):
    import numpy as np
    import pyccl as ccl
    cosmo = ccl.Cosmology(Omega_c=0.2607, Omega_b=0.0490, h=0.6766, sigma8=0.8102, n_s=0.9665,
                          transfer_function="eisenstein_hu", matter_power_spectrum="halofit")
    zc = 0.5 * (np.asarray(zedges[1:]) + np.asarray(zedges[:-1]))
    nz = np.asarray(nz, float)
    ok = zc > 0.02
    z, n = zc[ok], nz[ok]
    b = 0.278 * ((1 + z) ** 2 - 6.565) + 2.393
    tr = ccl.NumberCountsTracer(cosmo, has_rsd=False, dndz=(z, n), bias=(z, b))
    ell = np.arange(0, 3 * nside)
    cl = np.zeros(len(ell))
    cl[1:] = ccl.angular_cl(cosmo, tr, tr, ell[1:])
    return cl.tolist()


@app.function(cpu=1.0, memory=3072, timeout=3600)
def mock_chunk(cl, scale, nbar, sel, mask, tmpls, dkin_vec, n, seed, want_cl=False):
    import numpy as np
    import healpy as hp
    nside = hp.npix2nside(len(mask))
    mask = np.asarray(mask, bool); sel = np.asarray(sel, float)
    tm = [np.asarray(t, float) for t in tmpls]
    X = _design(nside, mask, tm)
    x, y, z = hp.pix2vec(nside, np.arange(len(mask)))
    dip = dkin_vec[0] * x + dkin_vec[1] * y + dkin_vec[2] * z
    rng = np.random.default_rng(seed); np.random.seed(seed % (2 ** 32 - 1))
    cl = np.asarray(cl) * scale
    out_d, out_cl = [], []
    for _ in range(n):
        delta = hp.synfast(cl, nside, lmax=3 * nside - 1, new=True) if scale > 0 else 0.0
        lam = nbar * sel * np.clip(1.0 + delta + dip, 0.0, None)
        cnt = rng.poisson(lam).astype(float)
        theta, d = _fit(cnt[mask], sel[mask], X)
        out_d.append(d.tolist())
        if want_cl:
            out_cl.append(_resid_cl(cnt, sel, mask, theta, X, nside, 60).tolist())
    return {"d": out_d, "cl": out_cl}


@app.function(cpu=1.0, memory=3072, timeout=1800)
def analyse_data(cnt, sel, mask, tmpls):
    import numpy as np
    import healpy as hp
    mask = np.asarray(mask, bool); sel = np.asarray(sel, float); cnt = np.asarray(cnt, float)
    nside = hp.npix2nside(len(mask))
    X = _design(nside, mask, [np.asarray(t, float) for t in tmpls])
    theta, d = _fit(cnt[mask], sel[mask], X)
    cl = _resid_cl(cnt, sel, mask, theta, X, nside, 60)
    return {"theta": theta.tolist(), "d": d.tolist(), "cl": cl.tolist()}


def _gal(v):
    import numpy as np
    from astropy.coordinates import SkyCoord
    import astropy.units as u
    v = np.asarray(v, float)
    c = SkyCoord(x=v[0], y=v[1], z=v[2], representation_type="cartesian", frame="icrs")
    g = c.galactic; g.representation_type = "spherical"
    return float(g.l.deg), float(g.b.deg)


def _sep(v1, v2):
    import numpy as np
    a = np.asarray(v1) / np.linalg.norm(v1); b = np.asarray(v2) / np.linalg.norm(v2)
    return float(np.degrees(np.arccos(np.clip(a @ b, -1, 1))))


@app.local_entrypoint()
def main(n_h0: int = 2000, per: int = 50, n_cal: int = 100, samples: str = "catwise,quaia20,quaia205", tag: str = "", maps: str = "quasar_maps.npz"):
    import numpy as np
    import astropy.units as u
    from astropy.coordinates import SkyCoord
    from astropy_healpix import HEALPix
    M = np.load(ROOT / "data" / "dipole" / maps)
    summ = json.loads(str(M["summary"]))
    cmb = SkyCoord(l=264.021 * u.deg, b=48.253 * u.deg, frame="galactic").icrs.cartesian.xyz.value
    pix_sr = HEALPix(nside=NSIDE).pixel_area.to_value(u.sr)
    res = {"date": "2026-11-27", "script": "scripts/dipole/modal_quasar_dipole.py",
           "maps_script": "scripts/dipole/quasar_dipole_maps.py", "nside": NSIDE, "samples": {}}
    lo, hi = 8, 60
    bgal = SkyCoord(ra=M["ra_pix"] * u.deg, dec=M["dec_pix"] * u.deg, frame="icrs").galactic.b.deg
    for spec in samples.split(","):
        # variant spec  sample[:bcut[:nosel]]  e.g. quaia20:40  or  quaia20:30:nosel
        parts = spec.split(":"); name = parts[0]; bcut = float(parts[1]) if len(parts) > 1 else 30.0
        nosel = len(parts) > 2 and parts[2] == "nosel"
        cnt = M[f"{name}_counts"]; mask = M[f"{name}_mask"].astype(bool) & (np.abs(bgal) > bcut)
        sel = np.ones_like(M[f"{name}_sel"]) if nosel else M[f"{name}_sel"]
        tmpls = [M[k].tolist() for k in M.files if k.startswith(f"{name}_tmpl_")]
        zkey = f"{name}_zedges" if f"{name}_zedges" in M.files else "quaia205_zedges"
        nkey = f"{name}_nz" if f"{name}_nz" in M.files else "quaia205_nz"
        s = summ[name]
        dkin_vec = (s["D_kin"] * cmb).tolist()
        data = analyse_data.remote(cnt.tolist(), sel.tolist(), mask.tolist(), tmpls)
        theta = np.asarray(data["theta"]); nbar = float(theta[0])
        cl = cl_template.remote(M[zkey].tolist(), M[nkey].tolist(), NSIDE)
        args = lambda scale, n, seed0, want: [(cl, scale, nbar, sel.tolist(), mask.tolist(), tmpls, dkin_vec,
                                               min(per, n - j * per), seed0 + j, want) for j in range(-(-n // per))]
        # calibration: clustering+shot (scale 1) and shot-only (scale 0) pseudo-C_l
        cal1 = [c for r in mock_chunk.starmap(args(1.0, n_cal, 10_000, True)) for c in r["cl"]]
        cal0 = [c for r in mock_chunk.starmap(args(0.0, n_cal, 20_000, True)) for c in r["cl"]]
        c_d = np.asarray(data["cl"])[lo:hi + 1].mean()
        c_1 = np.mean(np.asarray(cal1)[:, lo:hi + 1]); c_0 = np.mean(np.asarray(cal0)[:, lo:hi + 1])
        r = float((c_d - c_0) / (c_1 - c_0))
        scale = max(r, 0.0)
        h0 = [d for part in mock_chunk.starmap(args(scale, n_h0, 30_000, False)) for d in part["d"]]
        noclust = [d for part in mock_chunk.starmap(args(0.0, 500, 40_000, False)) for d in part["d"]]
        h0 = np.asarray(h0); noclust = np.asarray(noclust)
        d_obs = np.asarray(data["d"]); A_obs = float(np.linalg.norm(d_obs))
        amp = np.linalg.norm(h0, axis=1)
        cov = np.cov((h0 - h0.mean(0)).T)
        exc = d_obs - np.asarray(dkin_vec)
        chi2 = float(exc @ np.linalg.solve(cov, exc))
        from scipy import stats
        k = int((amp >= A_obs).sum())
        p_amp = (k + 1) / (len(amp) + 1)
        sig_amp = float(np.sqrt(np.trace(cov) / 3))
        sig_shot = float(np.sqrt(np.trace(np.cov(noclust.T)) / 3))
        l_obs, b_obs = _gal(d_obs)
        out = {**s, "nbar_per_pix": nbar, "nbar_per_sr": nbar / pix_sr,
               "clustering_scale_r": r, "cl_data_8_60": float(c_d), "cl_mock1_8_60": float(c_1), "cl_shot_8_60": float(c_0),
               "d_obs_icrs": d_obs.tolist(), "D_obs": A_obs, "l_obs": l_obs, "b_obs": b_obs,
               "sep_from_cmb_deg": _sep(d_obs, cmb), "D_obs_over_D_kin": A_obs / s["D_kin"],
               "templates_fit": theta[4:].tolist() if len(theta) > 4 else [],
               "sigma_D_per_comp_clustering": sig_amp, "sigma_D_per_comp_shot_only": sig_shot,
               "h0_mean_amp": float(amp.mean()), "h0_amp_pct_50_95_99_9": [float(x) for x in np.percentile(amp, [50, 95, 99.9])],
               "p_amp_ge_obs_under_kinematic": p_amp, "n_exceed": k, "n_h0": int(len(amp)),
               "excess_vector_chi2_3dof": chi2, "excess_p_3dof": float(stats.chi2.sf(chi2, 3)),
               "excess_sigma_equiv": float(stats.norm.isf(stats.chi2.sf(chi2, 3) / 2))}
        out.update({"variant": spec, "bcut": bcut, "selection_function_used": not nosel,
                    "mask_pixels": int(mask.sum()), "n_in_mask": int(cnt[mask].sum())})
        res["samples"][spec] = out
        print(spec, json.dumps({k2: out[k2] for k2 in ["D_obs", "D_kin", "l_obs", "b_obs", "sep_from_cmb_deg",
              "clustering_scale_r", "sigma_D_per_comp_clustering", "sigma_D_per_comp_shot_only",
              "p_amp_ge_obs_under_kinematic", "excess_sigma_equiv"]}), flush=True)
    outp = ROOT / "docs" / "results" / f"p1_quasar_dipole_rerun{('_' + tag) if tag else ''}.json"
    outp.write_text(json.dumps(res, indent=1))
    print("wrote", outp)
