"""Export the data for the 3D explorer (/explore/): catalogued stars and planetary systems as places.

    near   the Gaia Catalogue of Nearby Stars (Gaia Collaboration, Smart+ 2021; VizieR J/A+A/649/A6/table1c):
           every star GCNS places within 100 pc, at its distance-posterior median (Galactic x, y, z), with the
           16-84 % range kept as a relative error. Plus the bright stars Gaia lacks (Hipparcos-only rows of the /sky/
           star layer) within 100 pc, at 1/parallax.
    far    the /sky/ star layer (Gaia DR3 + Hipparcos to G < 9) beyond 100 pc with parallax / error > 5, at
           1/parallax (a fine estimator at that precision; the error bar is drawn as a line-of-sight smear).
    systems  NASA Exoplanet Archive `pscomppars` (one composite row per planet; each value from one reference,
           some computed by the archive): every host with a distance, its star and planets.
    objects  our programme objects (site/src/data/sky.json) placed at their Gaia DR3 parallax distance.
    bg     the /sky/ stars whose parallax is too weak to place (parallax / error <= 5): kept as directions, drawn only
           near the Solar System (the merged sky/explorer fades them out as you leave).
    motion  space velocities relative to the Sun, for every star: proper motion (GCNS / the /sky/ layer) times
           distance, plus the radial velocity where one is measured (GCNS RV column; Gaia DR3 for the far layer,
           data/explorer/sky_rv.npz, joined on GAVO's TAP). Without one the radial part is zero and the star is
           flagged, so the page can say so.
    constellations  IAU figure lines (d3-celestial, BSD-3, Olaf Frohn after the IAU charts), each vertex tied to
           the catalogue star within 0.4 deg, brightest first, so the figures distort in 3D as they should.

Absolute magnitudes M_G = G + 5 log10(parallax / 100 mas) are NOT corrected for dust; within 100 pc that is
negligible, beyond it the far layer's stars are drawn somewhat too faint and too red. Colours and brightness use the
/sky/ viewer's Gaia XP calibration (site/public/viewer/manifest.json), so the explorer seen from the Sun is the /sky/
sky.

Output: site/public/explorer/{manifest.json, near.bin, far.bin, near_ids.bin, far_ids.bin, systems.json}.
Raw downloads are cached in data/explorer/ (git-ignored).

    python scripts/infra/export_explorer.py
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "explorer"
OUT = ROOT / "site" / "public" / "explorer"
VIEWER = ROOT / "site" / "public" / "viewer"
GAL = np.array([[-0.0548755604, -0.8734370902, -0.4838350155],
                [0.4941094279, -0.44482963, 0.7469822445],
                [-0.867666149, -0.1980763734, 0.4559837762]])
SCALE = {"near": 0.005, "far": 0.1}            # pc per int16 step: +-164 pc and +-3.3 kpc
F_WD, F_HIP, F_HOST, F_NAMED, F_NOCOL, F_RV, F_HIPPLX = 1, 2, 4, 8, 16, 64, 128
V_STEP = 0.1                                   # km/s per int16 velocity step
K_PM = 4.740470446e-3                          # km/s per (mas/yr * pc)


def velocity(ra, dec, d, pmra, pmdec, rv):
    """Heliocentric space velocity, Galactic Cartesian km/s; rv NaN -> radial part 0."""
    a, dd = np.radians(ra), np.radians(dec)
    ea = np.stack([-np.sin(a), np.cos(a), np.zeros_like(a)])
    ed = np.stack([-np.sin(dd) * np.cos(a), -np.sin(dd) * np.sin(a), np.cos(dd)])
    p = np.stack([np.cos(dd) * np.cos(a), np.cos(dd) * np.sin(a), np.sin(dd)])
    vt = K_PM * np.asarray(d) * (np.nan_to_num(pmra) * ea + np.nan_to_num(pmdec) * ed)
    v = vt + np.nan_to_num(rv) * p
    return (GAL @ v).T


def gal_xyz(ra, dec, d):
    ra, dec = np.radians(ra), np.radians(dec)
    v = np.stack([np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)])
    return (GAL @ v).T * np.asarray(d)[:, None]


# ------------------------------------------------------------------------------------------- sources
def gcns():
    f = RAW / "gcns_table1c.npz"
    if f.exists():
        return dict(np.load(f))
    from astroquery.vizier import Vizier
    cols = ["GaiaEDR3", "RA_ICRS", "DE_ICRS", "Plx", "e_Plx", "Gmag", "BPmag", "RPmag", "WDprob",
            "Dist16", "Dist50", "Dist84", "xcoord50", "ycoord50", "zcoord50"]
    v = Vizier(columns=cols, row_limit=-1, timeout=900)
    v.VIZIER_SERVER = "vizier.cfa.harvard.edu"           # CDS was timing out (2026-11-30)
    t = v.get_catalogs("J/A+A/649/A6/table1c")[0]
    d = {c: np.ma.filled(np.ma.asarray(t[c], dtype=float), np.nan) for c in cols if c != "GaiaEDR3"}
    d["id"] = np.asarray(t["GaiaEDR3"], np.int64)
    RAW.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(f, **d)
    return d


def gcns_motion(ids):
    """pmRA, pmDE, RV for GCNS rows, in the order of `ids` (the cache is a separate download, matched by id)."""
    f = RAW / "gcns_motion.npz"
    if not f.exists():
        from astroquery.vizier import Vizier
        cols = ["GaiaEDR3", "pmRA", "pmDE", "RV", "e_RV"]
        v = Vizier(columns=cols, row_limit=-1, timeout=1800)
        v.VIZIER_SERVER = "vizier.cfa.harvard.edu"
        t = v.get_catalogs("J/A+A/649/A6/table1c")[0]
        d = {c: np.ma.filled(np.ma.asarray(t[c], dtype=float), np.nan) for c in cols if c != "GaiaEDR3"}
        d["id"] = np.asarray(t["GaiaEDR3"], np.int64)
        np.savez_compressed(f, **d)
    z = dict(np.load(f))
    order = {int(i): k for k, i in enumerate(z["id"])}
    idx = np.array([order.get(int(i), -1) for i in ids])
    get = lambda c: np.where(idx >= 0, z[c][np.maximum(idx, 0)], np.nan)
    return get("pmRA"), get("pmDE"), get("RV")


def hipparcos2():
    """Hipparcos, the new reduction (van Leeuwen 2007; VizieR I/311/hip2), cached."""
    f = RAW / "hip2.npz"
    if not f.exists():
        from astroquery.vizier import Vizier
        v = Vizier(columns=["HIP", "RArad", "DErad", "Plx", "e_Plx", "pmRA", "pmDE", "Hpmag", "B-V"], row_limit=-1, timeout=600)
        v.VIZIER_SERVER = "vizier.cfa.harvard.edu"
        t = v.get_catalogs("I/311/hip2")[0]
        np.savez_compressed(f, **{c.replace("-", "_"): np.ma.filled(np.ma.asarray(t[c], dtype=float), np.nan) for c in t.colnames})
    z = dict(np.load(f))
    z["RArad"], z["DErad"] = np.radians(z["RArad"]), np.radians(z["DErad"])     # VizieR serves these in degrees
    return z


def sky_rv(sky):
    """Gaia DR3 radial velocities for the /sky/ layer's Gaia stars: a source_id join on GAVO's TAP (gaia.dr3lite).
    CSV output, because astropy's VOTable reader overflows 64-bit ids on Windows (C long is 32 bits there)."""
    f = RAW / "sky_rv.npz"
    if not f.exists():
        import io
        import requests
        from astropy.table import Table
        todo = sky["id"][(sky["flags"] & 4) == 0].astype(np.int64)
        ids, rv = [], []
        for k in range(0, len(todo), 30000):
            buf = io.BytesIO()
            Table({"sid": todo[k:k + 30000]}).write(buf, format="votable")
            q = ("select u.sid, g.radial_velocity from tap_upload.t as u join gaia.dr3lite as g "
                 "on g.source_id = u.sid where g.radial_velocity is not null")
            r = requests.post("https://dc.g-vo.org/tap/sync", data={"REQUEST": "doQuery", "LANG": "ADQL", "QUERY": q,
                              "RESPONSEFORMAT": "csv", "MAXREC": "30010", "UPLOAD": "t,param:t"},
                              files={"t": ("t.xml", buf.getvalue())}, timeout=600)
            r.raise_for_status()
            rows = [ln.split(",") for ln in r.text.strip().splitlines()[1:]]
            ids += [int(a) for a, _ in rows]
            rv += [float(b) for _, b in rows]
        np.savez_compressed(f, id=np.array(ids, np.int64), rv=np.array(rv), e_rv=np.full(len(rv), np.nan))
    z = np.load(f)
    return {int(i): float(v) for i, v in zip(z["id"], z["rv"]) if np.isfinite(v)}


def wgsn():
    """IAU WGSN star names with J2000 positions and V (cached): [(name, ra, dec, V)]."""
    f = RAW / "IAU-CSN.txt"
    if not f.exists():
        import requests
        f.write_text(requests.get("https://www.pas.rochester.edu/~emamajek/WGSN/IAU-CSN.txt", timeout=60).content.decode("utf-8"), encoding="utf-8")
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line[0] in "#$":
            continue
        fl = line.split()
        d = next((i for i, x in enumerate(fl) if len(x) == 10 and x[4] == "-" and x[7] == "-" and x[:4].isdigit()), None)
        if d is None or d < 5:
            continue
        try:
            ra, dec = float(fl[d - 2]), float(fl[d - 1])
            v = next((float(x) for x in fl[d - 7:d - 2] if x.replace(".", "", 1).replace("-", "", 1).isdigit() and "." in x), None)
        except ValueError:
            continue
        out.append((line[:18].strip(), ra, dec, v))
    return out


def sky_layer():
    """The /sky/ star layer (export_viewer.py format): id, ra, dec, pmra, pmdec, plx, g, bp_rp, eplx, flags."""
    man = json.loads((VIEWER / "manifest.json").read_text(encoding="utf-8"))
    parts = []
    for fi in man["stars"]["files"]:
        b = (VIEWER / fi["file"]).read_bytes()
        n, o = fi["n"], 0
        def take(dt, size):
            nonlocal o
            a = np.frombuffer(b, dt, n, o); o += n * size
            return a
        r = {"id": take("<i8", 8)}
        for k in ("ra", "dec", "pmra", "pmdec", "plx"):
            r[k] = take("<f4", 4).astype(float)
        r["g"] = (take("<u2", 2).astype(float) - 2000) / 1000
        r["c"] = take("<i2", 2).astype(float) / 1000
        r["eplx"] = take("<u2", 2).astype(float) / 100
        r["flags"] = take("<u1", 1)
        parts.append(r)
    out = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    return out, man


def exoplanets():
    f = RAW / "pscomppars.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    import requests
    cols = ("pl_name,hostname,gaia_dr3_id,ra,dec,sy_dist,sy_disterr1,sy_disterr2,sy_snum,sy_pnum,sy_gaiamag,"
            "st_teff,st_rad,st_mass,st_lum,st_spectype,pl_orbper,pl_orbsmax,pl_orbsmaxerr1,pl_orbsmaxerr2,pl_orbeccen,"
            "pl_orbincl,pl_orblper,pl_tranmid,pl_rade,pl_bmasse,pl_bmassprov,pl_eqt,discoverymethod,disc_year,"
            "pl_controv_flag")
    r = requests.get("https://exoplanetarchive.ipac.caltech.edu/TAP/sync",
                     params={"query": f"select {cols} from pscomppars", "format": "json"}, timeout=300)
    r.raise_for_status()
    rows = r.json()
    RAW.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rows), encoding="utf-8")
    return rows


def object_distances(objs):
    """Gaia DR3 parallax for each programme object (nearest source within 2", brightest if several)."""
    f = RAW / "objects_plx.json"
    have = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    todo = [o for o in objs if o["name"] not in have]
    if todo:
        # VizieR's copy of Gaia DR3 (I/355/gaiadr3) on the CfA mirror: the ESA archive is unreliable around releases
        from astroquery.vizier import Vizier
        from astropy.coordinates import SkyCoord
        import astropy.units as u
        v = Vizier(columns=["Source", "Plx", "e_Plx", "Gmag", "BP-RP"], row_limit=20, timeout=120)
        v.VIZIER_SERVER = "vizier.cfa.harvard.edu"
        for o in todo:
            r = v.query_region(SkyCoord(o["ra"], o["dec"], unit="deg"), radius=2 * u.arcsec, catalog="I/355/gaiadr3")
            if not r or not len(r[0]):
                have[o["name"]] = None
                continue
            t = r[0]
            t.sort("Gmag")
            val = lambda k: None if np.ma.is_masked(t[k][0]) else float(t[k][0])
            have[o["name"]] = {"parallax": val("Plx"), "parallax_error": val("e_Plx"), "phot_g_mean_mag": val("Gmag"),
                               "bp_rp": val("BP-RP"), "source_id": int(t["Source"][0])}
        RAW.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(have, indent=1), encoding="utf-8")
    return have


# ------------------------------------------------------------------------------------------- build
def pack(name, xyz, mg, c, rel, flags, ids, vel):
    s = SCALE[name]
    (OUT / f"{name}_vel.bin").write_bytes(np.round(np.clip(np.nan_to_num(vel) / V_STEP, -32767, 32767)).astype("<i2").T.copy().tobytes())
    q = np.clip(np.round(xyz / s), -32767, 32767).astype("<i2")
    with open(OUT / f"{name}.bin", "wb") as fh:
        for k in range(3):
            fh.write(np.ascontiguousarray(q[:, k]).tobytes())
        fh.write(np.round(np.clip(mg, -12, 30) * 1000).astype("<i2").tobytes())
        fh.write(np.round(np.clip(c, -1, 6) * 1000).astype("<i2").tobytes())
        fh.write(np.round(np.clip(rel, 0, 0.255) * 1000).astype("<u1").tobytes())
        fh.write(np.asarray(flags, "<u1").tobytes())
    (OUT / f"{name}_ids.bin").write_bytes(np.asarray(ids, "<i8").tobytes())
    return {"file": f"{name}.bin", "ids": f"{name}_ids.bin", "vel": f"{name}_vel.bin", "n": int(len(mg)), "scale_pc": s}


def constellations(near, far, bg):
    """IAU figure lines; each vertex -> (layer, index) of the brightest catalogue star within 0.4 deg (G < 7)."""
    lines = json.loads((RAW / "d3c_constellations.lines.json").read_text(encoding="utf-8"))
    meta = {f["id"]: f["properties"] for f in json.loads((RAW / "d3c_constellations.json").read_text(encoding="utf-8"))["features"]}
    pools = []
    for li, (L, isbg) in enumerate(((near, False), (far, False), (bg, True))):
        if isbg:
            ra, de, gm = bg["ra"], bg["dec"], bg["g"]
            u = np.stack([np.cos(np.radians(de)) * np.cos(np.radians(ra)), np.cos(np.radians(de)) * np.sin(np.radians(ra)), np.sin(np.radians(de))], 1)
        else:
            d = np.linalg.norm(L["xyz"], axis=1)
            gm = L["mg"] + 5 * np.log10(np.maximum(d, 1e-3)) - 5
            u = (GAL.T @ (L["xyz"] / np.maximum(d, 1e-9)[:, None]).T).T            # back to ICRS
        keep = gm < 7
        pools.append((li, np.nonzero(keep)[0], u[keep], gm[keep]))
    def find(ra, dec):
        v = np.array([math.cos(math.radians(dec)) * math.cos(math.radians(ra)), math.cos(math.radians(dec)) * math.sin(math.radians(ra)), math.sin(math.radians(dec))])
        best = None
        for li, idx, u, gm in pools:
            sep = np.degrees(np.arccos(np.clip(u @ v, -1, 1)))
            ok = np.nonzero(sep < 0.4)[0]
            for k in ok:
                score = gm[k] + 2 * sep[k]
                if best is None or score < best[0]:
                    best = (score, li, int(idx[k]))
        return best
    out, missed, total = [], 0, 0
    for f in lines["features"]:
        segs = []
        for path in f["geometry"]["coordinates"]:
            pts = [find(ra % 360, dec) for ra, dec in path]
            for a, b in zip(pts, pts[1:]):
                total += 1
                if a and b:
                    segs.append([a[1], a[2], b[1], b[2]])
                else:
                    missed += 1
        out.append({"id": f["id"], "name": meta.get(f["id"], {}).get("name", f["id"]), "segs": segs})
    print(f"constellations: {total - missed}/{total} segments tied to catalogue stars")
    return {"layers": ["near", "far", "bg"], "figures": out}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sky, vman = sky_layer()
    names = vman["stars"]["names"]

    # ---- near: GCNS
    g = gcns()
    ok = np.isfinite(g["Dist50"]) & np.isfinite(g["Gmag"])
    g = {k: v[ok] for k, v in g.items()}
    xyz_n = np.stack([g["xcoord50"], g["ycoord50"], g["zcoord50"]], 1)
    d50 = g["Dist50"] / 1000 if np.nanmedian(g["Dist50"]) > 500 else g["Dist50"]   # pc (VizieR gives pc)
    mg_n = g["Gmag"] + 5 * np.log10(np.where(g["Plx"] > 0, g["Plx"], 1000 / d50) / 100)
    c_n = g["BPmag"] - g["RPmag"]
    rel_n = (g["Dist84"] - g["Dist16"]) / (2 * g["Dist50"])
    fl_n = np.where(g["WDprob"] > 0.5, F_WD, 0).astype(np.uint8)
    nocol = ~np.isfinite(c_n)
    c_n[nocol] = vman["colour"]["white_bp_rp"]; fl_n[nocol] |= F_NOCOL
    ids_n = g["id"]
    pmra_n, pmde_n, rv_n = gcns_motion(ids_n)
    gal_d = np.hypot(np.hypot(g["xcoord50"], g["ycoord50"]), g["zcoord50"])
    vel_n = velocity(g["RA_ICRS"], g["DE_ICRS"], gal_d, pmra_n, pmde_n, rv_n)
    fl_n[np.isfinite(rv_n)] |= F_RV

    # ---- the bright stars Gaia lacks (Hipparcos-only in the /sky/ layer), within 100 pc
    hip = (sky["flags"] & 4 > 0) & (sky["plx"] > 10)
    d_h = 1000 / sky["plx"][hip]
    xyz_h = gal_xyz(sky["ra"][hip], sky["dec"][hip], d_h)
    mg_h = sky["g"][hip] + 5 * np.log10(sky["plx"][hip] / 100)
    rel_h = sky["eplx"][hip] / sky["plx"][hip]
    ids_h = -sky["id"][hip]                                  # negative = HIP number
    vel_h = velocity(sky["ra"][hip], sky["dec"][hip], d_h, sky["pmra"][hip], sky["pmdec"][hip], np.full(hip.sum(), np.nan))
    near = dict(xyz=np.concatenate([xyz_n, xyz_h]), mg=np.concatenate([mg_n, mg_h]),
                c=np.concatenate([c_n, sky["c"][hip]]), rel=np.concatenate([rel_n, rel_h]),
                flags=np.concatenate([fl_n, np.full(hip.sum(), F_HIP, np.uint8)]), ids=np.concatenate([ids_n, ids_h]),
                vel=np.concatenate([vel_n, vel_h]))

    # ---- far: the /sky/ layer beyond 100 pc with a good parallax
    far_m = (sky["plx"] > 0) & (sky["plx"] <= 10) & (sky["plx"] / np.where(sky["eplx"] > 0, sky["eplx"], np.inf) > 5)
    d_f = 1000 / sky["plx"][far_m]
    rvs = sky_rv(sky)
    rv_f = np.array([rvs.get(int(i), np.nan) if not (fl & 4) else np.nan for i, fl in zip(sky["id"][far_m], sky["flags"][far_m])])
    far = dict(xyz=gal_xyz(sky["ra"][far_m], sky["dec"][far_m], d_f), mg=sky["g"][far_m] + 5 * np.log10(sky["plx"][far_m] / 100),
               c=sky["c"][far_m], rel=sky["eplx"][far_m] / sky["plx"][far_m],
               flags=(np.where(sky["flags"][far_m] & 4 > 0, F_HIP, 0) | np.where(np.isfinite(rv_f), F_RV, 0)).astype(np.uint8),
               ids=np.where(sky["flags"][far_m] & 4 > 0, -sky["id"][far_m], sky["id"][far_m]),
               vel=velocity(sky["ra"][far_m], sky["dec"][far_m], d_f, sky["pmra"][far_m], sky["pmdec"][far_m], rv_f))

    # ---- background: the /sky/ stars with no usable distance, kept as directions (drawn near the Solar System only)
    bg_m = ~((sky["plx"] > 0) & (sky["plx"] / np.where(sky["eplx"] > 0, sky["eplx"], np.inf) > 5))
    # Gaia's parallaxes fail for many of the brightest stars; Hipparcos (van Leeuwen 2007) measured most of them well.
    # Place those (parallax/error > 5) at their Hipparcos distance and flag it.
    hip2 = hipparcos2()
    hu = np.stack([np.cos(hip2["DErad"]) * np.cos(hip2["RArad"]), np.cos(hip2["DErad"]) * np.sin(hip2["RArad"]), np.sin(hip2["DErad"])], 1)
    promote = []
    for j in np.nonzero(bg_m)[0]:
        w = np.array([math.cos(math.radians(sky["dec"][j])) * math.cos(math.radians(sky["ra"][j])),
                      math.cos(math.radians(sky["dec"][j])) * math.sin(math.radians(sky["ra"][j])), math.sin(math.radians(sky["dec"][j]))])
        sep = np.degrees(np.arccos(np.clip(hu @ w, -1, 1))) * 60
        k = np.nonzero((sep < 1.0) & (np.abs(hip2["Hpmag"] - sky["g"][j]) < 1.5))[0]
        if not len(k):
            continue
        k = k[np.argmin(sep[k])]
        if hip2["Plx"][k] > 0 and hip2["Plx"][k] / hip2["e_Plx"][k] > 5:
            promote.append((j, k))
    for j, k in promote:
        bg_m[j] = False
        pl, epl = hip2["Plx"][k], hip2["e_Plx"][k]
        d = 1000 / pl
        sid = int(sky["id"][j])
        L = near if d <= 100 else far
        rv = rvs.get(sid, np.nan) if not (sky["flags"][j] & 4) else np.nan
        L["xyz"] = np.vstack([L["xyz"], gal_xyz(np.array([sky["ra"][j]]), np.array([sky["dec"][j]]), np.array([d]))])
        L["mg"] = np.append(L["mg"], sky["g"][j] + 5 * np.log10(pl / 100))
        L["c"] = np.append(L["c"], sky["c"][j])
        L["rel"] = np.append(L["rel"], epl / pl)
        L["flags"] = np.append(L["flags"], np.uint8(F_HIPPLX | (F_HIP if sky["flags"][j] & 4 else 0) | (F_RV if np.isfinite(rv) else 0)))
        L["ids"] = np.append(L["ids"], -sid if sky["flags"][j] & 4 else sid)
        L["vel"] = np.vstack([L["vel"], velocity(np.array([sky["ra"][j]]), np.array([sky["dec"][j]]), np.array([d]),
                                                 np.array([hip2["pmRA"][k]]), np.array([hip2["pmDE"][k]]), np.array([rv]))])
    print(f"placed from Hipparcos: {len(promote)} of {int(bg_m.sum()) + len(promote)} stars Gaia could not place")
    bg = {k: sky[k][bg_m] for k in ("ra", "dec", "pmra", "pmdec", "g", "c", "plx", "eplx", "flags")}
    bg["ids"] = np.where(bg["flags"] & 4 > 0, -sky["id"][bg_m], sky["id"][bg_m])
    with open(OUT / "bg.bin", "wb") as fh:
        for k in ("ra", "dec", "pmra", "pmdec", "g", "c", "plx", "eplx"):
            fh.write(np.asarray(bg[k], "<f4").tobytes())
        fh.write(np.asarray(bg["ids"], "<i8").tobytes())
    bg_info = {"file": "bg.bin", "n": int(bg_m.sum()), "epoch": vman["stars"]["epoch"],
               "layout": "float32 ra, dec (deg), pmra, pmdec (mas/yr), G, BP-RP, parallax, parallax error (mas); int64 id (negative = HIP)"}

    # ---- names (IAU WGSN, keyed like the /sky/ manifest: Gaia id or "HIP n")
    def key(i):
        return f"HIP {-i}" if i < 0 else str(i)
    named = []
    for layer, L in (("near", near), ("far", far), ("bg", bg)):
        for j, i in enumerate(L["ids"]):
            nm = names.get(key(int(i)))
            if nm:
                if layer != "bg":
                    L["flags"][j] |= F_NAMED
                named.append({"name": nm, "layer": layer, "i": j})

    # positional match for the IAU names the /sky/ export missed (its Hipparcos cross-match skips many of the
    # brightest stars): the brightest catalogue star within 1 arcmin, its G within 1.5 mag of the name's V
    have = {x["name"] for x in named}
    pools = []
    for layer, L in (("near", near), ("far", far), ("bg", bg)):
        if layer == "bg":
            u = np.stack([np.cos(np.radians(bg["dec"])) * np.cos(np.radians(bg["ra"])), np.cos(np.radians(bg["dec"])) * np.sin(np.radians(bg["ra"])), np.sin(np.radians(bg["dec"]))], 1)
            gm = bg["g"]
        else:
            dd = np.linalg.norm(L["xyz"], axis=1)
            u = (GAL.T @ (L["xyz"] / np.maximum(dd, 1e-9)[:, None]).T).T
            gm = L["mg"] + 5 * np.log10(np.maximum(dd, 1e-3)) - 5
        k = gm < 8
        pools.append((layer, np.nonzero(k)[0], u[k], gm[k]))
    added = 0
    for nm, ra, dec, v in wgsn():
        if nm in have:
            continue
        w = np.array([math.cos(math.radians(dec)) * math.cos(math.radians(ra)), math.cos(math.radians(dec)) * math.sin(math.radians(ra)), math.sin(math.radians(dec))])
        best = None
        for layer, idx, u, gm in pools:
            sep = np.degrees(np.arccos(np.clip(u @ w, -1, 1))) * 60
            for j in np.nonzero(sep < 1.0)[0]:
                if v is not None and abs(gm[j] - v) > 1.5:
                    continue
                if best is None or gm[j] < best[0]:
                    best = (gm[j], layer, int(idx[j]))
        if best:
            named.append({"name": nm, "layer": best[1], "i": best[2]})
            if best[1] != "bg":
                (near if best[1] == "near" else far)["flags"][best[2]] |= F_NAMED
            have.add(nm); added += 1
    print(f"names: {len(named)} ({added} by position)")

    # ---- systems
    rows = exoplanets()
    by_host = {}
    for r in rows:
        if r.get("sy_dist") is None or r.get("ra") is None:
            continue
        by_host.setdefault(r["hostname"], []).append(r)
    gid = {}
    for layer, L in (("near", near), ("far", far)):
        for j, i in enumerate(L["ids"]):
            if i > 0:
                gid[int(i)] = (layer, j)
    systems = []
    linked = 0
    for host, pls in sorted(by_host.items()):
        r0 = pls[0]
        d = float(r0["sy_dist"])
        xyz = gal_xyz(np.array([r0["ra"]]), np.array([r0["dec"]]), np.array([d]))[0]
        star = None
        gd = r0.get("gaia_dr3_id") or ""
        try:
            star = gid.get(int(str(gd).split()[-1]))
        except (ValueError, IndexError):           # no Gaia DR3 id in the archive row
            star = None
        if star:
            linked += 1
            layer, j = star
            L = near if layer == "near" else far
            L["flags"][j] |= F_HOST
            sc = SCALE[layer]                                # exactly where its star is drawn (quantised)
            xyz = np.clip(np.round(L["xyz"][j] / sc), -32767, 32767) * sc
        planets = []
        for r in sorted(pls, key=lambda r: (r.get("pl_orbsmax") or 1e9)):
            planets.append({k: r.get(k) for k in ("pl_name", "pl_orbper", "pl_orbsmax", "pl_orbsmaxerr1", "pl_orbsmaxerr2",
                                                  "pl_orbeccen", "pl_orbincl", "pl_orblper", "pl_tranmid", "pl_rade",
                                                  "pl_bmasse", "pl_bmassprov", "pl_eqt", "discoverymethod", "disc_year",
                                                  "pl_controv_flag")})
        systems.append({"host": host, "xyz": [round(float(v), 4) for v in xyz], "d": d,
                        "d_err": [r0.get("sy_disterr2"), r0.get("sy_disterr1")], "ra": r0["ra"], "dec": r0["dec"],
                        "star": {k: r0.get(k) for k in ("st_teff", "st_rad", "st_mass", "st_lum", "st_spectype", "sy_snum", "sy_gaiamag")},
                        "gaia": star, "planets": planets})

    # ---- our programme objects
    sky_json = json.loads((ROOT / "site" / "src" / "data" / "sky.json").read_text(encoding="utf-8"))
    plx = object_distances(sky_json["objects"])
    objects, unplaced = [], []
    for o in sky_json["objects"]:
        p = plx.get(o["name"])
        if not p or not p.get("parallax") or p["parallax"] <= 0 or not p.get("parallax_error"):
            unplaced.append({"name": o["name"], "link": o["link"], "why": "no Gaia DR3 parallax"})
            continue
        if p["parallax"] / p["parallax_error"] < 5:          # 1/parallax is biased and the range unbounded below this
            unplaced.append({"name": o["name"], "link": o["link"],
                             "why": f"parallax {p['parallax']:.3f} +- {p['parallax_error']:.3f} mas (S/N {p['parallax'] / p['parallax_error']:.1f}): too uncertain to place"})
            continue
        d = 1000 / p["parallax"]
        objects.append({"name": o["name"], "link": o["link"], "note": o["note"], "d": round(d, 1),
                        "rel": round(p["parallax_error"] / p["parallax"], 3), "plx": p["parallax"], "plx_err": p["parallax_error"],
                        "xyz": [round(float(v), 3) for v in gal_xyz(np.array([o["ra"]]), np.array([o["dec"]]), np.array([d]))[0]]})

    man = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "script": "scripts/infra/export_explorer.py",
        "frame": "Galactic Cartesian, pc: x toward the Galactic centre, y toward l = 90 deg, z toward the north Galactic pole; Sun at the origin",
        "near": pack("near", near["xyz"], near["mg"], near["c"], near["rel"], near["flags"], near["ids"], near["vel"]),
        "far": pack("far", far["xyz"], far["mg"], far["c"], far["rel"], far["flags"], far["ids"], far["vel"]),
        "bg": bg_info,
        "motion": {"epoch": 2016.0, "vel_step_kms": V_STEP, "frame": "heliocentric (the Sun at rest at the origin)",
                   "n_rv": {"near": int((near["flags"] & F_RV > 0).sum()), "far": int((far["flags"] & F_RV > 0).sum())}},
        "constellations": constellations(near, far, bg),
        "flags": {"wd": F_WD, "hipparcos": F_HIP, "host": F_HOST, "named": F_NAMED, "no_colour": F_NOCOL, "rv": F_RV, "hip_parallax": F_HIPPLX},
        "names": named,
        "systems": {"file": "systems.json", "n_systems": len(systems), "n_planets": sum(len(s["planets"]) for s in systems),
                    "linked_to_gaia_star": linked},
        "objects": objects,
        "unplaced": unplaced,
        "sources": {
            "near": "Gaia Catalogue of Nearby Stars (Gaia Collaboration, Smart et al. 2021, A&A 649, A6; VizieR J/A+A/649/A6/table1c), distance-posterior medians; plus Hipparcos (ESA 1997 / van Leeuwen 2007) for bright stars Gaia lacks",
            "far": "Gaia DR3 and Hipparcos stars to G < 9 (the /sky/ layer) with parallax/error > 5, at 1/parallax",
            "hip_parallax": "Hipparcos, new reduction (van Leeuwen 2007, VizieR I/311/hip2): distances for bright stars whose Gaia parallax fails",
            "systems": "NASA Exoplanet Archive, Planetary Systems Composite Parameters (pscomppars), retrieved " + datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "objects": "Gaia DR3 parallaxes",
            "motion": "GCNS proper motions and radial velocities (table1c); Gaia DR3 proper motions and radial velocities for the far layer (GAVO TAP, gaia.dr3lite); Hipparcos proper motions",
            "constellations": "IAU constellation figures as drawn by d3-celestial (Olaf Frohn, BSD-3-Clause), vertices matched to catalogue stars",
            "colour": "the /sky/ viewer's Gaia XP calibration",
        },
        "caveats": ["absolute magnitudes are not corrected for dust (negligible within 100 pc; far stars drawn too faint and red)",
                    "planet orbit orientation on the sky (longitude of the node) is not measured for most planets and is drawn at 0",
                    "planet positions along their orbits are measured only where a transit time exists"],
    }
    def lean(x):                                             # drop nulls, keep 6 significant figures
        if isinstance(x, dict):
            return {k: lean(v) for k, v in x.items() if v is not None and v != ""}
        if isinstance(x, list):
            return [lean(v) for v in x]
        if isinstance(x, float):
            return float(f"{x:.6g}")
        return x
    # planets as rows under one key list (the keys were most of the bytes); the explorer rebuilds the objects
    PK = list(systems[0]["planets"][0].keys())
    packed = {"planet_keys": PK, "systems": [lean({**sy, "planets": [[pl[k] for k in PK] for pl in sy["planets"]]})
                                              for sy in systems]}
    for sy in packed["systems"]:
        sy["planets"] = [[float(f"{v:.6g}") if isinstance(v, float) else v for v in row] for row in sy["planets"]]
    (OUT / "systems.json").write_text(json.dumps(packed, separators=(",", ":")), encoding="utf-8")
    (OUT / "manifest.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    kb = sum(p.stat().st_size for p in OUT.iterdir()) / 1024
    print(f"near {man['near']['n']:,}  far {man['far']['n']:,}  systems {len(systems):,} "
          f"({man['systems']['n_planets']:,} planets, {linked:,} on a Gaia star)  objects {len(objects)}  "
          f"named {len(named)}  {kb:,.0f} kB -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
