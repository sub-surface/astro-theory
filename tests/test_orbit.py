import numpy as np

from celestrium.novae import orbit


def test_circular_orbit_recovers_injected():
    rng = np.random.default_rng(1)
    P, K, g, tc = 227.55, 23.9, -27.8, 2457000.3
    t = np.sort(rng.uniform(2456870, 2458850, 60))
    v = g + K * np.sin(2 * np.pi * (t - tc) / P) + rng.normal(0, 1.5, len(t))
    r = orbit.circular_orbit(t, v, np.full(len(t), 1.0), P)
    assert abs(r["K"] - K) < 4 * r["K_err"]
    assert abs(r["gamma"] - g) < 4 * r["gamma_err"]
    d = ((r["T_conj_giant"] - tc + P / 2) % P) - P / 2
    assert abs(d) < 4 * r["T_conj_err"]
    assert 0.5 < r["jitter"] < 2.5          # injected 1.5 km/s scatter on top of 1.0 quoted errors


def test_mass_function_and_expected_K_consistent():
    K = orbit.expected_K(1.35, 0.93, 90.0, 227.55)
    f = orbit.mass_function(227.55, K)
    assert abs(f - 1.35 ** 3 / (1.35 + 0.93) ** 2) < 1e-3


def test_period_scan_finds_period():
    rng = np.random.default_rng(2)
    t = np.sort(rng.uniform(2456870, 2458850, 80))
    v = 20 * np.sin(2 * np.pi * (t - 2457000) / 227.55) + rng.normal(0, 1, len(t))
    s = orbit.period_scan(t, v, np.ones(len(t)), np.linspace(200, 260, 3001))
    assert abs(s["p_best"] - 227.55) < 1.0
