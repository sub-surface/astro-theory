"""P5 / EXP-2026-06: the CMS 2012 dimuon spectrum from open data, plus a calibrated narrow-resonance scan.

Data: CERN Open Data record 12341 (doi:10.7483/OPENDATA.CMS.LVG5.QT81 family; "Run2012BC_DoubleMuParked_Muons"),
61.5M events from CMS Run 2012 B+C (8 TeV, ~11.6 fb^-1), reduced NanoAOD with muon kinematics and charge only.
No luminosity mask, efficiencies or momentum corrections are available in this file, so results are in events
and the mass scale is a raw-reconstruction check against the PDG, not a measurement of m_Z.

Stages
  hist      stream the ROOT file in chunks (uproot) -> data/collider/cms2012/dimuon_hist.npz
            (exactly two muons; opposite-sign and same-sign spectra, log-uniform 0.25-300 GeV, 30000 bins)
  analyse   resonance fits (J/psi, psi(2S), Upsilon(1S,2S,3S), Z), resolution model, narrow-resonance scan
            12.8-18 and 24-65 GeV (trigger turn-on excluded), figures -> docs/figures/particles/,
            numbers -> docs/results/p5_cms2012_dimuon.json
  toys      background-only toys for the look-elsewhere effect (local multiprocessing, or --modal to fan out
            on Modal: scripts/particles/modal_dimuon_toys.py), merged into the results JSON

Usage: python scripts/particles/cms2012_dimuon.py hist|analyse|toys [--modal] [--toys N]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from celestrium.particles import dimuon as D  # noqa: E402

DATA = ROOT / "data" / "collider" / "cms2012"
FILE = DATA / "Run2012BC_DoubleMuParked_Muons.root"
URL = ("https://opendata.cern.ch/eos/opendata/cms/derived-data/AOD2NanoAODOutreachTool/"
       "Run2012BC_DoubleMuParked_Muons.root")
HIST = DATA / "dimuon_hist.npz"
OUT = ROOT / "docs" / "results" / "p5_cms2012_dimuon.json"
FIG = ROOT / "docs" / "figures" / "particles"
EDGES = D.log_edges(0.25, 300.0, 30000)
# Scan segments: clear of Upsilon(3S) + 6 sigma below, the HLT_Mu17_Mu8 turn-on knee (~19-23.5 GeV, visible in
# both OS and SS pairs) in the middle, and the Z/gamma* rise above. Window and background order were fixed by the
# rule "lowest exp-poly order whose local-Z distribution has std within 10% of 1 at a 6-sigma window" (order 3:
# mean 0.03, std 1.01 over 206 masses; orders 2-3 fail with 10-sigma windows near the knee). Logged 2026-11-27.
SEGMENTS = [(12.8, 18.0), (24.0, 65.0)]
TURN_ON = (18.0, 24.0)
WINDOW, ORDER = 6.0, 3
GEN = [(11.0, 19.3), (22.2, 72.0)]   # toy-generator fit ranges (segment +- window margins)
MU = 0.1056584


def stage_hist(src: str | None = None):
    import uproot
    src = src or (str(FILE) if FILE.exists() else URL)
    os_, ss_ = np.zeros(len(EDGES) - 1, np.int64), np.zeros(len(EDGES) - 1, np.int64)
    n_ev = n_two = 0
    t0 = time.time()
    for arr in uproot.iterate(f"{src}:Events", ["nMuon", "Muon_pt", "Muon_eta", "Muon_phi", "Muon_charge"],
                              step_size="200 MB", library="np"):
        n = arr["nMuon"]
        n_ev += len(n)
        two = n == 2
        n_two += int(two.sum())
        pt = np.stack(arr["Muon_pt"][two]); eta = np.stack(arr["Muon_eta"][two])
        phi = np.stack(arr["Muon_phi"][two]); q = np.stack(arr["Muon_charge"][two])
        m = D.invariant_mass(pt[:, 0], eta[:, 0], phi[:, 0], MU, pt[:, 1], eta[:, 1], phi[:, 1], MU)
        opp = q[:, 0] != q[:, 1]
        os_ += np.histogram(m[opp], EDGES)[0]
        ss_ += np.histogram(m[~opp], EDGES)[0]
        print(f"{n_ev/1e6:6.1f}M events, {time.time()-t0:5.0f}s", flush=True)
    DATA.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(HIST, edges=EDGES, os=os_, ss=ss_, n_events=n_ev, n_two=n_two, source=src,
                        made=date.today().isoformat())
    print("wrote", HIST, n_ev, n_two)


def _load():
    h = np.load(HIST)  # self-written arrays only; no pickle
    return h["edges"], h["os"], h["ss"], h


def _merge(d):
    res = json.loads(OUT.read_text()) if OUT.exists() else {}
    res.update(d)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


def full_scan(edges, counts, sig):
    parts = [D.scan(edges, counts, lo, hi, sig, window=WINDOW, order=ORDER) for lo, hi in SEGMENTS]
    return {k: np.concatenate([q[k] for q in parts]) for k in parts[0]}


def stage_analyse():
    edges, os_, ss_, h = _load()
    P = D.PDG
    fits = {
        "J/psi": D.fit_peak(edges, os_, 2.85, 3.35, P["J/psi"], 0.03),
        "psi(2S)": D.fit_peak(edges, os_, 3.45, 3.95, P["psi(2S)"], 0.035),
        "Upsilon": D.fit_peak(edges, os_, 8.6, 11.2, P["Upsilon(1S)"], 0.08, n_peaks=3,
                              peak_offsets=(0.0, P["Upsilon(2S)"] / P["Upsilon(1S)"] - 1,
                                            P["Upsilon(3S)"] / P["Upsilon(1S)"] - 1)),
        "Z": D.fit_peak(edges, os_, 75.0, 107.0, P["Z"], 1.2, gamma=D.Z_WIDTH),
    }
    ref = {"J/psi": P["J/psi"], "psi(2S)": P["psi(2S)"], "Upsilon": P["Upsilon(1S)"], "Z": P["Z"]}
    for k, f in fits.items():
        f["pdg"] = ref[k]
        infl = max(f["dev_per_dof"], 1.0) ** 0.5   # Gaussian/Voigt shapes miss radiative tails: inflate by sqrt(dev/dof)
        f["m0_err_inflated"] = f["m0_err"] * infl
        f["scale_offset_permille"] = 1e3 * (f["m0"] / ref[k] - 1)
        f["scale_offset_err_permille"] = 1e3 * f["m0_err_inflated"] / ref[k]
    res_pts = [(fits["J/psi"]["m0"], fits["J/psi"]["sigma_rel"]),
               (fits["Upsilon"]["m0"], fits["Upsilon"]["sigma_rel"]),
               (fits["Z"]["m0"], fits["Z"]["sigma_rel"])]
    sig = D.resolution_model(res_pts)
    t0 = time.time()
    sc = full_scan(edges, os_, sig)
    z = sc["z_local"]
    i = int(np.argmax(z)); j28 = int(np.argmin(abs(sc["mass"] - 28.0)))
    print(f"scan {len(z)} masses in {time.time()-t0:.0f}s; max local Z {z[i]:.2f} at {sc['mass'][i]:.2f} GeV")
    np.savez_compressed(DATA / "scan_observed.npz", **sc)
    _merge({
        "experiment": "EXP-2026-06", "date": date.today().isoformat(),
        "script": "scripts/particles/cms2012_dimuon.py",
        "data": {"record": "https://opendata.cern.ch/record/12341", "n_events": int(h["n_events"]),
                 "n_two_muon": int(h["n_two"]), "n_os_pairs": int(os_.sum()), "n_ss_pairs": int(ss_.sum()),
                 "caveats": "no lumi mask / efficiencies / muon momentum corrections; yields in events"},
        "fits": fits,
        "resolution_points": res_pts,
        "scan": {"segments_gev": SEGMENTS, "excluded_trigger_turn_on_gev": TURN_ON, "n_masses": int(len(z)),
                 "window_sigma": WINDOW, "bkg_order": ORDER, "step_sigma": 0.5,
                 "local_z_mean": float(z.mean()), "local_z_std": float(z.std()),
                 "max_local_z": float(z[i]), "max_local_z_mass": float(sc["mass"][i]),
                 "min_local_z": float(z.min()), "min_local_z_mass": float(sc["mass"][int(np.argmin(z))]),
                 "z_local_at_28gev": float(z[j28]), "mass_nearest_28": float(sc["mass"][j28]),
                 "yield_at_28gev": float(sc["yield"][j28]), "yield_err_at_28gev": float(sc["yield_err"][j28]),
                 "yield_ul95_at_28gev": float(sc["yield_ul95"][j28]),
                 "frac_abs_z_gt_3": float(np.mean(abs(z) > 3))},
    })
    figures(edges, os_, ss_, fits, sc)


def figures(edges, os_, ss_, fits, sc, toy_max=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    FIG.mkdir(parents=True, exist_ok=True)
    k = 20
    e = edges[::k]
    n = np.add.reduceat(os_, np.arange(0, len(os_), k))[: len(e) - 1]
    s = np.add.reduceat(ss_, np.arange(0, len(ss_), k))[: len(e) - 1]
    w = np.diff(e)
    fig, ax = plt.subplots(figsize=(11, 5.2))
    ax.stairs(n / w, e, color="#1f4e79", lw=0.9, label="opposite sign")
    ax.stairs(s / w, e, color="#c0504d", lw=0.7, alpha=0.8, label="same sign (combinatorial control)")
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xlim(0.25, 300); ax.set_ylim(10, 2e8); ax.set_xlabel(r"$m_{\mu\mu}$ [GeV]"); ax.set_ylabel("events / GeV")
    for lab, m in [(r"$\eta$", 0.548), (r"$\rho,\omega$", 0.78), (r"$\phi$", 1.019), (r"J/$\psi$", 3.097),
                   (r"$\psi$(2S)", 3.686), (r"$\Upsilon$", 9.46), ("Z", 91.19)]:
        j = np.searchsorted(e, m) - 1
        ax.annotate(lab, (m, n[j] / w[j] * 1.6), ha="center", fontsize=10)
    ax.axvspan(*TURN_ON, color="0.85", alpha=0.6, lw=0)
    ax.text(np.sqrt(TURN_ON[0] * TURN_ON[1]), 30, "trigger\nturn-on", ha="center", fontsize=8, color="0.35")
    ax.set_title("CMS open data, 2012 Run B+C (8 TeV), events with exactly two muons: 61.5M events  [CERN Open Data record 12341]",
                 fontsize=10)
    ax.legend(loc="lower left", fontsize=9, frameon=False)
    fig.tight_layout(); fig.savefig(FIG / "cms2012_dimuon_spectrum.png", dpi=150); plt.close(fig)

    fig, axs = plt.subplots(2, 1, figsize=(11, 6.2), sharex=True, gridspec_kw={"height_ratios": [1.3, 1]})
    m = sc["mass"]
    for lo, hi in SEGMENTS:
        sel = (m >= lo) & (m <= hi)
        axs[0].plot(m[sel], sc["z_local"][sel], color="#1f4e79", lw=0.9)
        axs[1].plot(m[sel], sc["yield_ul95"][sel], color="#2e7d32", lw=0.9)
    for zz in (-3, -2, 2, 3):
        axs[0].axhline(zz, color="0.6", lw=0.6, ls=":")
    for a in axs:
        a.axvspan(*TURN_ON, color="0.85", alpha=0.6, lw=0)
    axs[0].axvline(28.0, color="#c0504d", lw=0.8, ls="--")
    axs[0].text(28.4, 3.3, "CMS 8 TeV 28 GeV hint\n(b-jet categories; not inclusive)", fontsize=8, color="#c0504d")
    axs[0].text(np.sqrt(TURN_ON[0] * TURN_ON[1]), -3.6, "not scanned:\ntrigger turn-on", ha="center", fontsize=8, color="0.35")
    axs[0].set_ylim(-4.2, 4.2); axs[0].set_ylabel("local Z (signed)")
    if toy_max is not None:
        q = np.quantile(toy_max, 0.95)
        axs[0].axhline(q, color="#7f7f7f", lw=0.9)
        axs[0].text(13.0, q + 0.12, f"95% of background-only toys have max local Z below {q:.2f}", fontsize=8, color="0.35")
    axs[1].set_yscale("log"); axs[1].set_ylabel("95% UL on narrow\nresonance yield [events]")
    axs[1].set_xlabel(r"$m_{\mu\mu}$ [GeV]"); axs[1].set_xscale("log")
    axs[1].set_xticks([13, 15, 18, 24, 30, 40, 50, 65]); axs[1].set_xticklabels([13, 15, 18, 24, 30, 40, 50, 65])
    fig.suptitle("Narrow dimuon resonance scan (Gaussian at detector resolution on a local exp-cubic background, $\\pm6\\sigma$ windows)",
                 fontsize=10)
    fig.tight_layout(); fig.savefig(FIG / "cms2012_dimuon_scan.png", dpi=150); plt.close(fig)


def generator(edges, os_):
    mu = os_.astype(float).copy()
    info = []
    for lo, hi in GEN:
        full, gi = D.smooth_background(edges, os_, lo, hi, order=8)
        a, b = np.searchsorted(edges, lo), np.searchsorted(edges, hi)
        mu[a:b] = full[a:b]
        info.append({"range": [lo, hi], **gi})
    return mu, info


def stage_toys(n_toys: int, use_modal: bool):
    edges, os_, ss_, _ = _load()
    res = json.loads(OUT.read_text())
    mu_full, gen = generator(edges, os_)
    t0 = time.time()
    if use_modal:
        sys.path.insert(0, str(Path(__file__).parent))
        import modal_dimuon_toys as M
        toy_max = M.run(edges, mu_full, SEGMENTS, res["resolution_points"], n_toys, WINDOW, ORDER)
    else:
        toy_max = np.concatenate([_toy_worker((edges, mu_full, res["resolution_points"], n_toys, 1000))])
    print(f"{len(toy_max)} toys in {time.time()-t0:.0f}s")
    sc = dict(np.load(DATA / "scan_observed.npz"))
    zmax = float(sc["z_local"].max())
    g = D.global_p(zmax, toy_max)
    np.save(DATA / "toy_max_z.npy", toy_max)
    res["scan"].update({"toys": g, "toy_generator": gen, "toy_max_z_quantiles_50_95_99":
                        [float(x) for x in np.quantile(toy_max, [0.5, 0.95, 0.99])]})
    _merge({"scan": res["scan"]})
    figures(edges, os_, ss_, res["fits"], sc, toy_max)
    print(json.dumps(g, indent=1))


def _toy_worker(a):
    edges, mu_full, pts, n, seed = a
    rng = np.random.default_rng(seed)
    sig = D.resolution_model(pts)
    out = np.empty(n)
    for t in range(n):
        toy = rng.poisson(mu_full)
        out[t] = full_scan(edges, toy, sig)["z_local"].max()
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["hist", "analyse", "toys"])
    ap.add_argument("--src")
    ap.add_argument("--toys", type=int, default=1000)
    ap.add_argument("--modal", action="store_true")
    a = ap.parse_args()
    {"hist": lambda: stage_hist(a.src), "analyse": stage_analyse,
     "toys": lambda: stage_toys(a.toys, a.modal)}[a.stage]()
