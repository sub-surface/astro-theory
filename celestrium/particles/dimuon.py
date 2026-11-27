"""Dimuon spectra from open collider data: histogramming, resonance fits, narrow-resonance scan.

Pure functions over histograms, so they test hermetically (tests/test_dimuon.py). The data path is
scripts/particles/cms2012_dimuon.py.

Conventions
- Histograms are log-uniform in m (`log_edges`), so a narrow resonance spans a near-constant number of
  bins at any mass when resolution scales with m.
- All fits are binned Poisson maximum likelihood, using deviance 2*sum(mu - n + n ln(n/mu)).
- The scan fits a Gaussian of fixed width sigma(m0) on a local smooth background (exp of a quadratic in
  ln m) in a +-W*sigma window. The signal yield is free and may be negative. The local significance is
  Z = sign(s) * sqrt(q0) with q0 = 2 * Delta lnL. The global significance comes from background-only toys
  (`toy_max_z`), never from an asymptotic trials-factor formula.
"""
from __future__ import annotations

import math
from typing import Callable, Dict, Optional, Sequence, Tuple

import numpy as np
from scipy import optimize, special, stats

# PDG 2024 masses (GeV) used for scale checks
PDG = {"J/psi": 3.096900, "psi(2S)": 3.686097, "Upsilon(1S)": 9.46040, "Upsilon(2S)": 10.02326,
       "Upsilon(3S)": 10.3552, "Z": 91.1880}
Z_WIDTH = 2.4955


def log_edges(lo: float, hi: float, n: int) -> np.ndarray:
    return np.geomspace(lo, hi, n + 1)


def invariant_mass(pt1, eta1, phi1, m1, pt2, eta2, phi2, m2):
    """Invariant mass of two massive particles (vectorised; GeV)."""
    e1 = np.sqrt((pt1 * np.cosh(eta1)) ** 2 + m1 ** 2)
    e2 = np.sqrt((pt2 * np.cosh(eta2)) ** 2 + m2 ** 2)
    px = pt1 * np.cos(phi1) + pt2 * np.cos(phi2)
    py = pt1 * np.sin(phi1) + pt2 * np.sin(phi2)
    pz = pt1 * np.sinh(eta1) + pt2 * np.sinh(eta2)
    m2tot = (e1 + e2) ** 2 - px ** 2 - py ** 2 - pz ** 2
    return np.sqrt(np.clip(m2tot, 0.0, None))


def poisson_deviance(n: np.ndarray, mu: np.ndarray) -> float:
    mu = np.clip(mu, 1e-300, None)
    t = mu - n
    nz = n > 0
    t[nz] += n[nz] * np.log(n[nz] / mu[nz])
    return 2.0 * float(t.sum())


def _gauss_in_bins(edges, m0, sigma):
    cdf = special.ndtr((edges - m0) / sigma)
    return np.diff(cdf)


def _voigt_in_bins(edges, m0, sigma, gamma):
    c = 0.5 * (edges[1:] + edges[:-1])
    w = np.diff(edges)
    return special.voigt_profile(c - m0, sigma, gamma / 2.0) * w


def fit_peak(edges: np.ndarray, counts: np.ndarray, lo: float, hi: float, m_guess: float,
             sigma_guess: float, gamma: Optional[float] = None, n_peaks: int = 1,
             peak_offsets: Sequence[float] = (0.0,), bkg_order: int = 2) -> Dict:
    """Fit Gaussian (or Voigt with fixed natural width gamma) peak(s) on exp(poly(x)) background.

    With n_peaks > 1 the peaks share one fractional resolution sigma/m and have fixed mass ratios
    m_k = m0 * (1 + peak_offsets[k]), e.g. the Upsilon(1S,2S,3S) family. The mass splittings come out of
    the free m0 and the ratios are pinned to PDG ratios, so the momentum scale stays one number.
    Returns fitted m0, sigma, yields, their Hessian errors, and the deviance per degree of freedom.
    """
    sel = slice(np.searchsorted(edges, lo), np.searchsorted(edges, hi))
    e = edges[sel.start: sel.stop + 1]
    n = counts[sel.start: sel.stop].astype(float)
    c = np.log(0.5 * (e[1:] + e[:-1]) / m_guess)
    offs = list(peak_offsets)[:n_peaks]

    def model(p):
        m0, rel = p[0], p[1]
        yields = p[2: 2 + n_peaks]
        b = p[2 + n_peaks:]
        bkg = np.exp(np.polyval(b[::-1], c)) * np.diff(e) / np.diff(e).mean()
        sig = np.zeros_like(n)
        for k, y in enumerate(yields):
            mk = m0 * (1.0 + offs[k])
            prof = (_voigt_in_bins(e, mk, rel * mk, gamma) if gamma else _gauss_in_bins(e, mk, rel * mk))
            sig = sig + y * prof
        return bkg + sig

    nb = bkg_order + 1
    side = np.r_[n[:5], n[-5:]].mean()
    p0 = np.r_[m_guess, sigma_guess / m_guess, [max(n.sum() - side * len(n), 10.0) / n_peaks] * n_peaks,
               [math.log(max(side, 1.0))] + [0.0] * bkg_order]
    f = lambda p: poisson_deviance(n, model(p)) if p[1] > 0 else 1e30
    r = optimize.minimize(f, p0, method="Nelder-Mead", options={"maxiter": 40000, "maxfev": 40000,
                                                                "xatol": 1e-9, "fatol": 1e-6})
    r = optimize.minimize(f, r.x, method="BFGS")
    err = np.full(len(r.x), np.nan)
    try:
        H = _hessian(f, r.x)
        cov = np.linalg.inv(0.5 * H)
        err = np.sqrt(np.clip(np.diag(cov), 0, None))
    except np.linalg.LinAlgError:
        pass
    ndof = len(n) - len(r.x)
    return {"m0": float(r.x[0]), "m0_err": float(err[0]), "sigma_rel": float(r.x[1]),
            "sigma_rel_err": float(err[1]), "yields": [float(v) for v in r.x[2: 2 + n_peaks]],
            "yields_err": [float(v) for v in err[2: 2 + n_peaks]], "deviance": float(r.fun),
            "ndof": int(ndof), "dev_per_dof": float(r.fun / max(ndof, 1)), "window": [lo, hi],
            "model": "voigt" if gamma else "gauss"}


def _hessian(f, x, rel=1e-4):
    x = np.asarray(x, float)
    h = np.maximum(np.abs(x) * rel, 1e-7)
    k = len(x)
    H = np.empty((k, k))
    f0 = f(x)
    for i in range(k):
        for j in range(i, k):
            ei = np.zeros(k); ei[i] = h[i]
            ej = np.zeros(k); ej[j] = h[j]
            if i == j:
                v = (f(x + ei) - 2 * f0 + f(x - ei)) / h[i] ** 2
            else:
                v = (f(x + ei + ej) - f(x + ei - ej) - f(x - ei + ej) + f(x - ei - ej)) / (4 * h[i] * h[j])
            H[i, j] = H[j, i] = v
    return H


def resolution_model(points: Sequence[Tuple[float, float]]) -> Callable[[np.ndarray], np.ndarray]:
    """sigma(m)/m interpolated linearly in ln m between calibration resonances (flat outside)."""
    pts = sorted(points)
    lm = np.log([p[0] for p in pts])
    rr = np.array([p[1] for p in pts])
    return lambda m: np.interp(np.log(m), lm, rr) * np.asarray(m)


def _local_fit(e, n, m0, sigma, with_signal: bool, order: int = 2):
    """Poisson fit of exp(poly_order(u)) [+ s * Gaussian] in one window; u = ln(m/m0) scaled to [-1, 1].

    Returns (deviance, params, sigma_s), where sigma_s comes from the analytic Poisson Fisher matrix
    I_jk = sum dmu/dtheta_j dmu/dtheta_k / mu at the fit, including the background-yield correlations.
    """
    c = np.log(0.5 * (e[1:] + e[:-1]) / m0)
    half = max(abs(c[0]), abs(c[-1]), 1e-12)
    u = c / half
    prof = _gauss_in_bins(e, m0, sigma)
    lw = np.log(np.diff(e) / np.diff(e).mean())
    V = np.vander(u, order + 1, increasing=True)          # columns u^0 .. u^order
    k = order + 1

    def mu(p):
        bk = np.exp(V @ p[:k] + lw)
        return bk + (p[k] * prof if with_signal else 0.0), bk

    def f(p):
        m, _ = mu(p)
        return 1e30 if np.any(m <= 0) else poisson_deviance(n, m)

    def grad(p):
        m, bk = mu(p)
        if np.any(m <= 0):
            return np.zeros_like(p)
        w = 2.0 * (1.0 - n / m)                            # d deviance / d mu
        g = V.T @ (w * bk)
        return np.r_[g, w @ prof] if with_signal else g

    p0 = np.zeros(k)
    p0[:] = np.linalg.lstsq(V, np.log(np.clip(n, 1, None)) - lw, rcond=None)[0]
    if with_signal:
        p0 = np.r_[p0, 0.0]
    r = optimize.minimize(f, p0, jac=grad, method="BFGS", options={"gtol": 1e-6, "maxiter": 2000})
    s_err = float("nan")
    if with_signal:
        m, bk = mu(r.x)
        J = np.column_stack([V * bk[:, None], prof])
        info = J.T @ (J / np.clip(m, 1e-12, None)[:, None])
        try:
            s_err = math.sqrt(max(np.linalg.inv(info)[k, k], 0.0))
        except np.linalg.LinAlgError:
            pass
        return r.fun, np.r_[r.x, s_err]
    return r.fun, np.r_[r.x, 0.0, s_err]


def scan(edges: np.ndarray, counts: np.ndarray, m_lo: float, m_hi: float,
         sigma_of_m: Callable, window: float = 10.0, step: float = 0.5, order: int = 2) -> Dict[str, np.ndarray]:
    """Narrow-resonance scan; returns mass grid, local Z, fitted yield, its error and 95% upper limit."""
    masses = []
    m = m_lo
    while m <= m_hi:
        masses.append(m)
        m += step * float(sigma_of_m(m))
    masses = np.array(masses)
    z = np.empty(len(masses)); s = np.empty(len(masses)); se = np.empty(len(masses)); ul = np.empty(len(masses))
    for i, m0 in enumerate(masses):
        sg = float(sigma_of_m(m0))
        a, b = np.searchsorted(edges, m0 - window * sg), np.searchsorted(edges, m0 + window * sg)
        e, n = edges[a: b + 1], counts[a:b].astype(float)
        d0, _ = _local_fit(e, n, m0, sg, False, order)
        d1, p1 = _local_fit(e, n, m0, sg, True, order)
        q0 = max(d0 - d1, 0.0)
        z[i] = math.copysign(math.sqrt(q0), p1[order + 1])
        s[i] = p1[order + 1]
        se[i] = p1[order + 2]
        # 95% CL one-sided UL on the yield: max(s_hat, 0) + 1.645 sigma_s (Wald; thousands of events per window)
        ul[i] = max(s[i], 0.0) + 1.645 * se[i]
    return {"mass": masses, "z_local": z, "yield": s, "yield_err": se, "yield_ul95": ul}


def smooth_background(edges, counts, lo, hi, order=7):
    """Global smooth generator for toys: exp(poly(ln m)) fitted by Poisson ML over [lo, hi]."""
    a, b = np.searchsorted(edges, lo), np.searchsorted(edges, hi)
    e, n = edges[a: b + 1], counts[a:b].astype(float)
    c = np.log(0.5 * (e[1:] + e[:-1]))
    c = (c - c.mean()) / c.std()
    p0 = np.polyfit(c, np.log(np.clip(n, 1, None)), order)
    f = lambda p: poisson_deviance(n, np.exp(np.polyval(p, c)))
    r = optimize.minimize(f, p0, method="BFGS")
    r = optimize.minimize(f, r.x, method="Nelder-Mead", options={"maxiter": 20000})
    mu = np.exp(np.polyval(r.x, c))
    full = counts.astype(float).copy()
    full[a:b] = mu
    return full, {"deviance": float(r.fun), "ndof": int(len(n) - order - 1)}


def toy_max_z(edges, mu_full, m_lo, m_hi, sigma_of_m, n_toys, seed=0, **kw) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out = np.empty(n_toys)
    for t in range(n_toys):
        toy = rng.poisson(mu_full)
        out[t] = scan(edges, toy, m_lo, m_hi, sigma_of_m, **kw)["z_local"].max()
    return out


def global_p(z_obs_max: float, toy_max: np.ndarray) -> Dict[str, float]:
    k = int((toy_max >= z_obs_max).sum())
    n = len(toy_max)
    p = (k + 1) / (n + 1)
    lo, hi = stats.beta.ppf([0.025, 0.975], k + 1, n - k + 1)
    return {"p_global": p, "p_global_ci95": [float(lo), float(hi)], "z_global": float(stats.norm.isf(p)),
            "n_toys": n, "n_exceed": k}
