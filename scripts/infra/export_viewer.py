"""Data for the website's sky viewer (site/public/viewer/): measured stars, measured colours, measured Milky Way light.

Everything the viewer draws as "measured" comes from here, with its provenance written to manifest.json:

  stars    Gaia <release> gaia_source to G < 9 (astrometry at the release epoch, G, BP-RP, parallax), plus the
           Hipparcos stars Gaia lacks (the brightest ones). Hipparcos V, B-V go onto Gaia G, BP-RP with a fit on
           the stars both catalogues have, so one colour scale drives the renderer.
  colour   Gaia XP sampled spectra (336-1020 nm, W m-2 nm-1) of a colour-stratified sample, integrated against the
           CIE 1931 2-degree observer and the CIE 1951 scotopic curve: illuminance at the top of the atmosphere in lux,
           chromaticity (x, y), scotopic/photopic ratio, each as a function of BP-RP. No blackbody anywhere.
  glow     Summed G, BP, RP flux of every Gaia source fainter than the star layer, per HEALPix level-8 pixel (0.23 deg),
           turned into luminance (cd m-2) with the same colour calibration. It is resolved starlight only: no nebular
           emission, no unresolved galaxies, no zodiacal light or airglow, and Gaia's crowding limit in the bulge.
  names    IAU WGSN star names (IAU-CSN), matched by HIP number.

New data drops: `--release auto` (default) uses the newest gaiadrN schema the archive serves, so rerunning after
Gaia DR4 (2 Dec 2026) upgrades every layer; the manifest records which release each file came from.

    python scripts/infra/export_viewer.py                 # all stages (cached downloads in data/viewer/)
    python scripts/infra/export_viewer.py --stage glow    # one stage
"""
from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pyvo
import requests
from astropy.table import Table, vstack

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "viewer"
OUT = ROOT / "site" / "public" / "viewer"
GAIA_TAP = "https://gea.esac.esa.int/tap-server/tap"
WGSN_URL = "https://www.pas.rochester.edu/~emamajek/WGSN/IAU-CSN.txt"

G_STARS = 9.0                    # stars brighter than this are points; everything fainter is glow
TIERS = [(-2.0, 7.0), (7.0, 9.0)]  # files loaded in order: the naked-eye sky first, then the rest
# Gaia DR3 photometric zero points (Riello+ 2021), Vega-system mag of 1 e-/s
ZP = {"g": 25.6874, "bp": 25.3385, "rp": 24.7479}
HPX_ORDER = 8                    # glow resolution: nside 256, 0.23 deg pixels
LUT_C = np.round(np.arange(-0.6, 5.0001, 0.05), 3)   # BP-RP grid of the colour lookup table
SUN_BP_RP = 0.82                 # Casagrande & VandenBerg 2018: the Sun in Gaia colours (display white point)
LUX_PER_WATT = 683.0             # photopic; scotopic is 1700 lm/W


def tap():
    return pyvo.dal.TAPService(GAIA_TAP)


def newest_release(s) -> str:
    rel = sorted({int(m.group(1)) for t in s.tables.keys() if (m := re.match(r"gaiadr(\d+)\.gaia_source$", t))})
    return f"gaiadr{rel[-1]}"


def cached(name: str, fetch):
    """Read data/viewer/<name>.ecsv, or fetch it once and keep it."""
    p = CACHE / f"{name}.ecsv"
    if p.exists():
        return Table.read(p)
    t = fetch()
    CACHE.mkdir(parents=True, exist_ok=True)
    t.write(p, overwrite=True)
    return t


# ---------------------------------------------------------------- colour calibration from XP spectra

def cie_curves(wl):
    import colour
    cmf = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
    xyz = np.stack([np.interp(wl, cmf.wavelengths, cmf.values[:, i], left=0, right=0) for i in range(3)], 1)
    sc = colour.SDS_LEFS["CIE 1951 Scotopic Standard Observer"]
    vs = np.interp(wl, sc.wavelengths, sc.values, left=0, right=0)
    return xyz, vs


def xp_sample(s, rel):
    """Up to 30 stars with XP spectra per 0.1 mag of BP-RP, G 6.5-9.5, chosen by Gaia's random_index."""
    rows = []
    for a in np.arange(-0.6, 5.0, 0.1):
        q = (f"SELECT TOP 30 source_id, phot_g_mean_mag, bp_rp FROM {rel}.gaia_source WHERE has_xp_sampled = 'True' "
             f"AND phot_g_mean_mag BETWEEN 6.5 AND 9.5 AND bp_rp >= {a:.2f} AND bp_rp < {a + 0.1:.2f} ORDER BY random_index")
        rows.append(s.search(q).to_table())
    return vstack(rows)


XP_PER_BIN = 12                  # spectra per 0.1 mag of BP-RP: the colour relations are tight, and datalink is slow


def xp_batch(rel, k, ids):
    """One datalink request (anonymous limit: 50 ids), cached as data/viewer/xp/<rel>_<k>.zip so reruns resume."""
    p = CACHE / "xp" / f"{rel}_{k}.zip"
    if not p.exists():
        for attempt in range(4):
            try:
                r = requests.post("https://gea.esac.esa.int/data-server/data", timeout=(30, 900), data={
                    "RETRIEVAL_TYPE": "XP_SAMPLED", "ID": ",".join(map(str, ids)), "DATA_STRUCTURE": "DATAMODEL_STANDARD",
                    "FORMAT": "csv", "RELEASE": f"Gaia DR{rel[6:]}", "USE_ZIP_ALWAYS": "true"})
                r.raise_for_status()
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(r.content)
                break
            except Exception as exc:
                print("xp batch", k, "retry", attempt, str(exc)[:120], flush=True)
                time.sleep(20 * (attempt + 1))
        else:
            raise RuntimeError(f"xp batch {k} failed")
    import io
    import zipfile
    out = {}
    with zipfile.ZipFile(p) as z:
        for name in z.namelist():
            t = Table.read(io.BytesIO(z.read(name)), format="ascii.csv")
            out[int(t["source_id"][0])] = (np.asarray(t["wavelength"], float), np.asarray(t["flux"], float))
    return out


def xp_integrals(rel, sample):
    """Photopic XYZ and scotopic integrals (W m-2, curve-weighted) of each sample star's XP spectrum."""
    bins = np.floor((np.asarray(sample["bp_rp"]) + 0.6) / 0.1).astype(int)
    keep = np.zeros(len(sample), bool)
    for b in np.unique(bins):
        keep[np.where(bins == b)[0][:XP_PER_BIN]] = True      # the sample is already in random_index order per bin
    sample = sample[keep]
    ids = [int(i) for i in sample["source_id"]]
    batches = [ids[i:i + 50] for i in range(0, len(ids), 50)]
    out = {}
    with ThreadPoolExecutor(3) as ex:
        for d in ex.map(lambda kb: xp_batch(rel, *kb), enumerate(batches)):
            out.update(d)
    wl = next(iter(out.values()))[0]
    cmf, vs = cie_curves(wl)
    dl = np.gradient(wl)
    res = Table(names=("source_id", "g", "bp_rp", "X", "Y", "Z", "S"), dtype=(np.int64, float, float, float, float, float, float))
    for r in sample:
        sid = int(r["source_id"])
        if sid not in out:
            continue
        f = out[sid][1]
        res.add_row((sid, r["phot_g_mean_mag"], r["bp_rp"], *(f[:, None] * cmf * dl[:, None]).sum(0), (f * vs * dl).sum()))
    return res


def colour_lut(cal):
    """Binned-median fit of x, y, log10(E_v) + 0.4 G and log10(E_scot / E_phot) against BP-RP."""
    X, Y, Z, S = (np.asarray(cal[k]) for k in "XYZS")
    c, g = np.asarray(cal["bp_rp"]), np.asarray(cal["g"])
    q = {"x": X / (X + Y + Z), "y": Y / (X + Y + Z),
         "a": np.log10(LUX_PER_WATT * Y) + 0.4 * g, "s": np.log10(1700.0 * S / (LUX_PER_WATT * Y))}
    edges = np.arange(-0.6, 5.0001, 0.1)
    mid, med, mad = [], {k: [] for k in q}, {k: [] for k in q}
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (c >= lo) & (c < hi)
        if m.sum() < 5:
            continue
        mid.append(np.median(c[m]))
        for k, v in q.items():
            med[k].append(np.median(v[m]))
            mad[k].append(1.4826 * np.median(np.abs(v[m] - np.median(v[m]))))
    mid = np.array(mid)
    lut = {k: np.round(np.interp(LUT_C, mid, med[k]), 5).tolist() for k in q}
    scatter = {k: round(float(np.median(mad[k])), 4) for k in q}
    return lut, scatter, [round(float(mid[0]), 2), round(float(mid[-1]), 2)]


# ---------------------------------------------------------------- stars

def gaia_stars(s, rel):
    q = (f"SELECT source_id, ra, dec, pmra, pmdec, parallax, parallax_error, phot_g_mean_mag, bp_rp "
         f"FROM {rel}.gaia_source WHERE phot_g_mean_mag < {G_STARS}")
    return s.run_async(q, maxrec=400000).to_table()


def hipparcos(s, rel):
    q = (f"SELECT h.hip, n.ra, n.dec, n.pm_ra, n.pm_de, n.plx, n.e_plx, h.vmag, h.b_v, b.source_id "
         f"FROM public.hipparcos AS h JOIN public.hipparcos_newreduction AS n ON n.hip = h.hip "
         f"LEFT OUTER JOIN {rel}.hipparcos2_best_neighbour AS b ON b.original_ext_source_id = h.hip "
         f"WHERE h.vmag < 9.5")
    return s.run_async(q, maxrec=200000).to_table()


def hip_to_gaia(gaia, hip):
    """Fit G - V and BP-RP against B-V on stars in both catalogues; returns callables and the fit scatter."""
    gi = {int(k): i for i, k in enumerate(gaia["source_id"])}
    rows = [(gi[int(r["source_id"])], r["vmag"], r["b_v"]) for r in hip
            if not np.ma.is_masked(r["source_id"]) and int(r["source_id"]) in gi and not np.ma.is_masked(r["b_v"])]
    idx, v, bv = (np.array(x) for x in zip(*rows))
    gm, cc = np.asarray(gaia["phot_g_mean_mag"])[idx], np.ma.filled(gaia["bp_rp"], np.nan)[idx]
    ok = np.isfinite(cc) & (gm > 4) & (bv > -0.4) & (bv < 2.2)
    edges = np.arange(-0.4, 2.21, 0.1)
    mid, dgv, dc = [], [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = ok & (bv >= lo) & (bv < hi)
        if m.sum() >= 10:
            mid.append(np.median(bv[m])); dgv.append(np.median((gm - v)[m])); dc.append(np.median(cc[m]))
    f_gv = lambda x: np.interp(x, mid, dgv)
    f_c = lambda x: np.interp(x, mid, dc)
    resid = (gm - v - f_gv(bv))[ok]
    return f_gv, f_c, {"n": int(ok.sum()), "sigma_G": round(float(1.4826 * np.median(np.abs(resid))), 3)}


def build_stars(gaia, hip, epoch):
    """Merge into one table: Gaia astrometry/photometry; Hipparcos for what Gaia lacks (moved to the Gaia epoch)."""
    from astropy.coordinates import SkyCoord
    from astropy.time import Time
    import astropy.units as u
    f_gv, f_c, fit = hip_to_gaia(gaia, hip)
    n = len(gaia)
    col = lambda t, k, fill=np.nan: np.ma.filled(np.ma.asarray(t[k], dtype=float), fill)
    ra, dec, g, c = col(gaia, "ra"), col(gaia, "dec"), col(gaia, "phot_g_mean_mag"), col(gaia, "bp_rp")
    pmra, pmdec, plx, eplx = col(gaia, "pmra", 0), col(gaia, "pmdec", 0), col(gaia, "parallax"), col(gaia, "parallax_error")
    flags = np.zeros(n, np.uint8)
    hip_of = {}
    for r in hip:
        if not np.ma.is_masked(r["source_id"]):
            hip_of[int(r["source_id"])] = r
    sid = np.asarray(gaia["source_id"], np.int64)
    # Gaia stars with no BP-RP: take the colour from Hipparcos B-V when matched
    for i in np.where(~np.isfinite(c))[0]:
        r = hip_of.get(int(sid[i]))
        if r is not None and not np.ma.is_masked(r["b_v"]):
            c[i] = f_c(float(r["b_v"])); flags[i] |= 2
    # Hipparcos stars with no Gaia counterpart (mostly the brightest), propagated 1991.25 -> Gaia epoch
    lone = hip[np.array([np.ma.is_masked(x) for x in hip["source_id"]])]
    lone = lone[~np.ma.getmaskarray(lone["b_v"]) & ~np.ma.getmaskarray(lone["vmag"])]
    hv, hbv = np.asarray(lone["vmag"], float), np.asarray(lone["b_v"], float)
    hg = hv + f_gv(hbv)
    keep = hg < G_STARS
    lone, hv, hbv, hg = lone[keep], hv[keep], hbv[keep], hg[keep]
    hplx = np.clip(np.asarray(lone["plx"], float), 0.05, None)
    sc = SkyCoord(ra=np.asarray(lone["ra"], float) * u.deg, dec=np.asarray(lone["dec"], float) * u.deg,
                  pm_ra_cosdec=np.asarray(lone["pm_ra"], float) * u.mas / u.yr, pm_dec=np.asarray(lone["pm_de"], float) * u.mas / u.yr,
                  distance=(1000 / hplx) * u.pc, obstime=Time(1991.25, format="jyear"))
    sc2 = sc.apply_space_motion(new_obstime=Time(epoch, format="jyear"))
    # Gaia's best-neighbour table leaves many Hipparcos stars unmatched (close doubles, fast movers) that Gaia does have:
    # drop any within 3" and 1 mag of a Gaia star in our list, so no star is drawn twice
    from scipy.spatial import cKDTree
    unit = lambda r, d: np.stack([np.cos(np.radians(d)) * np.cos(np.radians(r)), np.cos(np.radians(d)) * np.sin(np.radians(r)), np.sin(np.radians(d))], 1)
    tree = cKDTree(unit(ra, dec))
    near = tree.query_ball_point(unit(sc2.ra.deg, sc2.dec.deg), r=np.radians(3 / 3600))
    dup = np.array([any(abs(g[j] - hg[i]) < 1.0 for j in js) for i, js in enumerate(near)], bool)
    fit["hipparcos_dropped_as_duplicates"] = int(dup.sum())
    lone, hv, hbv, hg, sc2 = lone[~dup], hv[~dup], hbv[~dup], hg[~dup], sc2[~dup]
    out = {
        "id": np.concatenate([sid, np.asarray(lone["hip"], np.int64)]),
        "ra": np.concatenate([ra, sc2.ra.deg]), "dec": np.concatenate([dec, sc2.dec.deg]),
        "pmra": np.concatenate([pmra, np.asarray(lone["pm_ra"], float)]), "pmdec": np.concatenate([pmdec, np.asarray(lone["pm_de"], float)]),
        "plx": np.concatenate([plx, np.asarray(lone["plx"], float)]), "eplx": np.concatenate([eplx, np.asarray(lone["e_plx"], float)]),
        "g": np.concatenate([g, hg]), "c": np.concatenate([c, f_c(hbv)]),
        "flags": np.concatenate([flags, np.full(len(lone), 1 | 2 | 4, np.uint8)]),
    }
    nocol = ~np.isfinite(out["c"])
    out["c"][nocol] = SUN_BP_RP; out["flags"][nocol] |= 8
    hip_ids = {int(r["hip"]): int(r["source_id"]) for r in hip if not np.ma.is_masked(r["source_id"])}
    return out, fit, hip_ids


def write_stars(st, path):
    """Struct-of-arrays, little endian: int64 id | f32 ra dec pmra pmdec plx | u16 g*1000+2000 | i16 bp_rp*1000 | u16 eplx*100 | u8 flags."""
    o = np.argsort(st["g"])
    a = {k: v[o] for k, v in st.items()}
    eplx = np.nan_to_num(a["eplx"], nan=655.35)
    plx = np.nan_to_num(a["plx"], nan=0.0)
    with open(path, "wb") as f:
        f.write(np.asarray(a["id"], "<i8").tobytes())
        for k in ("ra", "dec", "pmra", "pmdec"):
            f.write(np.asarray(a[k], "<f4").tobytes())
        f.write(np.asarray(plx, "<f4").tobytes())
        f.write(np.round(a["g"] * 1000 + 2000).astype("<u2").tobytes())
        f.write(np.round(np.clip(a["c"], -32, 32) * 1000).astype("<i2").tobytes())
        f.write(np.round(np.clip(eplx, 0, 655.35) * 100).astype("<u2").tobytes())
        f.write(np.asarray(a["flags"], "<u1").tobytes())
    return len(o)


# ---------------------------------------------------------------- glow (unresolved starlight)

def glow_chunk(rel, lo, hi):
    q = (f"SELECT source_id/{2 ** 35 * 4 ** (12 - HPX_ORDER)} AS hpx, COUNT(*) AS n, SUM(phot_g_mean_flux) AS fg, "
         f"SUM(phot_g_mean_flux + 0*phot_bp_mean_flux + 0*phot_rp_mean_flux) AS fg_col, "
         f"SUM(phot_bp_mean_flux + 0*phot_rp_mean_flux) AS fbp, SUM(phot_rp_mean_flux + 0*phot_bp_mean_flux) AS frp "
         f"FROM {rel}.gaia_source WHERE source_id >= {lo} AND source_id < {hi} AND phot_g_mean_mag >= {G_STARS} GROUP BY hpx")
    return tap().run_async(q, maxrec=200000).to_table()


def glow_tile(rel, order, k):
    """One HEALPix tile; on the archive's 60 s anonymous limit, split it into its four children."""
    p = CACHE / "glow" / f"{rel}_o{order}_{k}.ecsv"
    if p.exists():
        return
    w = 2 ** 35 * 4 ** (12 - order)
    for attempt in range(3):
        try:
            t = glow_chunk(rel, k * w, (k + 1) * w)
            p.parent.mkdir(parents=True, exist_ok=True)
            t.write(p, overwrite=True)
            return
        except Exception as exc:
            msg = str(exc)
            if "canceling statement" in msg or "duration" in msg:
                for c in range(4 * k, 4 * k + 4):
                    glow_tile(rel, order + 1, c)
                return
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"glow tile {order}/{k} failed: {msg[:200]}")


def fetch_glow(rel, workers=3):
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(lambda k: glow_tile(rel, 2, k), range(192)))
    parts = [Table.read(p) for p in sorted((CACHE / "glow").glob(f"{rel}_o*.ecsv"))]
    return vstack(parts)


def build_glow(t, lut, width=1024):
    """Equirectangular ICRS map (RA 0..360 left to right, Dec +90 at the top): luminance in cd m-2 and BP-RP."""
    from astropy_healpix import HEALPix
    import astropy.units as u
    nside = 2 ** HPX_ORDER
    npix = 12 * nside ** 2
    fg, fgc, fbp, frp = (np.zeros(npix) for _ in range(4))
    idx = np.asarray(t["hpx"], np.int64)
    for arr, k in ((fg, "fg"), (fgc, "fg_col"), (fbp, "fbp"), (frp, "frp")):
        np.add.at(arr, idx, np.ma.filled(t[k], 0.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        c = np.where((fbp > 0) & (frp > 0), (ZP["bp"] - 2.5 * np.log10(fbp)) - (ZP["rp"] - 2.5 * np.log10(frp)), SUN_BP_RP)
        gmag = np.where(fg > 0, ZP["g"] - 2.5 * np.log10(fg), 99.0)
    c = np.clip(c, LUT_C[0], LUT_C[-1])
    lux = 10 ** (np.interp(c, LUT_C, lut["a"]) - 0.4 * gmag)
    lum = lux / (4 * np.pi / npix)                       # lux per steradian = cd m-2
    hp = HEALPix(nside=nside, order="nested")
    h = width // 2
    ss = 2                                               # 2x2 supersampling per output pixel
    ra = (np.arange(width * ss) + 0.5) / (width * ss) * 360.0
    de = 90.0 - (np.arange(h * ss) + 0.5) / (h * ss) * 180.0
    RA, DE = np.meshgrid(ra, de)
    pix = hp.lonlat_to_healpix(RA.ravel() * u.deg, DE.ravel() * u.deg).reshape(RA.shape)
    L = lum[pix].reshape(h, ss, width, ss).mean((1, 3))
    # luminance-weighted colour, so a few bright pixels set the hue of the block
    C = (lum[pix] * c[pix]).reshape(h, ss, width, ss).sum((1, 3)) / np.maximum(lum[pix].reshape(h, ss, width, ss).sum((1, 3)), 1e-30)
    stats = {"pixels_order": HPX_ORDER, "sources": int(np.asarray(t["n"]).sum()),
             "lum_cd_m2_median": float(np.median(lum)), "lum_cd_m2_p99": float(np.percentile(lum, 99))}
    return L, C, stats


def write_glow(L, C, path):
    """u16 log10(L / cd m-2) mapped from [-9, -1] | u16 BP-RP mapped from [-0.6, 5.0]; rows top (Dec +90) to bottom."""
    lg = np.clip((np.log10(np.maximum(L, 1e-9)) + 9) / 8, 0, 1)
    cc = np.clip((C - LUT_C[0]) / (LUT_C[-1] - LUT_C[0]), 0, 1)
    with open(path, "wb") as f:
        f.write(np.round(lg * 65535).astype("<u2").tobytes())
        f.write(np.round(cc * 65535).astype("<u2").tobytes())


# ---------------------------------------------------------------- names

def wgsn_names():
    txt = requests.get(WGSN_URL, timeout=60).content.decode("utf-8")
    names = {}
    for line in txt.splitlines():
        if not line.strip() or line[0] in "#$":
            continue
        f = line.split()
        # designations can contain spaces ("HR 897"), so count back from the adoption date: HIP HD RA Dec Date
        d = next((i for i, x in enumerate(f) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x)), None)
        hip = f[d - 4] if d else "_"
        if hip.isdigit():
            names[int(hip)] = line[:18].strip()          # column 1 is fixed width: 'Kaus Australis', not 'Kaus'
    return names


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", default="auto")
    ap.add_argument("--stage", choices=("all", "stars", "glow"), default="all")
    args = ap.parse_args()
    s = tap()
    rel = newest_release(s) if args.release == "auto" else args.release
    epoch = {"gaiadr3": 2016.0, "gaiadr4": 2017.5}.get(rel, 2016.0)   # DR4 epoch per ESA pre-release notes (verify)
    print("release", rel, "epoch", epoch)
    OUT.mkdir(parents=True, exist_ok=True)
    mpath = OUT / "manifest.json"
    man = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {}

    sample = cached(f"{rel}_xp_sample", lambda: xp_sample(s, rel))
    cal = cached(f"{rel}_xp_integrals", lambda: xp_integrals(rel, sample))
    lut, scatter, crange = colour_lut(cal)
    man["colour"] = {"bp_rp": LUT_C.tolist(), **lut, "scatter": scatter, "calibrated_range": crange, "n_spectra": len(cal),
                     "white_bp_rp": SUN_BP_RP,
                     "source": f"Gaia {rel} XP sampled spectra x CIE 1931 2-deg CMFs and CIE 1951 scotopic V'(lambda)",
                     "tag": "measured"}

    if args.stage in ("all", "stars"):
        gaia = cached(f"{rel}_stars_g{G_STARS:g}", lambda: gaia_stars(s, rel))
        hip = cached(f"{rel}_hipparcos", lambda: hipparcos(s, rel))
        st, fit, hip_ids = build_stars(gaia, hip, epoch)
        names = wgsn_names()
        gid_of = {}
        for h, nm in names.items():
            if h in hip_ids:
                gid_of[str(hip_ids[h])] = nm
            elif h in set(st["id"][st["flags"] & 1 == 1].tolist()):
                gid_of[f"HIP {h}"] = nm
        files = []
        for lo, hi in TIERS:
            m = (st["g"] >= lo) & (st["g"] < hi)
            name = f"stars_{len(files)}.bin"
            nst = write_stars({k: v[m] for k, v in st.items()}, OUT / name)
            files.append({"file": name, "n": nst, "g_range": [lo, hi]})
        man["stars"] = {"files": files, "epoch": epoch, "release": rel, "g_limit": G_STARS, "names": gid_of,
                        "hipparcos_fit": fit, "n_hipparcos_only": int((st["flags"] & 1).sum()),
                        "layout": write_stars.__doc__.split(": ", 1)[1],
                        "flags": {"1": "Hipparcos astrometry (no Gaia match)", "2": "colour from Hipparcos B-V",
                                  "4": "G from Hipparcos V", "8": "no colour (drawn at the solar colour)"},
                        "source": f"Gaia {rel} gaia_source (G < {G_STARS:g}); Hipparcos (ESA 1997; van Leeuwen 2007); IAU WGSN names",
                        "tag": "measured"}

    if args.stage in ("all", "glow"):
        t = fetch_glow(rel)
        L, C, stats = build_glow(t, lut)
        write_glow(L, C, OUT / "glow.bin")
        man["glow"] = {"file": "glow.bin", "width": L.shape[1], "height": L.shape[0], "log_range": [-9, -1],
                       "bp_rp_range": [float(LUT_C[0]), float(LUT_C[-1])], "release": rel, **stats,
                       "source": f"Gaia {rel}: summed G/BP/RP flux of sources with G >= {G_STARS:g} per HEALPix order {HPX_ORDER}",
                       "missing": "nebular emission, unresolved galaxies, zodiacal light, airglow; incomplete in the most crowded bulge fields",
                       "tag": "measured"}

    man["generated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    man["script"] = "scripts/infra/export_viewer.py"
    mpath.write_text(json.dumps(man, separators=(",", ":")), encoding="utf-8")
    print("wrote", mpath)


if __name__ == "__main__":
    main()
