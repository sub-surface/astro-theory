"""Spectroscopic orbits for symbiotic giants at known period (written for Gaia DR4 epoch radial velocities).

Circular orbit at fixed period P is linear: v(t) = gamma + a cos(phi) + b sin(phi), phi = 2 pi (t - t_ref) / P.
With the giant's line-of-sight distance z = -A cos(theta), theta = 2 pi (t - T_c) / P, the giant is nearest the
observer (inferior conjunction of the giant) at T_c, where v = gamma and dv/dt > 0. So
    v = gamma + K sin(2 pi (t - T_c) / P),   K = hypot(a, b),   T_c = t_ref + P * atan2(-a, b) / (2 pi).
Errors: weighted LSQ, with a jitter term added in quadrature until chi2/dof = 1 (M giants pulsate: ~0.5-2 km/s).
A free-period scan is also provided so a DR4 period can be compared with the literature (227.46-227.60 d).
"""
from __future__ import annotations

import math
from typing import Dict, Sequence

import numpy as np
from scipy import optimize

G_CGS = 6.674e-8
MSUN = 1.989e33
DAY = 86400.0


def _fit_fixed(t, v, e, period, t_ref, jitter=0.0):
    phi = 2 * np.pi * (t - t_ref) / period
    X = np.column_stack([np.ones_like(t), np.cos(phi), np.sin(phi)])
    w = 1.0 / (e ** 2 + jitter ** 2)
    A = X.T @ (X * w[:, None])
    beta = np.linalg.solve(A, X.T @ (w * v))
    chi2 = float(np.sum(w * (v - X @ beta) ** 2))
    return beta, np.linalg.inv(A), chi2


def circular_orbit(t: Sequence[float], v: Sequence[float], e: Sequence[float], period: float,
                   t_ref: float = 2455828.9, n_mc: int = 4000, seed: int = 0) -> Dict[str, float]:
    t, v, e = (np.asarray(x, float) for x in (t, v, e))
    dof = len(t) - 3
    if dof < 1:
        raise ValueError("need at least 4 epochs")
    beta, cov, chi2 = _fit_fixed(t, v, e, period, t_ref)
    jitter = 0.0
    if chi2 / dof > 1.0:
        f = lambda s: _fit_fixed(t, v, e, period, t_ref, s)[2] / dof - 1.0
        hi = max(5 * float(np.std(v)), 1.0)
        jitter = float(optimize.brentq(f, 0.0, hi)) if f(hi) < 0 else hi
        beta, cov, chi2 = _fit_fixed(t, v, e, period, t_ref, jitter)
    gamma, a, b = beta
    rng = np.random.default_rng(seed)
    draws = rng.multivariate_normal(beta, cov, n_mc)
    K = np.hypot(draws[:, 1], draws[:, 2])
    tc = np.angle(draws[:, 2] - 1j * draws[:, 1])  # atan2(-a, b)
    k0 = float(np.hypot(a, b))
    tc0 = float(t_ref + period * math.atan2(-a, b) / (2 * np.pi))
    dtc = (np.angle(np.exp(1j * (tc - math.atan2(-a, b))))) * period / (2 * np.pi)
    return {"period": period, "gamma": float(gamma), "gamma_err": float(math.sqrt(cov[0, 0])),
            "K": k0, "K_err": float(np.std(K)), "T_conj_giant": tc0, "T_conj_err": float(np.std(dtc)),
            "jitter": jitter, "chi2": chi2, "dof": dof, "n": int(len(t))}


def mass_function(period_d: float, K_kms: float) -> float:
    """f(M) = P K^3 / (2 pi G) = M_wd^3 sin^3 i / (M_wd + M_giant)^2  [Msun], K of the giant."""
    return period_d * DAY * (K_kms * 1e5) ** 3 / (2 * np.pi * G_CGS) / MSUN


def expected_K(m_wd: float, m_giant: float, incl_deg: float, period_d: float) -> float:
    """Giant's semi-amplitude for given masses (km/s)."""
    mt = (m_wd + m_giant) * MSUN
    a = (G_CGS * mt * (period_d * DAY) ** 2 / (4 * np.pi ** 2)) ** (1 / 3)
    a_g = a * m_wd / (m_wd + m_giant)
    return 2 * np.pi * a_g * math.sin(math.radians(incl_deg)) / (period_d * DAY) / 1e5


def period_scan(t, v, e, periods, t_ref: float = 2455828.9):
    t, v, e = (np.asarray(x, float) for x in (t, v, e))
    chi2 = np.array([_fit_fixed(t, v, e, p, t_ref)[2] for p in periods])
    return {"periods": np.asarray(periods), "chi2": chi2, "p_best": float(periods[int(np.argmin(chi2))])}
