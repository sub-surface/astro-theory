"""The pieces a public (pip-installed) deck depends on: path modes, the privacy-rounded site, the clock, numpy-only
audio. Hermetic."""
import importlib
from datetime import datetime, timezone

import numpy as np
import pytest

from celestrium.deck import fmt, paths, sky


def test_repo_mode_here():
    assert paths.MODE == "repo" and paths.ROOT == paths.REPO
    assert paths.SETTINGS.parent == paths.REPO / "data" / "deck"


def test_repo_detection(tmp_path, monkeypatch):
    monkeypatch.setenv("CELESTRIUM_HOME", str(tmp_path))
    assert paths._repo() != tmp_path                 # not a checkout: no ledger
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ledger.md").write_text("x")
    assert paths._repo() == tmp_path.resolve()


def test_public_mode_writes_outside_the_package(monkeypatch):
    monkeypatch.setenv("CELESTRIUM_DECK_PUBLIC", "1")
    try:
        P = importlib.reload(paths)
        assert P.MODE == "public" and P.ROOT == P.SNAPSHOT
        for p in (P.SETTINGS, P.EXPORTS, P.SOUNDS, P.HEALTH, P.CACHE):
            assert P.PKG not in p.parents, p
    finally:
        monkeypatch.undo()
        importlib.reload(paths)


def test_parse_site_rounds_and_reads_hemispheres():
    v = sky.parse_site("51.47793N, 0.00147W, 46, Royal Obs")
    assert v == {"lat": 51.48, "lon": -0.0, "height": 46.0, "name": "Royal Obs"}
    assert sky.parse_site("-33.8568 151.2153") == {"lat": -33.86, "lon": 151.22, "height": 0.0, "name": "here"}
    assert sky.parse_site("   ") is None
    for bad in ("95, 10", "10", "10N, 20N", "abc, def"):
        with pytest.raises(ValueError):
            sky.parse_site(bad)


def test_site_from_settings_wins(monkeypatch):
    monkeypatch.setattr(sky, "read_settings", lambda: {"site": {"name": "x", "lat": 10.0, "lon": 20.0}})
    s = sky.site()
    assert (s.name, s.lat, s.lon, s.height) == ("x", 10.0, 20.0, 0.0)


def test_clock_modes():
    t = datetime(2026, 11, 30, 21, 5, tzinfo=timezone.utc)
    assert fmt.clock(t, mode="utc") == "21:05 UTC"
    assert fmt.clock("2026-11-30 21:05", "%Y-%m-%d %H:%M", mode="utc") == "2026-11-30 21:05 UTC"
    loc = t.astimezone()
    assert fmt.clock(t, mode="local") == loc.strftime("%H:%M") + " " + loc.tzname()
    assert fmt.clock_range("17:10", "05:40", mode="utc") == "17:10–05:40 UTC"


def test_lowpass_matches_scipy():
    signal = pytest.importorskip("scipy.signal")
    from celestrium.deck import chime
    x = np.random.default_rng(1).standard_normal(5000)
    a = np.exp(-2 * np.pi * 3500 / chime.SR)
    ref = signal.lfilter([1 - a], [1, -a], x)
    assert np.max(np.abs(chime._lowpass(x, 3500) - ref)) < 1e-6
    h = np.random.default_rng(2).standard_normal(300)
    assert np.allclose(chime._fftconv(x, h), signal.fftconvolve(x, h))


def test_feed_fallback_chain(tmp_path, monkeypatch):
    import json, os, time
    from celestrium.deck import feed
    snap = tmp_path / "snap"; snap.mkdir()
    (snap / "feed.json").write_text(json.dumps({"schema": 1, "ledger": {"sound": 1}}))
    monkeypatch.setattr(feed, "REPO", None)
    monkeypatch.setattr(feed, "ROOT", snap)
    monkeypatch.setattr(feed, "LOCAL", tmp_path / "cache" / "feed.json")

    def offline():
        raise OSError("offline")
    assert feed.get(fetch=offline)["_from"] == "snapshot"
    d = feed.get(fetch=lambda: {"schema": 1, "ledger": {"sound": 2}})
    assert d["_from"] == "network" and d["ledger"]["sound"] == 2
    assert feed.get(fetch=offline)["_from"] == "cache"            # young cache: no network at all
    old = time.time() - feed.TTL_S - 10
    os.utime(feed.LOCAL, (old, old))
    assert feed.get(fetch=offline)["_from"] == "stale"            # old cache beats the snapshot when offline
    assert feed.get(fetch=lambda: {"schema": 99})["_from"] == "stale"   # unknown schema is not trusted


def test_feed_unused_in_repo_mode():
    from celestrium.deck import feed
    assert feed.get(fetch=lambda: 1 / 0) == {}


def test_ledger_counts_one_per_row(tmp_path):
    from celestrium.deck.model import ledger_counts
    p = tmp_path / "ledger.md"
    p.write_text("| ID | Title & Focus | Status | Audit note |\n|---|---|---|---|\n"
                 "| **EXP-2026-A** | x | **SOUND** | was **NEEDS RERUN** before |\n"
                 "| **EXP-2026-B** | y | **PLANNED** | |\n\nlater **SOUND** mention\n", encoding="utf-8")
    c = ledger_counts(p)
    assert c["sound"] == 1 and c["planned"] == 1 and c["needs rerun"] == 0
