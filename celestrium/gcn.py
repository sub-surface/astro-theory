"""NASA GCN Kafka stream -> alert Items for the celestrium digest.

Polled, not streamed: each run reads everything published since the last run (the consumer group keeps the offset on
the broker), stops when the topics go quiet, and returns Items that `alerts.run` scores, de-duplicates and digests.
Credentials: GCN_CLIENT_ID / GCN_CLIENT_SECRET in .env (https://gcn.nasa.gov/quickstart).

Each Item gets a `base` score from what the notice is, before the keyword scoring in alerts.score:
  - Galactic supernova neutrino burst (Super-K SN alert, SNEWS): 10, always ACT.
  - Any localised notice (error radius <= 1 deg) within its error circle of a programme target (the 1,315 Galactic
    novae and symbiotics of data/rn/targets.csv, or the built-in recurrent-nova list): +6, ACT.
  - LVK: real superevents only (S...; mock M... and test T... are dropped). Significant with a neutron star
    (BNS + NSBH > 0.1 or HasNS > 0.5): 4; other significant: 2; others: 1.
  - Circulars: 0, so they are listed only when the programme keywords match them.
  - Every other notice: 1, so it is listed but not flagged.
"""
from __future__ import annotations

import csv
import json
import math
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
TARGETS_CSV = ROOT / "data" / "rn" / "targets.csv"

TOPICS = [
    "igwn.gwalert",
    "gcn.circulars",
    "gcn.notices.superk.sn_alert",
    "gcn.classic.voevent.SNEWS",
    "gcn.notices.einstein_probe.wxt.alert",
    "gcn.notices.icecube.gold_bronze_track_alerts",
    "gcn.notices.icecube.lvk_nu_track_search",
    "gcn.notices.maxi.gsc.unknown",
    "gcn.notices.maxi.gsc.known",
    "gcn.notices.chime.frb",
    "gcn.notices.dsa110.frb",
    "gcn.notices.boom.alert",
    "gcn.notices.svom.voevent.eclairs",
    "gcn.notices.swift.bat.guano",
    "gcn.classic.voevent.FERMI_GBM_FIN_POS",
]

# Built-in fallback when data/rn/targets.csv (git-ignored) is absent: the Galactic recurrent novae (J2000 deg).
_BUILTIN = [("T CrB", 239.8757, 25.9202), ("RS Oph", 267.5549, -6.7079), ("V3890 Sgr", 277.6767, -24.0190),
            ("V745 Sco", 268.8415, -33.2499), ("V407 Cyg", 315.5420, 45.7759), ("U Sco", 245.6276, -17.8750),
            ("T Pyx", 136.1729, -32.3792), ("CI Aql", 284.0560, -1.4752), ("V2487 Oph", 262.8483, -19.2333),
            ("IM Nor", 236.3167, -52.3683)]
_targets_cache: Optional[List[Tuple[str, float, float]]] = None


def targets() -> List[Tuple[str, float, float]]:
    global _targets_cache
    if _targets_cache is None:
        out = list(_BUILTIN)
        if TARGETS_CSV.exists():
            with open(TARGETS_CSV, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    try:
                        out.append((f"{r['name']} ({r['cls']})", float(r["ra"]), float(r["dec"])))
                    except (KeyError, ValueError):
                        continue
        _targets_cache = out
    return _targets_cache


def _sep_deg(ra1, de1, ra2, de2) -> float:
    r1, d1, r2, d2 = map(math.radians, (ra1, de1, ra2, de2))
    c = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def match_targets(ra: float, dec: float, err_deg: float, tlist=None) -> List[str]:
    """Programme targets inside the error circle; only for usefully small circles (<= 1 deg)."""
    if err_deg is None or not (0 < err_deg <= 1.0):
        return []
    r = max(err_deg, 10 / 3600)
    return [n for n, a, d in (tlist or targets()) if _sep_deg(ra, dec, a, d) <= r]


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_message(topic: str, value: bytes, tlist=None):
    """One Kafka message -> (title, link, summary, base, reasons) or None to drop it."""
    from .alerts import Item  # local import: alerts imports this module lazily
    reasons: List[str] = []
    if topic.startswith("gcn.classic.voevent"):
        return _parse_voevent(topic, value, tlist)
    try:
        d = json.loads(value)
    except ValueError:
        return None
    if topic == "igwn.gwalert":
        sid = str(d.get("superevent_id", ""))
        if not sid.startswith("S"):
            return None                                   # mock (M...) and test (T...) superevents
        ev = d.get("event") or {}
        cls = ev.get("classification") or {}
        props = ev.get("properties") or {}
        ns = (cls.get("BNS", 0) or 0) + (cls.get("NSBH", 0) or 0)
        sig = bool(ev.get("significant"))
        base = 4 if sig and (ns > 0.1 or (props.get("HasNS") or 0) > 0.5) else 2 if sig else 1
        far = ev.get("far")
        top = max(cls, key=cls.get) if cls else "?"
        title = f"LVK {d.get('alert_type', '')} {sid}: {top}" + (f" (BNS+NSBH {ns:.2f})" if ns else "")
        summary = f"significant={sig} FAR={far} group={ev.get('group')} pipeline={ev.get('pipeline')}"
        return Item("gcn:lvk", title, f"https://gracedb.ligo.org/superevents/{sid}/", d.get("time_created", ""),
                    summary, 0, {"P3 transients": ["LVK"]}, base, False)
    if topic == "gcn.circulars":
        cid = d.get("circularId")
        return Item("gcn:circulars", f"GCN {cid}: {d.get('subject', '')}", f"https://gcn.nasa.gov/circulars/{cid}",
                    str(d.get("createdOn", "")), (d.get("body") or "")[:1500], 0, {}, 0)   # listed only on keyword hits
    # unified JSON notices
    short = topic.replace("gcn.notices.", "")
    base = 10 if short.startswith("superk.sn_alert") else 1
    if base == 10:
        reasons.append("Galactic supernova neutrino alert")
    ra, dec = _num(d.get("ra")), _num(d.get("dec"))
    err = _num(d.get("ra_dec_error") or d.get("ra_dec_error_90") or d.get("error_radius"))
    hits = match_targets(ra, dec, err, tlist) if ra is not None and dec is not None else []
    if hits:
        base += 6; reasons.append("position matches " + ", ".join(hits[:5]))
    ident = d.get("id") or d.get("alert_id") or d.get("trigger_time") or d.get("event_name") or ""
    if isinstance(ident, list):
        ident = ident[0] if ident else ""
    pos = f" at ({ra:.3f}, {dec:+.3f}) ±{err:.3g}°" if ra is not None and dec is not None and err else ""
    title = f"{short} {ident}{pos}" + (f" — {'; '.join(reasons)}" if reasons else "")
    return Item(f"gcn:{short.split('.')[0]}", title, f"https://gcn.nasa.gov/missions#{short.split('.')[0]}",
                str(d.get("trigger_time", "")), json.dumps(d)[:600], 0, {"P3 transients": [short.split('.')[0]] + reasons}, base, False)


def _parse_voevent(topic, value, tlist=None):
    from defusedxml import ElementTree as ET
    from .alerts import Item
    try:
        root = ET.fromstring(value)
    except Exception:  # noqa: BLE001 - malformed packet
        return None
    if root.get("role", "observation") != "observation":
        return None
    def find(local):
        for el in root.iter():
            if el.tag.split("}")[-1] == local:
                return el
        return None
    short = topic.replace("gcn.classic.voevent.", "")
    base, reasons = (10, ["Galactic supernova neutrino alert"]) if short == "SNEWS" else (1, [])
    c1, c2, er = find("C1"), find("C2"), find("Error2Radius")
    ra, dec, err = (_num(c1.text) if c1 is not None else None, _num(c2.text) if c2 is not None else None,
                    _num(er.text) if er is not None else None)
    hits = match_targets(ra, dec, err, tlist) if ra is not None and dec is not None else []
    if hits:
        base += 6; reasons.append("position matches " + ", ".join(hits[:5]))
    ivorn = root.get("ivorn", "")
    pos = f" at ({ra:.3f}, {dec:+.3f}) ±{err:.3g}°" if ra is not None and dec is not None and err else ""
    t = find("ISOTime")
    return Item(f"gcn:{short}", f"{short}{pos}" + (f" — {'; '.join(reasons)}" if reasons else ""),
                f"https://gcn.nasa.gov/missions", t.text if t is not None else "", ivorn, 0,
                {"P3 transients": [short] + reasons}, base, False)


def available() -> bool:
    _load_env()
    return bool(os.environ.get("GCN_CLIENT_ID") and os.environ.get("GCN_CLIENT_SECRET"))


def _load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass


def fetch(src: Dict, max_seconds: float = 240, max_age_days: float = 7) -> list:
    """Read new messages on TOPICS until quiet; return Items. The group id keeps offsets between runs."""
    from gcn_kafka import Consumer
    _load_env()
    c = Consumer(client_id=os.environ["GCN_CLIENT_ID"], client_secret=os.environ["GCN_CLIENT_SECRET"],
                 config={"group.id": src.get("group", "celestrium-digest"), "auto.offset.reset": "earliest",
                         "enable.auto.commit": True})
    live = set(c.list_topics(timeout=30).topics)
    c.subscribe([t for t in TOPICS if t in live])
    items, quiet, t0 = [], 0, time.time()
    cutoff_ms = (time.time() - 86400 * max_age_days) * 1000
    try:
        while time.time() - t0 < max_seconds and quiet < 3:
            msgs = c.consume(num_messages=200, timeout=10)
            quiet = quiet + 1 if not msgs else 0
            for m in msgs:
                if m.error() or m.value() is None:
                    continue
                ts = m.timestamp()[1]
                if ts and ts < cutoff_ms:
                    continue
                it = parse_message(m.topic(), m.value())
                if it is not None:
                    items.append(it)
    finally:
        c.close()
    return items
