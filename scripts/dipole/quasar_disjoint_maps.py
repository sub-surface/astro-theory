"""Are the CatWISE and Quaia dipoles independent evidence? Split both into disjoint object sets and measure each.

Objects: Secrest+21 CatWISE quasars (9 < W1 < 16.4, their exclusion circles) and Quaia G < 20.0. Positional
cross-match at 2 arcsec defines three disjoint sets with independent shot noise:
  dj_shared   in both catalogues
  dj_conly    CatWISE only (mostly optically faint / redder / higher-z AGN)
  dj_qonly    Quaia only (W1 > 16.4 or W1-W2 < 0.8 in CatWISE terms)
A CatWISE-specific systematic (WISE scan depth, ecliptic) should appear in dj_conly; a Gaia-specific one (scanning
law, stellar contamination) in dj_qonly; a real sky signal in all three in proportion to their kinematic weights.

Kinematic prediction per set, computed empirically rather than from a single-band formula: boost every object's
flux in each band by (1 + eps)^(1 + alpha_band) with its own spectral index (alpha_W1 from Secrest's file; alpha_G
from Gaia BP/RP), re-apply the set's selection, and take dlnN/deps by central difference. D_kin = beta (2 + dlnN/deps).
For Quaia objects without a CatWISE match the CatWISE W1 is approximated by unWISE W1 plus the median offset
measured on matched objects; the W1-W2 cut is colour-preserving under a power-law boost, so it does not move.

Common mask: Secrest mask & Quaia S > 0.5 & |b| > 30. Templates: ecliptic latitude for every set; the Quaia
selection function multiplies dj_shared and dj_qonly.

    python scripts/dipole/quasar_disjoint_maps.py  -> data/dipole/disjoint_maps.npz (same layout as quasar_maps.npz)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import astropy.units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits

import quasar_dipole_maps as Q

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "dipole" / "disjoint_maps.npz"


def main():
    ra_p, dec_p, b_p, elat_p = Q.pix_geometry()
    sec = fits.open(ROOT / "data" / "dipole" / "secrest21" / "catwise_agns_masked_final_w1lt16p5_alpha.fits",
                    memmap=True)[1].data
    w1s = np.asarray(sec["w1"], float)
    cs = (w1s > 8.5) & (w1s < 16.9) & (np.abs(sec["b"]) > 30)     # margin for boosts
    sec_ra, sec_dec, sec_w1 = np.asarray(sec["ra"])[cs], np.asarray(sec["dec"])[cs], w1s[cs]
    sec_aw1 = -np.asarray(sec["alpha_W1"], float)[cs]               # file uses S ~ nu^+alpha
    qt = fits.open(Q.ARCH / "quaia" / "quaia_G20.5.fits", memmap=True)[1].data
    g = np.asarray(qt["phot_g_mean_mag"], float)
    qs = g < 20.3
    q_ra, q_dec, q_g = np.asarray(qt["ra"])[qs], np.asarray(qt["dec"])[qs], g[qs]
    q_w1u = np.asarray(qt["mag_w1_vg"], float)[qs]
    bp, rp = np.asarray(qt["phot_bp_mean_mag"], float)[qs], np.asarray(qt["phot_rp_mean_mag"], float)[qs]
    fb = 3552 * 10 ** (-0.4 * bp); fr = 2554 * 10 ** (-0.4 * rp)
    q_ag = -np.log(fb / fr) / np.log(0.777 / 0.511)
    q_ag = np.where(np.isfinite(q_ag), q_ag, np.nanmedian(q_ag))
    # cross-match Quaia -> Secrest (2")
    cq = SkyCoord(q_ra * u.deg, q_dec * u.deg); cc = SkyCoord(sec_ra * u.deg, sec_dec * u.deg)
    idx, sep, _ = cq.match_to_catalog_sky(cc)
    m = sep.arcsec < 2.0
    w1_off = float(np.median(sec_w1[idx[m]] - q_w1u[m]))
    q_w1c = np.where(m, sec_w1[idx], q_w1u + w1_off)          # CatWISE-scale W1 for every Quaia object
    q_aw1 = np.where(m, sec_aw1[idx], np.median(sec_aw1))
    q_in_cw_colour = m | False                                  # unmatched: colour or depth excluded them
    sec_matched = np.zeros(len(sec_ra), bool); sec_matched[idx[m]] = True

    def shift(mag, alpha, eps):
        return mag - 2.5 * (1 + alpha) * np.log10(1 + eps)

    def n_sets(eps):
        gq = shift(q_g, q_ag, eps); w1q = shift(q_w1c, q_aw1, eps); w1c = shift(sec_w1, sec_aw1, eps)
        quaia_in = gq < 20.0
        # Quaia object counts as "in CatWISE" if matched (colour passes) and its boosted W1 is within 9-16.4;
        # unmatched Quaia objects never enter CatWISE under a small boost (colour/depth excluded them), except those
        # just fainter than 16.4 that do pass the colour cut: approximated by matched-only (conservative).
        shared = quaia_in & m & (w1q > 9) & (w1q < 16.4)
        cw_all = (w1c > 9) & (w1c < 16.4)
        n_sh = shared.sum()
        return {"dj_shared": n_sh, "dj_qonly": quaia_in.sum() - n_sh, "dj_conly": cw_all.sum() - n_sh}

    eps = 0.01
    up, dn, n0 = n_sets(eps), n_sets(-eps), n_sets(0.0)
    xeff = {k: float((np.log(up[k]) - np.log(dn[k])) / (2 * eps)) for k in n0}

    # maps at eps = 0
    shared_q = (q_g < 20.0) & m & (q_w1c > 9) & (q_w1c < 16.4)
    qonly = (q_g < 20.0) & ~shared_q
    cw_all = (sec_w1 > 9) & (sec_w1 < 16.4)
    shared_sec_idx = np.zeros(len(sec_ra), bool); shared_sec_idx[idx[shared_q]] = True
    conly = cw_all & ~shared_sec_idx
    sf = fits.open(Q.ARCH / "quaia" / "selfunc_G20.0_nside64.fits")[1].data["T"].ravel()
    # common mask = Secrest pixel mask & Quaia S > 0.5 (both already |b| > 30)
    M = np.load(ROOT / "data" / "dipole" / "quasar_maps.npz")
    mask = M["secrest21_mask"].astype(bool) & M["quaia20_mask"].astype(bool)
    ecl = np.abs(elat_p) / 90.0
    ecl = ecl - ecl[mask].mean()
    out = {"ra_pix": ra_p, "dec_pix": dec_p}
    summ = {}
    zedges, nz = M["quaia20_zedges"], M["quaia20_nz"]
    # Membership selection. Splitting CatWISE by "also in Quaia" imports Gaia's selection into both halves: the
    # per-pixel shared fraction f = N_shared / N_CatWISE follows the Quaia selection map S. Model f = a + b S by
    # weighted least squares on the external map S (not on a smoothed data map, which could absorb a dipole);
    # then sel_shared = a + b S and sel_conly = 1 - a - b S. dj_qonly keeps S (times the ecliptic template).
    c_sh = Q.counts(q_ra[shared_q], q_dec[shared_q]); c_co = Q.counts(sec_ra[conly], sec_dec[conly])
    c_cw = c_sh + c_co
    X = np.column_stack([np.ones(mask.sum()), sf[mask]])
    w = c_cw[mask]
    f = np.where(w > 0, c_sh[mask] / np.maximum(w, 1), 0)
    ab = np.linalg.lstsq(X * np.sqrt(w)[:, None], f * np.sqrt(w), rcond=None)[0]
    sel_sh = np.clip(ab[0] + ab[1] * sf, 1e-3, 1); sel_co = np.clip(1 - ab[0] - ab[1] * sf, 1e-3, 1)
    print("membership f = %.3f + %.3f S" % tuple(ab))
    for name, cnt, sel in [("dj_shared", c_sh, sel_sh / sel_sh[mask].mean()),
                           ("dj_qonly", Q.counts(q_ra[qonly], q_dec[qonly]), sf),
                           ("dj_conly", c_co, sel_co / sel_co[mask].mean()),
                           ("dj_catwise_all", c_cw, np.ones_like(sf))]:
        dkin = (2 + xeff.get(name, xeff["dj_conly"] * 0 + float((np.log(up["dj_conly"] + up["dj_shared"]) - np.log(dn["dj_conly"] + dn["dj_shared"])) / (2 * eps)))) * Q.BETA
        out[f"{name}_counts"] = cnt; out[f"{name}_mask"] = mask; out[f"{name}_sel"] = sel
        out[f"{name}_tmpl_abs_elat"] = ecl
        out[f"{name}_zedges"], out[f"{name}_nz"] = zedges, nz
        summ[name] = {"n_in_mask": int(cnt[mask].sum()), "mask_pixels": int(mask.sum()), "fsky": float(mask.mean()),
                      "x": float(dkin / Q.BETA - 2), "x_err": 0.0, "alpha": 0.0, "D_kin": float(dkin),
                      "note": "x here is the empirical dlnN/deps (includes (1+alpha)); D_kin = beta(2 + x)",
                      "templates": ["abs_elat"]}
        print(name, json.dumps(summ[name]))
    summ["_crossmatch"] = {"quaia_g20": int((q_g < 20).sum()), "matched_2arcsec": int(m.sum()),
                           "w1_offset_catwise_minus_unwise": w1_off}
    print(json.dumps(summ["_crossmatch"]))
    np.savez_compressed(OUT, summary=json.dumps(summ), **out)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
