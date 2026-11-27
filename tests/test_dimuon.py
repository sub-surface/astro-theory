"""Hermetic checks on celestrium/particles/dimuon.py (synthetic spectra, no data files)."""
import numpy as np

from celestrium.particles import dimuon as D


def _spectrum(seed=1, peak=None):
    edges = D.log_edges(5.0, 120.0, 6000)
    c = np.sqrt(edges[1:] * edges[:-1])
    mu = 4e7 * c ** -3.0 * np.diff(edges)  # falling Drell-Yan-like continuum
    if peak:
        m0, rel, n = peak
        mu = mu + n * D._gauss_in_bins(edges, m0, rel * m0)
    return edges, np.random.default_rng(seed).poisson(mu), mu


def test_invariant_mass_back_to_back():
    m = D.invariant_mass(45.0, 0.0, 0.0, 0.1057, 45.0, 0.0, np.pi, 0.1057)
    assert abs(m - 90.0) < 1e-3


def test_fit_peak_recovers_injected_mass():
    edges, n, _ = _spectrum(peak=(30.0, 0.012, 4000))
    r = D.fit_peak(edges, n, 26.0, 34.0, 29.8, 0.4)
    assert abs(r["m0"] - 30.0) < 4 * r["m0_err"] and r["m0_err"] < 0.05
    assert abs(r["sigma_rel"] - 0.012) < 0.002


def test_scan_finds_injection_and_is_quiet_without():
    res = D.resolution_model([(9.46, 0.01), (91.19, 0.012)])
    edges, n, _ = _spectrum(peak=(40.0, 0.0115, 2500))
    s = D.scan(edges, n, 34.0, 46.0, res)
    i = int(np.argmax(s["z_local"]))
    assert abs(s["mass"][i] - 40.0) < 0.6 and s["z_local"][i] > 5
    edges, n0, _ = _spectrum(seed=2)
    s0 = D.scan(edges, n0, 30.0, 42.0, res)
    assert s0["z_local"].max() < 4.5 and np.all(s0["yield_ul95"] > 0)


def test_global_p_counts_toys():
    g = D.global_p(3.0, np.array([1.0, 2.0, 3.5, 2.5]))
    assert g["n_exceed"] == 1 and abs(g["p_global"] - 0.4) < 1e-12
