"""Gaia release-day pull (written for DR4, 2 Dec 2026): find the newest release, then pull epoch photometry and
astrometry for every P2 target in one go.

    python scripts/novae/gaia_release_pull.py             # newest gaiadrN on the archive
    python scripts/novae/gaia_release_pull.py --discover  # just list the new release's tables (do this first on DR4 day)

For each target: cone search in <rel>.gaia_source (5", brightest match), keep the astrometry row, then datalink
EPOCH_PHOTOMETRY (anonymous limit: 50 ids per request; we send one). Writes data/gaia/<rel>/<slug>_epoch.ecsv and
<slug>_source.ecsv plus data/gaia/<rel>/manifest.json. The G/BP/RP column names follow the DR3 datamodel that
celestrium.novae.tcrb.load_gaia_epoch reads. If DR4 renames them, the script prints the columns it got and
stops rather than guessing.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
TAP = "https://gea.esac.esa.int/tap-server/tap"
DATALINK = "https://gea.esac.esa.int/data-server/data"
TARGETS = {  # slug: SIMBAD name (resolved at run time; coordinates moved to the release epoch by the cone radius)
    "tcrb": "T CrB", "rs_oph": "RS Oph", "v3890_sgr": "V3890 Sgr", "v745_sco": "V745 Sco", "su_lyn": "SU Lyn",
    "v347_nor": "V347 Nor", "de_cir": "DE Cir", "v407_cyg": "V407 Cyg", "rt_cru": "RT Cru",
}
DR3_COLS = {"g_transit_time", "g_transit_mag", "bp_obs_time", "bp_mag", "rp_obs_time", "rp_mag"}


def archive_state() -> str:
    """'open', 'busy' or 'closed'. Before a release the archive serves an HTML splash page in place of TAP results
    (seen 2026-11-27); on release day it answers with an HTML 'SERVICE ERROR - 429' page when the anonymous job queue
    (50 jobs, shared by every anonymous user) is full (seen 2026-12-02)."""
    try:
        r = requests.get(TAP + "/sync", timeout=30, params={"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv",
                                                           "QUERY": "SELECT TOP 1 source_id FROM gaiadr3.gaia_source"})
    except requests.RequestException:
        return "closed"
    if r.ok and r.text.lstrip().startswith("source_id"):
        return "open"
    return "busy" if r.status_code == 429 or "429" in r.text or "maximum number of jobs" in r.text else "closed"


def archive_open() -> bool:
    return archive_state() == "open"


def newest(svc) -> str:
    names = [str(r["table_name"]) for r in svc.search("SELECT table_name FROM tap_schema.tables")]
    rel = sorted({int(m.group(1)) for t in names if (m := re.match(r"gaiadr(\d+)\.gaia_source$", t))})
    return f"gaiadr{rel[-1]}", names


WANT = ("ASTROMETRY", "RADIAL_VELOCITY", "RV")      # substrings of the DataLink retrieval types we fetch
GUESS = ["EPOCH_ASTROMETRY", "EPOCH_RADIAL_VELOCITY", "EPOCH_RV"]


def extra_types(rel: str, sid: int) -> list:
    """Retrieval types for this source from the DataLink links endpoint, filtered to astrometry and RVs."""
    try:
        r = requests.get(DATALINK.replace("/data", "/datalink/links"), timeout=60,
                         params={"ID": f"Gaia DR{rel[6:]} {sid}"})
        found = sorted(set(re.findall(r"RETRIEVAL_TYPE=([A-Z_]+)", r.text)))
        if found:
            return [k for k in found if any(w in k for w in WANT) and "PHOTOMETRY" not in k]
    except requests.RequestException:
        pass
    return GUESS


def datalink_table(kind: str, sid: int, rel: str):
    from astropy.table import Table
    r = requests.post(DATALINK, timeout=(30, 600), data={
        "RETRIEVAL_TYPE": kind, "ID": str(sid), "DATA_STRUCTURE": "INDIVIDUAL", "FORMAT": "csv",
        "RELEASE": f"Gaia DR{rel[6:]}", "USE_ZIP_ALWAYS": "true"})
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        files = z.namelist()
        if not files:
            raise ValueError(f"empty {kind} response")
        return Table.read(io.BytesIO(z.read(files[0])), format="ascii.csv")


def main():
    import pyvo
    from astropy.coordinates import SkyCoord
    from astropy.table import Table
    ap = argparse.ArgumentParser()
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--release")
    a = ap.parse_args()
    state = archive_state()
    if state == "busy":
        sys.exit("Gaia archive is up but its anonymous job queue is full (429). Retry in 15-30 min; don't loop faster.")
    if state != "open":
        sys.exit("Gaia archive is closed (pre-release splash page or down). DR4 opens 2 Dec 2026 12:00 CET; retry then.")
    svc = pyvo.dal.TAPService(TAP)
    rel, names = newest(svc)
    rel = a.release or rel
    print("release:", rel)
    if a.discover:
        for t in sorted(n for n in names if n.startswith(rel + ".")):
            print(" ", t)
        return
    out = ROOT / "data" / "gaia" / rel
    out.mkdir(parents=True, exist_ok=True)
    man = {"release": rel, "pulled": datetime.now(timezone.utc).isoformat(timespec="minutes"), "targets": {}}
    for slug, name in TARGETS.items():
        c = SkyCoord.from_name(name)
        q = (f"SELECT TOP 3 * FROM {rel}.gaia_source WHERE 1=CONTAINS(POINT('ICRS',ra,dec),"
             f"CIRCLE('ICRS',{c.ra.deg},{c.dec.deg},{5/3600})) ORDER BY phot_g_mean_mag")
        src = svc.search(q).to_table()
        if not len(src):
            print(slug, "no match"); man["targets"][slug] = {"match": None}; continue
        src = src[:1]
        sid = int(src["source_id"][0])
        src.write(out / f"{slug}_source.ecsv", overwrite=True)
        r = requests.post(DATALINK, timeout=(30, 600), data={
            "RETRIEVAL_TYPE": "EPOCH_PHOTOMETRY", "ID": str(sid), "DATA_STRUCTURE": "INDIVIDUAL",
            "FORMAT": "csv", "RELEASE": f"Gaia DR{rel[6:]}", "USE_ZIP_ALWAYS": "true"})
        info = {"source_id": sid, "g": float(src["phot_g_mean_mag"][0]),
                "parallax": float(src["parallax"][0]) if "parallax" in src.colnames else None}
        try:
            r.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                files = z.namelist()
                if not files:
                    raise ValueError("empty datalink response (no epoch photometry for this source)")
                t = Table.read(io.BytesIO(z.read(files[0])), format="ascii.csv")
            missing = DR3_COLS - set(t.colnames)
            if missing:
                # keep the raw table and carry on: one renamed column must not cost the other targets
                t.write(out / f"{slug}_epoch_raw.ecsv", overwrite=True)
                info["epoch_columns_differ"] = sorted(missing)
                print(slug, "photometry column names differ from DR3; raw table kept. got:", t.colnames[:40])
            else:
                t.write(out / f"{slug}_epoch.ecsv", overwrite=True)
            info["n_epoch_rows"] = len(t)
        except (requests.HTTPError, ValueError, zipfile.BadZipFile) as exc:
            info["epoch_error"] = str(exc)[:200]
        # New in DR4: epoch astrometry (P4) and epoch radial velocities (P1-P3). Ask DataLink which products this
        # source has, then fetch each one we want; the names are guessed only if the links service is silent.
        for kind in extra_types(rel, sid):
            try:
                t = datalink_table(kind, sid, rel)
                t.write(out / f"{slug}_{kind.lower()}.ecsv", overwrite=True)
                info[f"n_{kind.lower()}"] = len(t)
                info[f"cols_{kind.lower()}"] = t.colnames[:30]
            except (requests.RequestException, ValueError, zipfile.BadZipFile) as exc:
                info[f"{kind.lower()}_error"] = str(exc)[:160]
        man["targets"][slug] = info
        print(slug, info)
    (out / "manifest.json").write_text(json.dumps(man, indent=1))


if __name__ == "__main__":
    main()
