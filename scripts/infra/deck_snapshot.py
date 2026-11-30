"""Build the snapshot an installed deck reads instead of the repo: celestrium/deck/snapshot/.

Rule: the snapshot holds only what astro.subsurfaces.net already publishes (the calendar, the T CrB light curve,
the sky viewer's target list, ledger counts and the latest watch post's title). It mirrors the repo layout for the
files the deck reads, so `paths.ROOT / "celestrium" / "watchlist.json"` works in both modes. Run before building
the wheel; the folder is git-ignored.

    python scripts/infra/deck_snapshot.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "celestrium" / "deck" / "snapshot"
COPY = ["celestrium/watchlist.json", "site/src/data/tcrb.json", "site/src/data/sky.json", "data/rn/targets.csv"]
SITE = "https://astro.subsurfaces.net"


def feed() -> dict:
    import sys
    sys.path.insert(0, str(ROOT))
    from celestrium.deck.model import ledger_counts   # one parser for deck, snapshot (and sync.mjs mirrors it)
    counts = ledger_counts(ROOT / "docs" / "ledger.md")
    watch = sorted((ROOT / "docs" / "watch").glob("*.md"))
    latest = None
    if watch:
        p = watch[-1]
        title = p.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip()
        latest = {"title": title, "url": f"{SITE}/watch/{p.stem}/"}
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    events = json.loads((ROOT / "celestrium" / "watchlist.json").read_text(encoding="utf-8"))["events"]
    return {"schema": 1, "events": events, "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "site": SITE,
            "commit": commit, "ledger": counts,
            "notes": len(list((ROOT / "docs" / "notes").glob("*.md"))), "watch": len(watch), "latest_watch": latest}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for rel in COPY:
        src = ROOT / rel
        if not src.exists():
            raise SystemExit(f"missing {rel}: run the exporter that writes it first")
        dst = OUT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    (OUT / "feed.json").write_text(json.dumps(feed(), indent=1), encoding="utf-8")
    n = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"snapshot: {len(COPY) + 1} files, {n / 1024:.0f} kB -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
