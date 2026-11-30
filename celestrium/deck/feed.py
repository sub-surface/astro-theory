"""The Celestrium feed for an installed deck: https://astro.subsurfaces.net/deck/feed.json.

Built by the site (site/scripts/sync.mjs) from the same sources as the pages: ledger counts, the observing calendar,
the latest watch post. An installed deck fetches it at most every 6 h (a plain GET; nothing about the user is sent),
keeps the last good copy in its cache, and falls back to the snapshot bundled in the wheel when offline. A checkout
never uses it: repo mode reads the repo itself.
"""
from __future__ import annotations

import json
import time
from typing import Dict, Optional

from .paths import CACHE, REPO, ROOT

URL = "https://astro.subsurfaces.net/deck/feed.json"
TTL_S = 6 * 3600
LOCAL = CACHE / "feed.json"


def _read(p) -> Optional[Dict]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def get(refresh: bool = False, fetch=None) -> Dict:
    """The freshest feed we can have without waiting long: cache if young, else the network (5 s), else the last
    cache, else the bundled snapshot. `fetch` is injectable for tests. Adds `_from`: cache | network | stale | snapshot."""
    if REPO is not None:
        return {}
    if not refresh and LOCAL.exists() and time.time() - LOCAL.stat().st_mtime < TTL_S:
        d = _read(LOCAL)
        if d:
            return {**d, "_from": "cache"}
    try:
        if fetch is None:
            import requests
            from . import __version__
            r = requests.get(URL, timeout=5, headers={"User-Agent": f"celestrium-deck/{__version__}"})
            r.raise_for_status()
            d = r.json()
        else:
            d = fetch()
        if isinstance(d, dict) and d.get("schema") == 1:
            LOCAL.parent.mkdir(parents=True, exist_ok=True)
            LOCAL.write_text(json.dumps(d), encoding="utf-8")
            return {**d, "_from": "network"}
    except Exception:  # noqa: BLE001 - offline is normal
        pass
    d = _read(LOCAL)
    if d:
        return {**d, "_from": "stale"}
    return {**(_read(ROOT / "feed.json") or {}), "_from": "snapshot"}
