"""Figures for docs/notes/quasar-dipole-systematics.md, from docs/results/p1_quasar_dipole_rerun.json.

    python scripts/dipole/plot_quasar_dipole_note.py
Writes docs/figures/dipole/qd_tomography.png, qd_excess_vs_power.png, qd_directions.png
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
R = json.loads((ROOT / "docs" / "results" / "p1_quasar_dipole_rerun.json").read_text())["variants"]
FIG = ROOT / "docs" / "figures" / "dipole"
FIG.mkdir(parents=True, exist_ok=True)
CMB = (264.021, 48.253)
ZB = [(0.0, 1.0), (1.0, 1.5), (1.5, 2.0), (2.0, 2.5), (2.5, 4.5)]
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})


def tomography():
    fig, ax = plt.subplots(figsize=(7.2, 3.8))
    for cut, off, col, lab in [(40, 0.03, "#1f4e79", "|b| > 40°"), (30, -0.03, "#9bb7d4", "|b| > 30°")]:
        zc, d, e, k = [], [], [], []
        for i, (a, b) in enumerate(ZB):
            v = R.get(f"quaia20_z{i}:{cut}")
            if not v:
                continue
            zc.append(0.5 * (a + min(b, 3.5)) + off); d.append(v["D_obs"]); e.append(v["sigma_D_per_comp_clustering"])
            k.append(v["D_kin"])
        ax.errorbar(zc, d, yerr=e, fmt="o", color=col, ms=5, capsize=2, label=f"Quaia G<20, {lab}")
    kin = [R[f"quaia20_z{i}:40"]["D_kin"] for i in range(5)]
    ax.step([0, 1, 1.5, 2, 2.5, 3.5], kin + [kin[-1]], where="post", color="#c0504d", lw=1.2, label="kinematic expectation")
    ax.set_xlabel("redshift"); ax.set_ylabel("dipole amplitude D"); ax.set_ylim(0, 0.055); ax.set_xlim(0, 3.5)
    ax.axvspan(2.5, 3.5, color="0.92", lw=0)
    ax.text(2.55, 0.05, "excess here; not stars\n(DESI: 0.07 % stellar)", fontsize=8, color="0.35", va="top")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    ax.set_title("The Quaia dipole by redshift: kinematic below z = 2.5", fontsize=10)
    fig.tight_layout(); fig.savefig(FIG / "qd_tomography.png", dpi=160); plt.close(fig)


def excess_vs_power():
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    groups = [("secrest21", "#1f4e79", "CatWISE (Secrest+21)"), ("quaia20:", "#2e7d32", "Quaia G<20"),
              ("quaia20_z", "#7cb342", "Quaia G<20 redshift slices"), ("quaia20_b", "#aed581", "Quaia magnitude slices"),
              ("quaia205", "#8d6e63", "Quaia G<20.5"), ("dj_", "#c0504d", "disjoint sets (shared / CatWISE-only / Quaia-only)"),
              ("catwise", "0.6", "our June CatWISE pull (contaminated)")]
    seen = set()
    for k, v in R.items():
        if ":nosel" in k:
            continue
        for pre, col, lab in groups:
            if k.startswith(pre):
                ax.scatter(v["clustering_scale_r"], v["excess_sigma_equiv"], s=26, color=col,
                           label=None if lab in seen else lab, zorder=3)
                seen.add(lab)
                break
    ax.set_xscale("log"); ax.set_xlabel("residual large-scale power / clustering expectation  (r, ℓ = 8–60)")
    ax.set_ylabel("excess over kinematic dipole (σ)")
    ax.axvspan(0.5, 2.0, color="0.93", lw=0); ax.text(0.55, 8.1, "r ≈ 1: no excess\nlarge-scale power", fontsize=8, color="0.35", va="top")
    ax.legend(frameon=False, fontsize=7.5, loc="lower right")
    ax.set_title("Dipole excess against residual large-scale power, every variant", fontsize=10)
    fig.tight_layout(); fig.savefig(FIG / "qd_excess_vs_power.png", dpi=160); plt.close(fig)
    from scipy import stats
    ks = [k for k in R if ":nosel" not in k]
    rho = stats.spearmanr([R[k]["clustering_scale_r"] for k in ks], [R[k]["excess_sigma_equiv"] for k in ks])
    ks2 = [k for k in ks if not k.startswith("quaia205")]
    rho2 = stats.spearmanr([R[k]["clustering_scale_r"] for k in ks2], [R[k]["excess_sigma_equiv"] for k in ks2])
    print(f"Spearman all {len(ks)}: rho={rho.statistic:.2f} p={rho.pvalue:.3g}; without G<20.5 ({len(ks2)}): rho={rho2.statistic:.2f} p={rho2.pvalue:.3g}")


def directions():
    fig = plt.figure(figsize=(7.6, 4.9))
    ax = fig.add_subplot(111, projection="mollweide")
    def xy(l, b):
        lw = -np.radians(((l + 180) % 360) - 180)    # Galactic longitude increasing to the left
        return lw, np.radians(b)
    pts = [("secrest21:30", "#1f4e79", "o"), ("secrest21:40", "#1f4e79", "s"), ("secrest21:50", "#1f4e79", "^"),
           ("quaia20:30", "#2e7d32", "o"), ("quaia20:40", "#2e7d32", "s"), ("quaia20:50", "#2e7d32", "^"),
           ("quaia20_z4:40", "#7cb342", "*"), ("dj_qonly:40", "#c0504d", "D"), ("dj_conly:40", "#c0504d", "v"),
           ("dj_shared:40", "#c0504d", "P")]
    for k, c, mk in pts:
        if k in R:
            ax.scatter(*xy(R[k]["l_obs"], R[k]["b_obs"]), color=c, marker=mk, s=40, label=k, zorder=3)
    ax.scatter(*xy(*CMB), marker="x", color="k", s=70, label="CMB dipole", zorder=4)
    ax.grid(alpha=0.3); ax.set_xticklabels([])
    ax.legend(fontsize=6.5, frameon=False, loc="upper center", ncol=4, bbox_to_anchor=(0.5, -0.05))
    ax.set_title("Dipole directions (Galactic; l increases to the left)", fontsize=10)
    fig.savefig(FIG / "qd_directions.png", dpi=160, bbox_inches="tight"); plt.close(fig)


if __name__ == "__main__":
    tomography(); excess_vs_power(); directions()
    print("wrote", sorted(p.name for p in FIG.glob("qd_*.png")))
