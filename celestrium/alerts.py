"""Alert & release watcher: poll the world's anonymous feeds, keep what matters to our programmes, write a digest.

Registry: celestrium/sources.json  ({"sources": [...]}; each source has id, name, category, url, protocol, auth,
cadence_h, and optional "match" / "programmes"). Only sources with auth == "none" and a protocol we speak
(rss | atom | json) are polled; the rest are catalogued for reference and for Leon to obtain keys.

Relevance: every item is scored against WATCH, a programme-keyed list of regular expressions (targets, topics,
instruments). Items from a source whose "programmes" list is non-empty get a small prior. Anything scoring >= 1
goes to the digest; scores >= ACT are flagged as "act".

State: data/alerts/seen.json (item ids already reported), data/alerts/digest-YYYY-MM-DD.md, and an append-only
data/alerts/items.jsonl with every kept item. Network failures are recorded per source, never fatal.

    python -m celestrium alerts            # poll everything due, write today's digest
    python -m celestrium alerts --all      # ignore cadences
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = Path(__file__).resolve().parent / "sources.json"
STATE = ROOT / "data" / "alerts"
UA = "celestrium-alerts/0.1 (research watcher)"
ACT = 4   # score at which an item is flagged to act on

# Programme watch terms. Case-insensitive regexes; weight 1 unless given as (regex, weight).
WATCH: Dict[str, List] = {
    "P1 dipole": [(r"\b(cosmic|number[- ]count|matter|kinematic|radio|quasar) dipole\b", 4), r"\bEuclid\b",
                  r"\bQuaia\b", r"\bCatWISE\b", r"\bEllis[- ]Baldwin\b", r"cosmological principle", r"\bSPHEREx\b",
                  r"\bisotropy\b", r"\bLoTSS\b|\bRACS\b|\bNVSS\b"],
    "P2 novae": [(r"\bT\s?CrB\b|T Coronae Borealis", 5), (r"\bRS\s?Oph\b|V3890\s?Sgr|V745\s?Sco|V407\s?Cyg|SU\s?Lyn|"
                  r"V347\s?Nor|DE\s?Cir|RT\s?Cru|V8056\s?Sgr", 4), (r"recurrent nova", 3), r"\bsymbiotic\b",
                 r"\bnova\b", r"accreting white dwarf", r"super-?soft", r"\bGaia DR4\b"],
    "P3 transients": [r"\bkilonova\b", r"\bGW\d{6}|S\d{6}[a-z]+\b", r"\bFRB\b", r"\btidal disruption\b",
                      r"\bLSST\b|\bRubin\b", r"conformal (prediction|risk)", r"\bevidential\b"],
    "P4 theory": [r"\binflation\b", r"\bf_?NL\b|non-?Gaussianity", r"quantum gravity", r"null[- ]cone",
                  r"\bmoonshine\b", r"\bLeech lattice\b", r"tensor network", r"holographic code"],
    "P5 dark sector": [(r"\bLZ\b|LUX-ZEPLIN|XENONnT|PandaX", 3), r"dark matter", r"dark photon", r"\baxion\b",
                       (r"\b28 GeV\b", 4), r"dimuon", r"\bCMS open data\b|\bopen data\b", r"Fermi.{0,20}(halo|excess)",
                       r"\bWIMP\b", r"\bAuger\b"],
}
_COMPILED = {p: [(re.compile(t if isinstance(t, str) else t[0], re.I), 1 if isinstance(t, str) else t[1])
                 for t in terms] for p, terms in WATCH.items()}


@dataclass
class Item:
    source: str
    title: str
    link: str
    published: str = ""
    summary: str = ""
    score: int = 0
    hits: Dict[str, List[str]] = field(default_factory=dict)
    base: int = 0          # source-specific prior score (GCN: notice type, target positional match)
    keywords: bool = True  # False for machine notices: their base is the whole score (a target's own name must
                           # not re-trigger the keyword weights)

    @property
    def uid(self) -> str:
        return hashlib.sha1(f"{self.source}|{self.link or self.title}".encode()).hexdigest()[:16]


def score(item: Item, programmes: Optional[List[str]] = None) -> Item:
    text = f"{item.title} {item.summary}"
    hits: Dict[str, List[str]] = dict(item.hits)
    s = item.base
    if not item.keywords:
        item.score, item.hits = s, hits
        return item
    for prog, pats in _COMPILED.items():
        for rx, w in pats:
            m = rx.search(text)
            if m:
                hits.setdefault(prog, []).append(m.group(0))
                s += w
    if programmes and s > 0:
        s += 1
    item.score, item.hits = s, hits
    return item


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _child(el, *names):
    for n in names:
        for c in el:
            if _local(c.tag) == n:
                txt = (c.text or "").strip()
                if txt:
                    return txt
                for k, v in c.attrib.items():
                    if _local(k) in ("href", "resource", "about"):
                        return v.strip()
    return ""


def parse_feed(body: bytes, source: str) -> List[Item]:
    """RSS 2.0, RSS 1.0 / RDF (ATel, older arXiv) and Atom; namespace-agnostic (matches local tag names)."""
    try:
        from defusedxml import ElementTree as ET   # untrusted XML: no entity expansion / external entities
    except ImportError:  # pragma: no cover
        raise RuntimeError("pip install defusedxml (feeds are untrusted XML)")
    # repair one known publisher bug (NASA WordPress feeds, 2026-11): attributes with no separating space,
    # e.g. xmlns:apod="..."xmlns:media="..."
    body = re.sub(rb'"(xmlns[:=])', rb'" \1', body)
    root = ET.fromstring(body)
    out = []
    for el in root.iter():
        if _local(el.tag) in ("item", "entry"):
            title = re.sub(r"\s+", " ", _child(el, "title"))
            alt = [c.attrib.get("href", "") for c in el if _local(c.tag) == "link"
                   and c.attrib.get("rel", "alternate") == "alternate" and c.attrib.get("href")]
            link = (alt[0] if alt else "") or _child(el, "link", "id") or el.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about", "")
            summ = re.sub(r"<[^>]+>", " ", _child(el, "description", "summary", "content", "encoded"))
            out.append(Item(source, title, link, _child(el, "pubDate", "date", "updated", "published"),
                            re.sub(r"\s+", " ", summ)[:600]))
    return out


def parse_json(obj, source: str, spec: Dict) -> List[Item]:
    """Generic JSON list: spec gives 'items' (dotted path to list), 'title', 'link', 'date', 'summary' keys."""
    def get(o, path):
        for k in path.split(".") if path else []:
            if isinstance(o, list) and k.isdigit():
                o = o[int(k)] if int(k) < len(o) else {}
            else:
                o = o.get(k, {}) if isinstance(o, dict) else {}
        return o
    rows = get(obj, spec.get("items", ""))
    out = []
    for r in rows if isinstance(rows, list) else []:
        fmt = lambda key: str(get(r, spec[key])) if spec.get(key) else ""
        link = spec.get("link_template", "").format(**{k: v for k, v in r.items() if isinstance(v, (str, int, float))}) \
            if spec.get("link_template") else fmt("link")
        out.append(Item(source, fmt("title"), link, fmt("date"), fmt("summary")[:600]))
    return out


def fetch(src: Dict, timeout: float = 30.0) -> List[Item]:
    if src.get("protocol") == "gcn-kafka":
        from . import gcn
        return gcn.fetch(src)
    if src.get("protocol") == "lasair":
        from . import lasair
        return lasair.fetch(src)
    import requests
    r = requests.get(src["url"], timeout=timeout, headers={"User-Agent": UA})
    r.raise_for_status()
    if src["protocol"] in ("rss", "atom"):
        return parse_feed(r.content, src["id"])
    if src["protocol"] == "json":
        return parse_json(r.json(), src["id"], src.get("json", {}))
    return []


def load_registry(path: Path = REGISTRY) -> List[Dict]:
    return json.loads(path.read_text(encoding="utf-8"))["sources"] if path.exists() else []


def pollable(src: Dict) -> bool:
    if src.get("protocol") == "gcn-kafka":
        from . import gcn
        return gcn.available()
    if src.get("protocol") == "lasair":
        from . import lasair
        return lasair.available()
    return src.get("auth", "none") == "none" and src.get("protocol") in ("rss", "atom", "json") and src.get("url")


def run(all_sources: bool = False, now: Optional[float] = None, registry: Optional[List[Dict]] = None,
        state_dir: Path = STATE, fetcher=fetch) -> Dict:
    now = now or time.time()
    state_dir.mkdir(parents=True, exist_ok=True)
    seen_p, poll_p = state_dir / "seen.json", state_dir / "polled.json"
    seen = set(json.loads(seen_p.read_text())) if seen_p.exists() else set()
    polled = json.loads(poll_p.read_text()) if poll_p.exists() else {}
    srcs = [s for s in (registry if registry is not None else load_registry()) if pollable(s)]
    kept, unscored, status = [], [], {}
    for s in srcs:
        due = all_sources or now - polled.get(s["id"], 0) >= 3600 * float(s.get("cadence_h", 24))
        if not due:
            continue
        try:
            items = fetcher(s)
            status[s["id"]] = f"ok {len(items)}"
            polled[s["id"]] = now
        except Exception as e:  # noqa: BLE001 - record and move on
            status[s["id"]] = f"fail {type(e).__name__}: {str(e)[:80]}"
            continue
        for it in items:
            if it.uid in seen:
                continue
            seen.add(it.uid)
            score(it, s.get("programmes"))
            if it.score >= 1:
                kept.append(it)
            else:
                unscored.append(it)
    kept.sort(key=lambda i: -i.score)
    day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    # the wide net: everything that matched no programme, so the deck can browse beyond the scored items
    with open(state_dir / "unscored.jsonl", "a", encoding="utf-8") as f:
        for it in unscored:
            f.write(json.dumps({**it.__dict__, "uid": it.uid, "day": day}) + "\n")
    with open(state_dir / "items.jsonl", "a", encoding="utf-8") as f:
        for it in kept:
            f.write(json.dumps({**it.__dict__, "uid": it.uid, "day": day}) + "\n")
    today = []
    for line in (state_dir / "items.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("day") == day:
            today.append(Item(r["source"], r["title"], r["link"], r.get("published", ""), r.get("summary", ""),
                              r["score"], r.get("hits", {}), r.get("base", 0)))
    today.sort(key=lambda i: -i.score)
    digest = render_digest(today, status, day)
    (state_dir / f"digest-{day}.md").write_text(digest, encoding="utf-8")
    seen_p.write_text(json.dumps(sorted(seen)))
    poll_p.write_text(json.dumps(polled))
    return {"day": day, "kept": len(kept), "act": sum(i.score >= ACT for i in kept), "status": status,
            "digest": str(state_dir / f"digest-{day}.md")}


def render_digest(items: List[Item], status: Dict[str, str], day: str) -> str:
    lines = [f"# Celestrium watch digest {day}", ""]
    act = [i for i in items if i.score >= ACT]
    lines.append(f"{len(items)} relevant new items, {len(act)} flagged to act on.")
    lines.append("")
    by_prog: Dict[str, List[Item]] = {}
    for i in items:
        prog = max(i.hits, key=lambda p: len(i.hits[p])) if i.hits else "other"
        by_prog.setdefault(prog, []).append(i)
    for prog in sorted(by_prog):
        lines += [f"## {prog}", ""]
        for i in by_prog[prog][:40]:
            flag = "**ACT** " if i.score >= ACT else ""
            terms = ", ".join(sorted({h for v in i.hits.values() for h in v}))[:80]
            lines.append(f"- {flag}[{i.title[:140]}]({i.link}) · {i.source} · score {i.score} · {terms}")
        lines.append("")
    lines += ["## Sources polled", ""] + [f"- {k}: {v}" for k, v in sorted(status.items())]
    return "\n".join(lines) + "\n"
