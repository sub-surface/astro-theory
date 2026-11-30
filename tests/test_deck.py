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
