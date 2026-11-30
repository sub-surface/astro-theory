"""Exports: publication-style PNGs from the same view models the screen draws.

  lightcurve(view)  ZTF g/r photometry with error bars (measured: points; nothing modelled is drawn)
  finding(view)     colour cutout with a reticle, compass, scale bar and the Gaia source marked
  binary(view)      the Roche-geometry model at the current phase (labelled MODEL)
  wallpaper()       an all-sky Galactic Mollweide map of the programme targets and the dipole directions,
                    in one of several palettes, at any resolution (default 3840x2160)
Files go to data/deck/exports/ unless a path is given. Every image carries a provenance line.
"""
from __future__ import annotations

import json
import math
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "deck" / "exports"
SKY = ROOT / "site" / "src" / "data" / "sky.json"

PALETTES = {
    "paper": {"bg": "#f4efe4", "ink": "#1c1a17", "dim": "#9a9384", "acc": "#b8452c", "acc2": "#2c5f8a", "grid": "#d8d0bf"},
    "ink": {"bg": "#101114", "ink": "#e8e3d6", "dim": "#5d5a52", "acc": "#e07a4f", "acc2": "#6fa8d6", "grid": "#24262b"},
    "nocturne": {"bg": "#070a12", "ink": "#c9d4ea", "dim": "#3a4560", "acc": "#f2c46d", "acc2": "#8fb3ff", "grid": "#141b2c"},
    "plate": {"bg": "#e9e4d8", "ink": "#25221d", "dim": "#8c857a", "acc": "#25221d", "acc2": "#6b6458", "grid": "#d3ccbd"},
    "aurora": {"bg": "#06110f", "ink": "#d8f0e6", "dim": "#2f5149", "acc": "#7cf2b4", "acc2": "#c58bff", "grid": "#0e221d"},
}


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _path(name: str, path: Optional[str]) -> Path:
    p = Path(path) if path else OUT / f"{name}-{_stamp()}.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def _prov(fig, text, colour):
    fig.text(0.995, 0.005, text, ha="right", va="bottom", fontsize=6.5, color=colour, family="monospace")


def lightcurve(view: Dict, path: Optional[str] = None, palette: str = "paper") -> Path:
    plt = _plt()
    P = PALETTES[palette]
    z = view.get("ztf", {})
    if "bands" not in z:
        raise ValueError(z.get("error", "no light curve in this view"))
    fig, ax = plt.subplots(figsize=(9, 4.2), dpi=170, facecolor=P["bg"])
    ax.set_facecolor(P["bg"])
    cols = {"zg": "#3f8f5a", "zr": "#c0453a", "zi": "#7a4a9a"}
    for b, d in z["bands"].items():
        ax.errorbar(d["mjd"], d["mag"], yerr=d["err"], fmt="o", ms=2.2, lw=0.6, color=cols.get(b, P["ink"]),
                    label=f"{b} ({len(d['mjd'])})", alpha=0.85)
    ax.invert_yaxis()
    ax.set_xlabel("MJD", color=P["ink"]); ax.set_ylabel("mag (ZTF PSF)", color=P["ink"])
    ax.tick_params(colors=P["ink"], labelsize=8)
    for s in ax.spines.values():
        s.set_color(P["dim"])
    name = view.get("resolve", {}).get("name", view.get("query", ""))
    ax.set_title(f"{name}  ·  ZTF DR light curve", color=P["ink"], fontsize=10, loc="left")
    ax.legend(frameon=False, fontsize=8, labelcolor=P["ink"])
    _prov(fig, f"IRSA ZTF nph_light_curves, catflags mask 32768 · celestrium deck · {_stamp()}", P["dim"])
    p = _path("lightcurve", path)
    fig.tight_layout(); fig.savefig(p, facecolor=P["bg"]); plt.close(fig)
    return p


def finding(view: Dict, path: Optional[str] = None, fov_arcmin: float = 6.0, survey: Optional[str] = None) -> Path:
    """Finding chart: colour cutout (celestrium.archives.cutouts) with reticle, N/E compass and a 1' scale bar."""
    from celestrium.archives import cutouts
    import numpy as np
    plt = _plt()
    r = view["resolve"]
    tmp = OUT / f"_cut-{_stamp()}.png"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    src, survey_label = cutouts.color_auto(r["ra"], r["dec"], fov_arcmin=fov_arcmin, pix=900, survey=survey,
                                           out=str(tmp))
    img = plt.imread(str(src))
    fig = plt.figure(figsize=(6.4, 7.0), dpi=170, facecolor="#0b0b0d")
    ax = fig.add_axes([0.04, 0.12, 0.92, 0.84]); ax.imshow(img, origin="upper"); ax.set_axis_off()
    h, w = img.shape[:2]; cx, cy = w / 2, h / 2; g = w * 0.035
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        ax.plot([cx + dx * g, cx + dx * g * 2.4], [cy + dy * g, cy + dy * g * 2.4], color="#f2c46d", lw=1.2)
    px_per_arcmin = w / fov_arcmin
    x0, y0 = w * 0.06, h * 0.94
    ax.plot([x0, x0 + px_per_arcmin], [y0, y0], color="white", lw=1.6)
    ax.text(x0 + px_per_arcmin / 2, y0 - h * 0.015, "1′", color="white", ha="center", va="bottom", fontsize=9)
    ex, ey = w * 0.92, h * 0.92; L = w * 0.07
    ax.annotate("", (ex, ey - L), (ex, ey), arrowprops=dict(arrowstyle="-", color="white", lw=1.2))
    ax.annotate("", (ex - L, ey), (ex, ey), arrowprops=dict(arrowstyle="-", color="white", lw=1.2))
    ax.text(ex, ey - L * 1.25, "N", color="white", ha="center", fontsize=9)
    ax.text(ex - L * 1.3, ey, "E", color="white", va="center", fontsize=9)
    gaia = view.get("gaia", {})
    lines = [f"{r['name']}   {r['sexa']}   l={r['l']:.3f} b={r['b']:+.3f}"]
    if "phot_g_mean_mag" in gaia:
        from .fmt import pm
        g_ = gaia.get("phot_g_mean_mag"); par = gaia.get("parallax"); pe = gaia.get("parallax_error")
        lines.append(f"Gaia DR3 {gaia['source_id']}  G={g_:.2f}" + (f"  ϖ={pm(par, pe, 'mas')}" if par and pe else ""))
    fig.text(0.04, 0.075, lines[0], color="#e8e3d6", fontsize=8.5, family="monospace")
    if len(lines) > 1:
        fig.text(0.04, 0.045, lines[1], color="#9a9384", fontsize=7.5, family="monospace")
    _prov(fig, f"{fov_arcmin:g}′ field · cutout: {survey_label} via celestrium.archives.cutouts · {_stamp()}", "#5d5a52")
    p = _path("finding", path)
    fig.savefig(p, facecolor="#0b0b0d"); plt.close(fig)
    try:
        tmp.unlink()
    except OSError:
        pass
    return p


BSC = ROOT / "data" / "deck" / "cache" / "bsc.npz"


def bright_stars():
    """Yale Bright Star Catalogue (VizieR V/50, 9,110 stars to V ~ 6.5), cached once: Galactic l, b, V, B-V."""
    import numpy as np
    if BSC.exists():
        d = np.load(BSC)
        return d["l"], d["b"], d["v"], d["bv"]
    from astroquery.vizier import Vizier
    from astropy.coordinates import SkyCoord
    import astropy.units as u
    err = None
    for server in ("vizier.cds.unistra.fr", "vizier.cfa.harvard.edu"):
        try:
            v = Vizier(columns=["_RAJ2000", "_DEJ2000", "Vmag", "B-V"], row_limit=-1)
            v.VIZIER_SERVER = server
            t = v.get_catalogs("V/50/catalog")[0]
            break
        except Exception as e:  # noqa: BLE001
            err = e
    else:
        raise err
    ok = ~np.ma.getmaskarray(t["Vmag"])
    t = t[ok]
    g = SkyCoord(np.asarray(t["_RAJ2000"]) * u.deg, np.asarray(t["_DEJ2000"]) * u.deg).galactic
    bv = np.ma.filled(t["B-V"].astype(float), 0.6)
    BSC.parent.mkdir(parents=True, exist_ok=True)
    np.savez(BSC, l=g.l.deg, b=g.b.deg, v=np.asarray(t["Vmag"], float), bv=bv)
    return g.l.deg, g.b.deg, np.asarray(t["Vmag"], float), bv


def _bv_colour(bv):
    """B-V -> sRGB, a smooth blue-white-orange ramp (an approximation of blackbody colour, for display)."""
    import numpy as np
    stops = np.array([-0.4, 0.0, 0.4, 0.8, 1.2, 1.6, 2.0])
    rgb = np.array([[0.62, 0.72, 1.0], [0.80, 0.86, 1.0], [1.0, 0.98, 0.95], [1.0, 0.92, 0.78],
                    [1.0, 0.82, 0.60], [1.0, 0.70, 0.45], [1.0, 0.60, 0.35]])
    bv = np.clip(bv, stops[0], stops[-1])
    return np.stack([np.interp(bv, stops, rgb[:, k]) for k in range(3)], axis=1)


def _place_labels(pts, min_sep=0.11):
    """Greedy label placement: try 8 offsets around each point, keep the first that clears earlier labels."""
    placed, out = [], []
    offs = [(0.03, 0.03), (0.03, -0.07), (-0.03, 0.03), (-0.03, -0.07), (0.05, 0.09), (0.05, -0.13),
            (-0.05, 0.09), (-0.05, -0.13)]
    for x, y in pts:
        for dx, dy in offs:
            c = (x + dx, y + dy)
            if all(abs(c[0] - p[0]) > min_sep * 2.2 or abs(c[1] - p[1]) > min_sep * 0.8 for p in placed):
                break
        placed.append(c); out.append((c, "left" if dx > 0 else "right"))
    return out


def wallpaper(path: Optional[str] = None, palette: Optional[str] = None, width: int = 3840, height: int = 2160,
              seed: Optional[int] = None, stars: bool = True) -> Path:
    """All-sky Galactic Mollweide: the naked-eye sky (Yale BSC, sized by V, coloured by B-V on dark palettes), the
    1,300 programme targets, the named objects, the ecliptic, and the CMB and CatWISE dipole directions. Palette
    random unless given."""
    import numpy as np
    from astropy.coordinates import SkyCoord, BarycentricMeanEcliptic
    import astropy.units as u
    plt = _plt()
    rng = random.Random(seed)
    palette = palette or rng.choice(list(PALETTES))
    P = PALETTES[palette]
    light = palette in ("paper", "plate")
    sky = json.loads(SKY.read_text(encoding="utf-8")) if SKY.exists() else {}
    dpi = 200
    fig = plt.figure(figsize=(width / dpi, height / dpi), dpi=dpi, facecolor=P["bg"])
    ax = fig.add_axes([0.04, 0.08, 0.92, 0.84], projection="mollweide"); ax.set_facecolor(P["bg"])
    ax.grid(True, color=P["grid"], lw=0.5); ax.set_xticklabels([]); ax.set_yticklabels([])
    for s_ in ax.spines.values():
        s_.set_color(P["dim"]); s_.set_linewidth(0.6)
    scale = width / 3840

    def xy(l, b):
        l = np.asarray(l) % 360
        return -np.radians(np.where(l > 180, l - 360, l)), np.radians(np.asarray(b))

    if stars:
        try:
            l, b, v, bv = bright_stars()
            size = (6.8 - v).clip(0.2) ** 2.1 * 0.55 * scale
            if light:
                col = np.tile(np.array([int(P["ink"][i:i + 2], 16) / 255 for i in (1, 3, 5)]), (len(v), 1))
            else:
                col = _bv_colour(bv)
            alpha = np.clip(0.35 + (6.5 - v) / 8, 0.35, 1.0)
            rgba = np.concatenate([col, alpha[:, None]], axis=1)
            o = np.argsort(-v)
            ax.scatter(*xy(l[o], b[o]), s=size[o], c=rgba[o], lw=0, zorder=1)
        except Exception:  # noqa: BLE001 - offline: draw without the star field
            pass
    tg = sky.get("search") or []                       # [l, b, name, class, year]
    if tg:
        ax.scatter(*xy([t[0] for t in tg], [t[1] for t in tg]), s=9.0 * scale, marker="o", facecolors="none",
                   edgecolors=P["acc2"], alpha=0.5, lw=0.45 * scale, zorder=2)
    lam = np.linspace(0, 360, 361)
    ec = SkyCoord(lam * u.deg, 0 * u.deg, frame=BarycentricMeanEcliptic()).galactic
    x, y = xy(ec.l.deg, ec.b.deg); order = np.argsort(x)
    ax.plot(x[order], y[order], color=P["dim"], lw=0.7 * scale, ls=(0, (4, 4)), alpha=0.8, zorder=2)
    named = []
    for o in sky.get("objects", []):
        l_, b_ = o.get("l"), o.get("b")
        if l_ is None and o.get("ra") is not None:
            g = SkyCoord(o["ra"] * u.deg, o["dec"] * u.deg).galactic; l_, b_ = g.l.deg, g.b.deg
        if l_ is not None:
            X, Y = xy(l_, b_); named.append((float(X), float(Y), o.get("name", "")))
    named.sort(key=lambda p: (p[1], p[0]))
    for (X, Y, nm), ((lx, ly), ha) in zip(named, _place_labels([(p[0], p[1]) for p in named])):
        ax.scatter([X], [Y], s=70 * scale, marker="o", facecolors="none", edgecolors=P["acc"], lw=1.0 * scale, zorder=4)
        ax.scatter([X], [Y], s=4 * scale, color=P["acc"], lw=0, zorder=4)
        ax.plot([X, lx], [Y, ly + 0.012], color=P["dim"], lw=0.5 * scale, zorder=3)
        ax.text(lx, ly, nm, color=P["ink"], fontsize=11 * scale, zorder=5, ha=ha)
    for d in sky.get("directions", []):
        if d.get("l") is None:
            continue
        X, Y = xy(d["l"], d["b"])
        ax.scatter([X], [Y], s=110 * scale, marker="+", color=P["acc"], lw=1.4 * scale, zorder=6)
        ax.scatter([X], [Y], s=420 * scale, marker="o", facecolors="none", edgecolors=P["acc"], lw=0.6 * scale,
                   alpha=0.6, zorder=6)
        ax.text(X + 0.06, Y - 0.1, d.get("name", ""), color=P["acc"], fontsize=11 * scale, zorder=6)
    fig.text(0.04, 0.955, "CELESTRIUM", color=P["ink"], fontsize=20 * scale, family="monospace", weight="bold")
    fig.text(0.04, 0.93, "the naked-eye sky and the programmes' targets  ·  Galactic Mollweide, centre l = 0°, "
             "l increasing to the left", color=P["dim"], fontsize=10.5 * scale, family="monospace")
    fig.text(0.96, 0.955, "●  star (V < 6.5)    ○  nova / symbiotic target    ◎  named object    +  dipole",
             color=P["dim"], fontsize=10 * scale, family="monospace", ha="right")
    _prov(fig, f"stars: Yale BSC (V/50){' coloured by B−V' if not light else ''} · targets: 1,211 novae and "
               f"symbiotics · dipoles: Planck 2018, Secrest+21 · palette {palette}", P["dim"])
    p = _path(f"wallpaper-{palette}", path)
    fig.savefig(p, facecolor=P["bg"]); plt.close(fig)
    return p


def binary(model_params: Dict, phase: float, label: str = "", path: Optional[str] = None,
           palette: str = "ink") -> Path:
    """Roche geometry at `phase`, rendered as vector lines (same mesh as the terminal wireframe)."""
    from .wire import Binary
    plt = _plt()
    P = PALETTES[palette]
    b = Binary(q=model_params["q"], incl_deg=model_params["incl_deg"], phase=phase)
    segs, wd = b.segments()
    fig = plt.figure(figsize=(8, 6), dpi=170, facecolor=P["bg"])
    ax = fig.add_axes([0.02, 0.06, 0.96, 0.84]); ax.set_facecolor(P["bg"]); ax.set_axis_off()
    sty = {"front": dict(color=P["ink"], lw=0.7), "back": dict(color=P["dim"], lw=0.5, ls=(0, (2, 3))),
           "disc": dict(color=P["acc"], lw=1.1), "disc_back": dict(color=P["acc"], lw=0.6, alpha=0.4),
           "stream": dict(color=P["acc"], lw=0.9, ls=(0, (1, 2)))}
    for z, group in enumerate((("back", "disc_back"), ("front", "disc", "stream"))):
        for x0, y0, x1, y1, st in segs:
            if st in group:
                ax.plot([x0, x1], [y0, y1], zorder=z + 1, solid_capstyle="round", **sty[st])
    ax.scatter([wd[0]], [wd[1]], s=18, color="#ffffff", zorder=5, lw=0)
    ax.set_aspect("equal")
    fig.text(0.03, 0.95, f"{label}  MODEL", color=P["ink"], fontsize=10, family="monospace")
    fig.text(0.03, 0.92, f"q={b.q:.2f}  i={b.incl_deg:g}°  φ={phase:.3f}  (Roche equipotential through L1)",
             color=P["dim"], fontsize=8, family="monospace")
    _prov(fig, "celestrium deck · geometry is a model; masses/inclination as stated", P["dim"])
    p = _path("binary", path)
    fig.savefig(p, facecolor=P["bg"]); plt.close(fig)
    return p
