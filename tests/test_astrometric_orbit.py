"""Hermetic tests for the photocentre-orbit fitter behind DR4 prediction P4."""
import numpy as np

from celestrium.novae import astrometric_orbit as ao


def test_recovers_injected_orbit_and_inclination():
    t, psi, f = ao.synthetic_scan(seed=3)
    w, s = ao.inject(t, psi, f, 0.5, 227.55, 0.15, cosi=0.5, seed=4)
    r = ao.fit(t, psi, f, w, s, 227.55, n_mc=300)
    assert r.p_value < 1e-6
    assert abs(r.alpha_mas - 0.5) < 4 * r.alpha_sd_mas
    assert abs(abs(r.cos_i) - 0.5) < 0.25
    assert abs(r.plx_mas - 1.092) < 5 * r.plx_err_mas


def test_nested_models_chi2_never_increases_and_noise_is_not_detected():
    t, psi, f = ao.synthetic_scan(seed=5)
    w, s = ao.inject(t, psi, f, 0.0, 227.55, 0.2, seed=6)
    r = ao.fit(t, psi, f, w, s, 227.55, n_mc=200)
    assert r.chi2_orbit <= r.chi2_single + 1e-9          # CLAUDE.md L.1: nested likelihoods
    assert r.p_value > 1e-3
    assert r.alpha_null_mas > 0                           # the positive-definite bias floor is reported


def test_period_scan_peaks_at_the_true_period():
    t, psi, f = ao.synthetic_scan(seed=7)
    w, s = ao.inject(t, psi, f, 0.6, 227.55, 0.1, seed=8)
    P = np.exp(np.linspace(np.log(60), np.log(1200), 1500))
    d = ao.period_scan(t, psi, f, w, s, P)
    keep = (P < 330) | (P > 400)
    assert abs(P[keep][np.argmax(d[keep])] - 227.55) < 10
