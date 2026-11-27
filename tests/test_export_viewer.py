"""Hermetic checks on the sky-viewer export (scripts/infra/export_viewer.py): colour table and binary layout."""
import importlib.util
from pathlib import Path

import numpy as np
from astropy.table import Table

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("export_viewer", ROOT / "scripts" / "infra" / "export_viewer.py")
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)


def test_colour_lut_recovers_a_known_relation():
    rng = np.random.default_rng(1)
    c = rng.uniform(-0.3, 4.0, 3000)
    g = rng.uniform(6.5, 9.5, 3000)
    x, y = 0.25 + 0.05 * c, 0.26 + 0.04 * c
    Y = 10 ** (-5.6 - 0.1 * c - 0.4 * g) / E.LUX_PER_WATT      # so a = log10(683 Y) + 0.4 G = -5.6 - 0.1 c
    s = Y * 0.5
    cal = Table({"bp_rp": c, "g": g, "X": x / y * Y, "Y": Y, "Z": (1 - x - y) / y * Y, "S": s})
    lut, scatter, rng_ = E.colour_lut(cal)
    i = int(np.argmin(abs(E.LUT_C - 1.0)))
    assert abs(lut["a"][i] - (-5.7)) < 0.01
    assert abs(lut["x"][i] - 0.30) < 0.005 and abs(lut["y"][i] - 0.30) < 0.005
    assert scatter["a"] < 0.01 and rng_[0] < -0.2 and rng_[1] > 3.8


def test_star_file_round_trip(tmp_path):
    n = 5
    st = {"id": np.arange(n, dtype=np.int64) + 10**18, "ra": np.linspace(0, 359, n), "dec": np.linspace(-80, 80, n),
          "pmra": np.full(n, 12.5), "pmdec": np.full(n, -3.0), "plx": np.array([1.0, np.nan, 768.0, 0.1, 2.0]),
          "eplx": np.array([0.02, np.nan, 0.03, 0.5, 0.1]), "g": np.array([8.0, -1.4, 3.3, 0.0, 6.0]),
          "c": np.array([0.8, 0.0, 2.8, -0.2, 1.5]), "flags": np.array([0, 7, 0, 2, 8], np.uint8)}
    p = tmp_path / "s.bin"
    assert E.write_stars(st, p) == n
    b = p.read_bytes()
    assert len(b) == n * (8 + 5 * 4 + 3 * 2 + 1)
    o = np.argsort(st["g"])                                   # written brightest first
    ids = np.frombuffer(b, "<i8", n, 0)
    g = (np.frombuffer(b, "<u2", n, 28 * n).astype(float) - 2000) / 1000
    c = np.frombuffer(b, "<i2", n, 30 * n) / 1000
    assert (ids == st["id"][o]).all()
    assert np.allclose(g, st["g"][o], atol=1e-3) and np.allclose(c, st["c"][o], atol=1e-3)
