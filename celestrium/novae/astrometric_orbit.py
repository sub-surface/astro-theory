"""Photocentre orbits from Gaia epoch astrometry (along-scan abscissae), for the T CrB DR4 prediction P4.

Model, one row per field-of-view transit i (along-scan abscissa w_i, error s_i, scan angle psi_i, parallax factor
f_i, time t_i in days):

    w = da*.sin(psi) + dd.cos(psi) + plx.f + (pma*.sin(psi) + pmd.cos(psi)).tau
        + (B.X + G.Y).sin(psi) + (A.X + F.Y).cos(psi)

with tau = (t - t_ref)/365.25 yr and, for a circular orbit at fixed period P, X = cos(2 pi t/P), Y = sin(2 pi t/P).
The orbital phase is absorbed by the linear Thiele-Innes constants A, B, F, G, so at fixed P the whole fit is
linear least squares: 5 astrometric + 4 orbital parameters. From the constants (circular orbit):

    u = (A^2 + B^2 + F^2 + G^2)/2,  v = A.G - B.F
    alpha = sqrt(u + sqrt(u^2 - v^2))  (photocentre semi-major axis),  cos i = v / alpha^2

Detection is the nested F-test (9 vs 5 parameters). Under H1 the 9-parameter chi^2 cannot exceed the 5-parameter
one (CLAUDE.md L.1), and linear least squares guarantees it. Errors: a jitter term is added in quadrature so that
chi^2/dof = 1, then Monte Carlo over noise realisations. alpha is positive-definite, so at low S/N it is biased
high; `fit` reports the bias measured by refitting pure-noise copies of the data (alpha_null).
Pure numpy; nothing here touches the network.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Optional

import numpy as np


def design(t, psi, f, P: Optional[float], t_ref: float) -> np.ndarray:
    s, c = np.sin(psi), np.cos(psi)
    tau = (t - t_ref) / 365.25
    cols = [s, c, f, s * tau, c * tau]
    if P:
        X, Y = np.cos(2 * np.pi * t / P), np.sin(2 * np.pi * t / P)
        cols += [X * c, X * s, Y * c, Y * s]          # A, B, F, G
    return np.stack(cols, axis=1)


def _wls(M, w, s):
    Wm = M / s[:, None]
    beta, *_ = np.linalg.lstsq(Wm, w / s, rcond=None)
    chi2 = float(np.sum(((w - M @ beta) / s) ** 2))
    return beta, chi2


def thiele_innes(A, B, F, G):
    u = (A * A + B * B + F * F + G * G) / 2
    v = A * G - B * F
    alpha = np.sqrt(u + np.sqrt(np.maximum(u * u - v * v, 0)))
    cosi = np.where(alpha > 0, v / np.maximum(alpha, 1e-12) ** 2, 0.0)
    return alpha, cosi


@dataclass
class OrbitFit:
    n: int
    period_d: float
    chi2_single: float
    chi2_orbit: float
    F: float
    p_value: float
    jitter_mas: float
    alpha_mas: float
    alpha_lo_mas: float        # 16th percentile (MC)
    alpha_hi_mas: float        # 84th
    alpha_sd_mas: float
    alpha_null_mas: float      # median alpha fitted to noise-only copies: the positive bias floor
    cos_i: float
    plx_mas: float
    plx_err_mas: float

    def as_dict(self) -> Dict:
        return asdict(self)


def fit(t, psi, f, w, s, P: float, n_mc: int = 2000, seed: int = 1) -> OrbitFit:
    t, psi, f, w, s = (np.asarray(x, float) for x in (t, psi, f, w, s))
    t_ref = float(np.median(t))
    M0, M1 = design(t, psi, f, None, t_ref), design(t, psi, f, P, t_ref)
    _, chi0 = _wls(M0, w, s)
    b1, chi1 = _wls(M1, w, s)
    n, k0, k1 = len(w), M0.shape[1], M1.shape[1]
    dof = n - k1
    # jitter so that chi2/dof = 1 for the orbit model (never shrinks the quoted errors)
    jit = 0.0
    if chi1 / dof > 1:
        lo, hi = 0.0, float(np.std(w)) * 3 + 1e-9
        for _ in range(60):
            mid = (lo + hi) / 2
            _, c = _wls(M1, w, np.sqrt(s * s + mid * mid))
            lo, hi = (mid, hi) if c / dof > 1 else (lo, mid)
        jit = hi
    se = np.sqrt(s * s + jit * jit)
    _, chi0 = _wls(M0, w, se)
    b1, chi1 = _wls(M1, w, se)
    Fstat = ((chi0 - chi1) / (k1 - k0)) / (chi1 / dof)
    from scipy.stats import f as fdist
    p = float(fdist.sf(Fstat, k1 - k0, dof))
    alpha, cosi = thiele_innes(*b1[5:9])
    # Monte Carlo: refit model + noise, and noise alone (bias floor)
    rng = np.random.default_rng(seed)
    model = M1 @ b1
    Wm = M1 / se[:, None]
    pinv = np.linalg.pinv(Wm)
    noise = rng.normal(size=(n_mc, n)) * se
    bm = (pinv @ ((model + noise) / se).T).T
    bn = (pinv @ (noise / se).T).T
    a_mc, _ = thiele_innes(*bm[:, 5:9].T)
    a_null, _ = thiele_innes(*bn[:, 5:9].T)
    cov = np.linalg.inv(Wm.T @ Wm)
    return OrbitFit(n=n, period_d=P, chi2_single=chi0, chi2_orbit=chi1, F=float(Fstat), p_value=p,
                    jitter_mas=jit, alpha_mas=float(alpha), alpha_lo_mas=float(np.percentile(a_mc, 16)),
                    alpha_hi_mas=float(np.percentile(a_mc, 84)), alpha_sd_mas=float(np.std(a_mc)),
                    alpha_null_mas=float(np.median(a_null)), cos_i=float(cosi), plx_mas=float(b1[2]),
                    plx_err_mas=float(np.sqrt(cov[2, 2])))


def period_scan(t, psi, f, w, s, periods) -> np.ndarray:
    """Delta chi^2 (single-star minus orbit) at each trial period; errors as given (no jitter)."""
    t, psi, f, w, s = (np.asarray(x, float) for x in (t, psi, f, w, s))
    t_ref = float(np.median(t))
    _, chi0 = _wls(design(t, psi, f, None, t_ref), w, s)
    return np.array([chi0 - _wls(design(t, psi, f, P, t_ref), w, s)[1] for P in periods])


def synthetic_scan(n_visits: int = 45, span_d: float = 2010.0, seed: int = 0):
    """A Gaia-like sampling for injection tests: visits at irregular ~45 d gaps, each a pair of FoV transits
    106 min apart, scan angle drifting slowly within a visit and random between visits, and a parallax factor
    from a circular Earth orbit projected on the scan direction (ecliptic-ish source). Not the real scanning law;
    good enough to test that the fitter separates parallax, motion and a ~227 d orbit."""
    rng = np.random.default_rng(seed)
    starts = np.sort(rng.uniform(0, span_d, n_visits))
    t = np.concatenate([[x, x + 106 / 1440] for x in starts])
    psi = np.repeat(rng.uniform(0, 2 * np.pi, n_visits), 2) + rng.normal(0, 0.02, 2 * n_visits)
    lam = 2 * np.pi * t / 365.25
    f = np.sin(psi) * np.cos(lam) + 0.6 * np.cos(psi) * np.sin(lam)
    return t, psi, f


def inject(t, psi, f, alpha_mas: float, P: float, sigma_mas: float, plx: float = 1.092, cosi: float = 0.5,
           seed: int = 0):
    """Along-scan abscissae for a source with parallax plx and a circular photocentre orbit (alpha, i, random
    node and phase), plus white noise sigma."""
    rng = np.random.default_rng(seed)
    om, ph = rng.uniform(0, 2 * np.pi, 2)
    # Thiele-Innes for e = 0, argument of periastron 0, node om
    ci = cosi
    A = alpha_mas * np.cos(om)
    B = alpha_mas * np.sin(om)
    F = -alpha_mas * np.sin(om) * ci
    G = alpha_mas * np.cos(om) * ci
    X, Y = np.cos(2 * np.pi * t / P + ph), np.sin(2 * np.pi * t / P + ph)
    w = plx * f + (B * X + G * Y) * np.sin(psi) + (A * X + F * Y) * np.cos(psi)
    return w + rng.normal(0, sigma_mas, len(t)), np.full(len(t), sigma_mas)
