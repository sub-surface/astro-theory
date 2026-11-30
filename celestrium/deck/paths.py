"""Where the deck reads and writes.

Two modes, decided once at import:

    repo    running from a Celestrium checkout (this package sits in a git repo next to docs/ledger.md), or
            CELESTRIUM_HOME points at one. Reads the repo's live state; writes under <repo>/data/deck/.
    public  installed from PyPI. Reads the snapshot bundled in the wheel (and, later, the site feed); writes to
            the per-user folders the OS expects (platformdirs). Nothing private is read and nothing is sent.
            CELESTRIUM_DECK_PUBLIC=1 forces this mode from a checkout, to see what an installed deck sees.

`ROOT` is the read root in both modes (the repo, or the snapshot, which mirrors the repo's layout for the few
files the deck reads), so `ROOT / "celestrium" / "watchlist.json"` works either way. Writable state never goes
under ROOT: it goes under STATE or CACHE.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Optional

PKG = Path(__file__).resolve().parent
SNAPSHOT = PKG / "snapshot"


def _repo() -> Optional[Path]:
    if os.environ.get("CELESTRIUM_DECK_PUBLIC"):     # preview the installed experience from a checkout
        return None
    env = os.environ.get("CELESTRIUM_HOME")
    if env and (Path(env) / "docs" / "ledger.md").exists():
        return Path(env).resolve()
    up = PKG.parents[1]
    return up if (up / "docs" / "ledger.md").exists() and (up / "celestrium" / "deck").exists() else None


REPO: Optional[Path] = _repo()
MODE = "repo" if REPO else "public"
ROOT: Path = REPO or SNAPSHOT

if REPO:
    STATE = REPO / "data" / "deck"
    CACHE = STATE / "cache"
else:
    try:
        import platformdirs
        STATE = Path(platformdirs.user_data_dir("celestrium-deck", appauthor=False))
        CACHE = Path(platformdirs.user_cache_dir("celestrium-deck", appauthor=False))
    except ImportError:                               # platformdirs ships with pip, but be safe
        STATE = Path.home() / ".celestrium-deck"
        CACHE = STATE / "cache"

SETTINGS = STATE / "settings.json"
EXPORTS = STATE / "exports"
SOUNDS = STATE / "sounds"
HEALTH = STATE / "health.jsonl"


def read_settings() -> Dict:
    """The saved settings without defaults (ui.load_settings adds them). For modules that must not import Textual."""
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def is_repo() -> bool:
    return REPO is not None
