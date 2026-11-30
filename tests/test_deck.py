"""Hermetic tests for the deck: formatting, canvas, geometry, splash frames, agent protocol, chime synthesis."""
import io
import json
import math
import random

import pytest

from celestrium.deck import agent, braille, fmt, splash, wire


def test_pm_keeps_error_bars():
    assert fmt.pm(0.0328, 0.0109) == "0.033 ± 0.011"
    assert fmt.pm(23.77, 1.5, "km/s") == "23.8 ± 1.5 km/s"


def test_sexagesimal_never_shows_60():
    s = fmt.sexa(29.99999999, -0.0000001)
    assert ":60" not in s


def test_plot_and_sparkline():
    rows = braille.plot([{"x": [0, 1, 2], "y": [10, 11, 10.5], "yerr": [0.1, 0.1, 0.1]}], cols=30, rows=8, invert_y=True)
    assert len(rows) == 8
    assert braille.sparkline([1, 2, 3], 3, invert=True)[0] == "█"        # brightest magnitude is tallest


def test_roche_lobe_matches_eggleton_volume_radius():
    verts, _ = wire.roche_lobe(0.69, 10, 20)
    r = [math.dist(v, (1, 0, 0)) for v in verts]
    assert abs(sum(r) / len(r) - wire.eggleton(0.69)) < 0.04
    assert 0.4 < wire.l1(0.69) < 0.6


def test_wireframe_has_front_and_back_edges():
    segs, _ = wire.Binary(q=0.69, incl_deg=61, phase=0.38).segments()
    kinds = {s[4] for s in segs}
    assert {"front", "back", "stream"} <= kinds


@pytest.mark.parametrize("name", ["warp", "roche", "dipole", "lyman"])
def test_splash_variants_render(name):
    cv = splash.VARIANTS[name](2.0, 40, 10, random.Random(0))
    assert len(cv.lines()) == 10 and any(l.strip() for l in cv.lines())


def test_agent_protocol_errors_are_values():
    inp = io.StringIO('{"cmd": "binary", "phase": 0.2, "cols": 20, "rows": 6, "id": 7}\nnot json\n{"cmd": "nope"}\n{"cmd": "quit"}\n')
    out = io.StringIO()
    agent.serve(inp, out)
    lines = [json.loads(l) for l in out.getvalue().splitlines()]
    assert lines[0]["hello"]
    assert lines[1]["ok"] and lines[1]["id"] == 7 and lines[1]["model"] is True and len(lines[1]["lines"]) == 6
    assert lines[2]["ok"] is False and "bad json" in lines[2]["error"]
    assert lines[3]["ok"] is False
    assert lines[4]["bye"]


def test_chime_is_quiet_and_clickless():
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    from celestrium.deck import chime
    x = chime.render("soft")
    assert x.shape[1] == 2
    assert 20 * np.log10(np.abs(x).max()) == pytest.approx(-12, abs=0.1)
    assert np.abs(x[:20]).max() < 0.01                                 # raised-cosine attack: no click


def test_cache_stores_answers_but_never_errors(tmp_path, monkeypatch):
    from celestrium.deck import model
    monkeypatch.setattr(model, "CACHE", tmp_path)
    calls = []
    good = lambda: calls.append(1) or {"x": 1}
    assert model.cached("gaia_dr3", "k", good) == {"x": 1}
    assert model.cached("gaia_dr3", "k", good)["_cached"] is True and len(calls) == 1
    bad = lambda: {"error": "down"}
    model.cached("ztf", "k", bad)
    assert not (tmp_path / "ztf").exists()


def test_sky_at_and_planisphere_for_a_fixed_site(monkeypatch):
    from datetime import datetime, timezone
    from celestrium.deck import model, sky
    from celestrium.deck.app import planisphere
    monkeypatch.setattr(sky, "site", lambda: sky.Site("test", 54.0, -2.8, 0.0))
    d = model.sky_at(datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc))
    assert d["n_up"] > 100 and all(t["alt"] > 0 for t in d["targets"])
    assert d["sun"]["alt"] < -18                      # 1 am in December at 54 N
    assert d["galactic_plane"]
    rows = planisphere(d, 60, 24, {"rn", "symbiotic", "nova+symbiotic", "nova"})
    assert len(rows) == 24


def test_tonight_ranks_targets_for_a_fixed_site(monkeypatch):
    from celestrium.deck import model, sky
    monkeypatch.setattr(sky, "site", lambda: sky.Site("test", 54.0, -2.8, 0.0))
    d = model.tonight(min_alt=30, limit=5)
    if "error" in d:                                   # midsummer at 54 N has no astronomical darkness
        assert "darkness" in d["error"]
        return
    hrs = [t["hours_up"] for t in d["targets"]]
    assert hrs and all(h > 0 for h in hrs)


def test_ztf_refuses_the_south_without_a_network_call():
    from celestrium.deck import model
    assert "footprint" in model.ztf(230.0, -60.0)["error"]


def test_wallpaper_labels_do_not_collide():
    from celestrium.deck.export import _place_labels
    out = _place_labels([(0.0, 0.0), (0.01, 0.0), (0.02, 0.01)])
    pos = [p for p, _ in out]
    assert len(set(pos)) == 3


def test_detex_cleans_feed_titles():
    from celestrium.deck.model import detex
    assert detex(r"Recoils from $2\to3$ Dark Matter") == "Recoils from 2→3 Dark Matter"
    assert detex(r"at $248\pm23$~keV, $2.6\sigma$") == "at 248±23 keV, 2.6σ"
    assert detex("plain") == "plain"
