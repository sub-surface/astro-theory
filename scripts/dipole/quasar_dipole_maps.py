"""P1 rerun item 1, step 1: count maps, masks, templates and kinematic predictions for CatWISE and Quaia.

Everything is pixelised in ICRS, HEALPix nside 64, RING (the Quaia selection-function maps are ICRS RING;
checked: corr(S, |b_gal|) = 0.81 vs 0.10 if read as Galactic). Galactic cuts are applied per pixel centre.

Samples
  catwise   CatWISE2020 quasar sample pulled in June (Archive/2026-06-G-dipole/data/catwise, 1.36M rows, columns
            ra, dec, w1mpro, w2mpro, w1cov, elat). Secrest+21 cuts: 9 < W1 < 16.4, W1-W2 >= 0.8, w1cov >= 80,
            |b| > 30, LMC/SMC circles. Their 291 artefact masks are NOT reproduced (caveat); the ecliptic-latitude
            density trend is a fitted nuisance template instead of a pre-correction.
  secrest21 the Secrest+21 published sample itself (Zenodo 8303800) with their exclusion circles: the reference.
  quaia20   Quaia G < 20.0 with its own selection function (Storey-Fisher+24), pixels S > 0.5, |b| > 30.
  quaia205  Quaia G < 20.5 likewise.

Kinematic expectation D_kin = [2 + x (1 + alpha)] beta, beta = 369.82/c, with x the integral-count slope at the
flux limit and alpha the mean spectral index from the colour (W1-W2 for CatWISE, BP-RP for Quaia).

    python scripts/dipole/quasar_dipole_maps.py   ->  data/dipole/quasar_maps.npz (+ summary JSON printed)
"""
from __future__ import annotations

import glob
import json
from pathlib import Path

import numpy as np
import astropy.units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy_healpix import HEALPix

ROOT = Path(__file__).resolve().parents[2]
ARCH = ROOT / "Archive" / "2026-06-G-dipole" / "data"
OUT = ROOT / "data" / "dipole" / "quasar_maps.npz"
NSIDE = 64
BETA = 369.82 / 299792.458
HP = HEALPix(nside=NSIDE, order="ring", frame="icrs")
CMB_GAL = (264.021, 48.253)


def pix_geometry():
    lon, lat = HP.healpix_to_lonlat(np.arange(HP.npix))
    c = SkyCoord(lon, lat, frame="icrs")
    g = c.galactic
    e = c.barycentrictrueecliptic
    return lon.to_value(u.deg), lat.to_value(u.deg), g.b.deg, e.lat.deg


def counts(ra, dec):
    p = HP.lonlat_to_healpix(np.asarray(ra) * u.deg, np.asarray(dec) * u.deg)
    return np.bincount(p, minlength=HP.npix).astype(float)


def slope_x(mag, mlim, dm=0.1):
    """x in N(>S) ~ S^-x from cumulative counts in magnitudes just inside the limit: N(<m) ~ 10^(0.4 x m)."""
    n1 = np.sum(mag < mlim); n0 = np.sum(mag < mlim - dm)
    x = np.log10(n1 / n0) / (0.4 * dm)
    # Poisson error on the shell count
    err = np.sqrt(n1 - n0) / (n1 - n0) / np.log(10) / (0.4 * dm) * (n1 - n0) / n1
    return float(x), float(err)


def circle_mask(ra0, dec0, rad, ra_pix, dec_pix):
    c0 = SkyCoord(ra0 * u.deg, dec0 * u.deg)
    return c0.separation(SkyCoord(ra_pix * u.deg, dec_pix * u.deg)).deg < rad


def catwise(ra_p, dec_p, b_p, elat_p):
    cols = None; parts = []
    for f in sorted(glob.glob(str(ARCH / "catwise" / "cw_ra*.csv"))):
        a = np.genfromtxt(f, delimiter=",", names=True)
        parts.append(a)
    a = np.concatenate(parts)
    w1, w2 = a["w1mpro"], a["w2mpro"]
    sel = (w1 > 9) & (w1 < 16.4) & (w1 - w2 >= 0.8) & (a["w1cov"] >= 80)
    a = a[sel]
    gb = SkyCoord(a["ra"] * u.deg, a["dec"] * u.deg).galactic.b.deg
    a = a[np.abs(gb) > 30]
    cnt = counts(a["ra"], a["dec"])
    mask = (np.abs(b_p) > 30)
    mask &= ~circle_mask(80.894, -69.756, 6.0, ra_p, dec_p)   # LMC
    mask &= ~circle_mask(13.187, -72.829, 3.0, ra_p, dec_p)   # SMC
    # pixels straddling the |b| = 30 edge are partially filled: drop pixels whose 4 neighbours are not all in mask
    nb = HP.neighbours(np.arange(HP.npix))
    edge = np.any(~mask[np.clip(nb, 0, None)] | (nb < 0), axis=0)
    mask &= ~edge
    x, xe = slope_x(a["w1mpro"], 16.4)
    # alpha from W1-W2 (Vega -> Jy with zero points 309.540 / 171.787 Jy; lambda 3.4 / 4.6 um)
    f1 = 309.540 * 10 ** (-0.4 * a["w1mpro"]); f2 = 171.787 * 10 ** (-0.4 * a["w2mpro"])
    alpha = -np.log(f1 / f2) / np.log(4.6 / 3.4)
    tmpl = {"abs_elat": np.abs(elat_p) / 90.0 - np.mean(np.abs(elat_p[mask]) / 90.0)}
    return cnt, mask, np.ones(HP.npix), tmpl, x, xe, float(np.mean(alpha)), int(cnt[mask].sum()), None


def secrest21(ra_p, dec_p, b_p, elat_p):
    """Secrest+21 published sample (Zenodo 8303800): dereddened W1/W2, 291+1 exclusion circles already applied to
    sources; we also drop pixels whose centre falls in a circle. Final cut 9 < W1 < 16.4 as in the paper."""
    d = ROOT / "data" / "dipole" / "secrest21"
    t = fits.open(d / "catwise_agns_masked_final_w1lt16p5_alpha.fits", memmap=True)[1].data
    w1 = t["w1"]
    s = (w1 > 9) & (w1 < 16.4) & (np.abs(t["b"]) > 30)
    cnt = counts(t["ra"][s], t["dec"][s])
    mask = np.abs(b_p) > 30
    m = fits.open(d / "MASKS_exclude_master_final.fits")[1].data
    pix = SkyCoord(ra_p * u.deg, dec_p * u.deg)
    for r in m:
        mask &= SkyCoord(r["ra"] * u.deg, r["dec"] * u.deg).separation(pix).deg >= r["radius"]
    nb = HP.neighbours(np.arange(HP.npix))
    mask &= ~np.any(~mask[np.clip(nb, 0, None)] | (nb < 0), axis=0)
    x, xe = slope_x(w1[s], 16.4)
    tmpl = {"abs_elat": np.abs(elat_p) / 90.0 - np.mean(np.abs(elat_p[mask]) / 90.0)}
    # alpha_W1 in the file follows S ~ nu^+alpha; we use S ~ nu^-alpha
    return cnt, mask, np.ones(HP.npix), tmpl, x, xe, float(-np.mean(t["alpha_W1"][s])), int(cnt[mask].sum()), None


def quaia(gmax, ra_p, dec_p, b_p, zr=None, gmin=None, sfg=None):
    """Quaia below gmax, optionally restricted to a redshift range zr=(z0, z1) or a magnitude slice gmin < G < gmax.
    The selection-function map is the full-sample one (caveat for slices). For a magnitude slice the kinematic
    count slope is x_slice = (x(gmax) N(gmax) - x(gmin) N(gmin)) / (N(gmax) - N(gmin)) with N cumulative counts."""
    t = fits.open(ARCH / "quaia" / "quaia_G20.5.fits", memmap=True)[1].data
    g = t["phot_g_mean_mag"]
    z_all = t["redshift_quaia"]
    base = g < gmax
    if zr is not None:
        base &= (z_all >= zr[0]) & (z_all < zr[1])
    s = base & (g > gmin) if gmin is not None else base
    ra, dec, gg = t["ra"][s], t["dec"][s], g[s]
    cnt = counts(ra, dec)
    sf = fits.open(ARCH / "quaia" / f"selfunc_G{(sfg or gmax):.1f}_nside64.fits")[1].data["T"].ravel()
    mask = (np.abs(b_p) > 30) & (sf > 0.5)
    x, xe = slope_x(g[base], gmax)
    if gmin is not None:
        x1, _ = slope_x(g[base], gmin)
        n2, n1 = np.sum(g[base] < gmax), np.sum(g[base] < gmin)
        x = (x * n2 - x1 * n1) / (n2 - n1)
    # alpha from BP-RP (Vega; zero points 3552 / 2554 Jy at 0.511 / 0.777 um, approximate)
    bp, rp = t["phot_bp_mean_mag"][s], t["phot_rp_mean_mag"][s]
    ok = np.isfinite(bp) & np.isfinite(rp)
    fb = 3552 * 10 ** (-0.4 * bp[ok]); fr = 2554 * 10 ** (-0.4 * rp[ok])
    alpha = -np.log(fb / fr) / np.log(0.777 / 0.511)
    nz, ze = np.histogram(z_all[s], bins=np.linspace(0, 4.5, 91))
    return cnt, mask, sf, {}, float(x), xe, float(np.median(alpha)), int(cnt[mask].sum()), (ze, nz)


ZBINS = [(0.0, 1.0), (1.0, 1.5), (1.5, 2.0), (2.0, 2.5), (2.5, 4.5)]


def main():
    ra_p, dec_p, b_p, elat_p = pix_geometry()
    out = {"ra_pix": ra_p, "dec_pix": dec_p}
    summ = {}
    samples = ([("catwise", lambda: catwise(ra_p, dec_p, b_p, elat_p)),
                     ("secrest21", lambda: secrest21(ra_p, dec_p, b_p, elat_p)),
                     ("quaia20", lambda: quaia(20.0, ra_p, dec_p, b_p)),
                     ("quaia205", lambda: quaia(20.5, ra_p, dec_p, b_p))]
                    + [(f"quaia20_z{k}", (lambda zr: lambda: quaia(20.0, ra_p, dec_p, b_p, zr=zr))(zr)) for k, zr in enumerate(ZBINS)]
                    + [("quaia20_bright", lambda: quaia(19.5, ra_p, dec_p, b_p, sfg=20.0)),
                       ("quaia20_faint", lambda: quaia(20.0, ra_p, dec_p, b_p, gmin=19.5))])
    for name, fn in samples:
        cnt, mask, sf, tmpl, x, xe, alpha, n, nz = fn()
        dkin = (2 + x * (1 + alpha)) * BETA
        out[f"{name}_counts"] = cnt; out[f"{name}_mask"] = mask; out[f"{name}_sel"] = sf
        for k, v in tmpl.items():
            out[f"{name}_tmpl_{k}"] = v
        if nz is not None:
            out[f"{name}_zedges"], out[f"{name}_nz"] = nz
        summ[name] = {"n_in_mask": n, "mask_pixels": int(mask.sum()), "fsky": float(mask.mean()),
                      "x": x, "x_err": xe, "alpha": alpha, "D_kin": float(dkin), "templates": list(tmpl)}
        print(name, json.dumps(summ[name]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT, summary=json.dumps(summ), **out)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
