"""Images in the terminal, in the deck's own idiom.

Three ways to show a picture in character cells, all pure functions returning rows of (text, style) runs:

  dither  Braille cells, 2x4 dots each, Floyd-Steinberg dithered to one bit and drawn in the theme's ink on the
          theme's paper. Each cell takes one colour, chosen from the palette by the hue of its strongest pixel:
          grey goes to ink, colour goes to the nearer accent. Looks like an engraved plate and is the default.
  tone    Half-block cells ("▀": top pixel as foreground, bottom as background), with the image remapped onto
          the theme's palette (paper, grid, dim, ink, accents) and error-diffused.
  true    Half-block cells in true colour, contrast-stretched and sharpened: the full-screen viewer.

The gallery previews use dither (or tone); opening an image shows it in true colour. The files are never changed.

Both cell geometries give square pixels: a cell is about 1:2, so 2x4 Braille dots and 1x2 half-blocks are each square.

Speed: the full image is read once, max-pooled to at most ~1000 px (so single-pixel stars survive), contrast-
stretched, and cached by (path, mtime). Each render then works on the small base, and renders are cached too, so
scrolling a gallery or resizing costs milliseconds rather than re-filtering a 4K file on every keypress.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
EXPORTS = ROOT / "data" / "deck" / "exports"
MODES = ["dither", "tone", "true"]
BASE_MAX = 1000

Runs = List[List[Tuple[str, str]]]


def _hex(p) -> str:
    return f"#{int(p[0]):02x}{int(p[1]):02x}{int(p[2]):02x}"


def _rgb(h: str) -> np.ndarray:
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], dtype=float)


def _maxpool(a: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return a
    H, W = a.shape[0] // k * k, a.shape[1] // k * k
    a = a[:H, :W]
    return a.reshape(H // k, k, W // k, k, a.shape[2]).max(axis=(1, 3))


THUMBS = ROOT / "data" / "deck" / "cache" / "thumbs"


def _thumb_path(path: str, mtime: float) -> Path:
    return THUMBS / f"{Path(path).stem}-{int(mtime)}.png"


@lru_cache(maxsize=48)
def _base(path: str, mtime: float) -> np.ndarray:
    """RGB float array, max-pooled to <= BASE_MAX px on the long side (single-pixel stars survive).
    Decoding a 4K PNG takes ~0.5 s, so the pooled base is also kept on disk as a small PNG (~20 ms to read)."""
    from PIL import Image
    tp = _thumb_path(path, mtime)
    if tp.exists():
        try:
            with Image.open(tp) as im:
                return np.asarray(im.convert("RGB"), dtype=np.float32)
        except Exception:  # noqa: BLE001 - a broken thumbnail is rebuilt below
            pass
    with Image.open(path) as im:
        im.draft("RGB", (BASE_MAX * 2, BASE_MAX * 2))          # JPEG fast path; no-op for PNG
        a = np.asarray(im.convert("RGB"))                      # uint8: pooling is ~4x faster than float
    k = int(np.ceil(max(a.shape[:2]) / BASE_MAX))
    a = _maxpool(a, k)
    try:
        THUMBS.mkdir(parents=True, exist_ok=True)
        Image.fromarray(a).save(tp, compress_level=1)
    except OSError:
        pass
    return a.astype(np.float32)


def warm(paths) -> int:
    """Build (or load) the pooled base for each path; returns how many were ready. Used to pre-warm a gallery."""
    import time
    n = 0
    for p in paths:
        time.sleep(0.02)                          # yield to the UI thread between files
        try:
            base(p); n += 1
        except Exception:  # noqa: BLE001
            pass
    return n


def base(path) -> np.ndarray:
    p = Path(path)
    return _base(str(p), p.stat().st_mtime)


def _fit(a: np.ndarray, W: int, H: int, fit: str, fill) -> np.ndarray:
    """Resize the base array into a W x H pixel grid: 'contain' letterboxes with `fill`, 'cover' crops."""
    from PIL import Image
    h, w = a.shape[:2]
    s = min(W / w, H / h) if fit == "contain" else max(W / w, H / h)
    nw, nh = max(1, round(w * s)), max(1, round(h * s))
    im = Image.fromarray(a.astype(np.uint8)).resize((nw, nh), Image.LANCZOS)
    r = np.asarray(im, dtype=np.float32)
    out = np.empty((H, W, 3), dtype=np.float32)
    out[:] = fill
    x0, y0 = (W - nw) // 2, (H - nh) // 2
    sx, sy = max(0, -x0), max(0, -y0)
    dx, dy = max(0, x0), max(0, y0)
    cw, ch = min(nw - sx, W - dx), min(nh - sy, H - dy)
    out[dy:dy + ch, dx:dx + cw] = r[sy:sy + ch, sx:sx + cw]
    return out


def _lum(a: np.ndarray) -> np.ndarray:
    return a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722


def _inkness(a: np.ndarray) -> np.ndarray:
    """0..1: how far each pixel stands out from the image's own background (bright on dark, or dark on light)."""
    L = _lum(a) / 255.0
    return L if np.median(L) < 0.5 else 1.0 - L


def _norm(g: np.ndarray) -> np.ndarray:
    """Ink-ness with the black point at the median (the sky, or the paper): background then dithers to nothing
    instead of an even sprinkle of dots. A small dead zone and a gentle gamma keep faint haze from speckling."""
    x = _inkness(g)
    lo, hi = np.median(x), np.percentile(x, 99.5)
    x = np.clip((x - lo) / max(1e-6, hi - lo), 0, 1)
    x[x < 0.04] = 0
    return x ** 0.8


def _fs(x: np.ndarray) -> np.ndarray:
    """Floyd-Steinberg to one bit, via PIL's C implementation."""
    from PIL import Image
    im = Image.fromarray((np.clip(x, 0, 1) * 255).astype(np.uint8), "L").convert("1")
    return np.asarray(im, dtype=bool)


def _hue_pick(rgb: np.ndarray, pal: Dict[str, str]) -> np.ndarray:
    """Per pixel: 0 = ink (greyish), 1 = acc, 2 = acc2, by saturation and nearest hue."""
    import colorsys
    mx, mn = rgb.max(axis=-1), rgb.min(axis=-1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    r, g, b = [rgb[..., i] / 255 for i in range(3)]
    # hue in [0,1)
    d = np.maximum(mx - mn, 1e-6) / 255
    m = mx / 255
    h = np.where(m == r, ((g - b) / d) % 6, np.where(m == g, (b - r) / d + 2, (r - g) / d + 4)) / 6
    ha = colorsys.rgb_to_hsv(*(_rgb(pal["acc"]) / 255))
    hb = colorsys.rgb_to_hsv(*(_rgb(pal["acc2"]) / 255))

    def dist(h0):
        x = np.abs(h - h0)
        return np.minimum(x, 1 - x)
    pick = np.where(dist(ha[0]) <= dist(hb[0]), 1, 2)
    # a greyscale accent (the plate theme) can't be chosen by hue: everything is ink there
    if ha[1] < 0.15 and hb[1] < 0.15:
        pick[:] = 0
    return np.where(sat > 0.28, pick, 0)


def _runs(chars: np.ndarray, styles: np.ndarray) -> Runs:
    out = []
    for r in range(chars.shape[0]):
        row, cur, buf = [], None, []
        for ch, st in zip(chars[r], styles[r]):
            if st != cur and buf:
                row.append(("".join(buf), cur)); buf = []
            cur = st; buf.append(ch)
        if buf:
            row.append(("".join(buf), cur))
        out.append(row)
    return out


_BITS = np.array([[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]])


def dither(a: np.ndarray, cols: int, rows: int, pal: Dict[str, str], fit: str = "contain") -> Runs:
    W, H = cols * 2, rows * 4
    # letterbox with the image's own background so the margin dithers to nothing
    ink = _inkness(a)
    fill = a.reshape(-1, 3)[np.argmin(ink.ravel())]
    g = _fit(a, W, H, fit, fill)
    x = _norm(g)
    bits = _fs(x)
    code = (bits.reshape(rows, 4, cols, 2) * _BITS[None, :, None, :]).sum(axis=(1, 3))
    chars = np.vectorize(lambda c: chr(0x2800 + c) if c else " ")(code)
    # colour of each cell = hue class of its strongest pixel; faint cells drop to dim
    blk = g.reshape(rows, 4, cols, 2, 3).transpose(0, 2, 1, 3, 4).reshape(rows, cols, 8, 3)
    xb = x.reshape(rows, 4, cols, 2).transpose(0, 2, 1, 3).reshape(rows, cols, 8)
    idx = xb.argmax(axis=-1)
    strongest = np.take_along_axis(blk, idx[..., None, None], axis=2)[:, :, 0, :]
    pick = _hue_pick(strongest, pal)
    peak = xb.max(axis=-1)
    names = np.array([pal["ink"], pal["acc"], pal["acc2"]])
    fg = np.where((pick == 0) & (peak < 0.45), pal["dim"], names[pick])
    styles = np.char.add(np.char.add(fg.astype(str), " on "), pal["bg"])
    return _runs(chars, styles)


def tone(a: np.ndarray, cols: int, rows: int, pal: Dict[str, str], fit: str = "contain") -> Runs:
    """Remap onto the theme: ink-ness interpolates paper -> ink (or -> an accent for coloured pixels), then
    error-diffuse to the palette's own colours."""
    from PIL import Image
    W, H = cols, rows * 2
    ink = _inkness(a)
    fill = a.reshape(-1, 3)[np.argmin(ink.ravel())]
    g = _fit(a, W, H, fit, fill)
    x = _norm(g)[..., None]
    pick = _hue_pick(g, pal)
    target = np.stack([_rgb(pal["ink"]), _rgb(pal["acc"]), _rgb(pal["acc2"])])[pick]
    bg = _rgb(pal["bg"])
    mapped = bg + (target - bg) * np.clip(x * 1.1, 0, 1)
    swatch = [pal["bg"], pal["grid"], pal["dim"], pal["ink"], pal["acc"], pal["acc2"]]
    flat = [int(v) for h in swatch for v in _rgb(h)]
    pimg = Image.new("P", (1, 1)); pimg.putpalette(flat + flat[:3] * (256 - len(swatch)))
    q = Image.fromarray(mapped.astype(np.uint8)).quantize(palette=pimg, dither=Image.Dither.FLOYDSTEINBERG)
    ix = np.asarray(q)
    hexes = np.array(swatch)[np.clip(ix, 0, len(swatch) - 1)]
    return _halfblock_runs(hexes, rows)


def true(a: np.ndarray, cols: int, rows: int, pal: Dict[str, str], fit: str = "contain") -> Runs:
    """The full-screen viewer: true colour, contrast-stretched and sharpened after the downsample."""
    from PIL import Image, ImageFilter, ImageOps
    st = np.asarray(ImageOps.autocontrast(Image.fromarray(a.astype(np.uint8)), cutoff=0.5), dtype=np.float32)
    g = _fit(st, cols, rows * 2, fit, _rgb(pal["bg"]))
    im = Image.fromarray(np.clip(g, 0, 255).astype(np.uint8)).filter(
        ImageFilter.UnsharpMask(radius=1.2, percent=80, threshold=2))
    q = np.asarray(im)
    hexes = np.vectorize(lambda r, gg, b: f"#{r:02x}{gg:02x}{b:02x}")(q[..., 0], q[..., 1], q[..., 2])
    return _halfblock_runs(hexes, rows)


def _halfblock_runs(hexes: np.ndarray, rows: int) -> Runs:
    top, bot = hexes[0:rows * 2:2], hexes[1:rows * 2:2]
    styles = np.char.add(np.char.add(top.astype(str), " on "), bot.astype(str))
    chars = np.full(styles.shape, "▀")
    return _runs(chars, styles)


RENDERERS = {"dither": dither, "tone": tone, "true": true}


@lru_cache(maxsize=64)
def _render(path: str, mtime: float, cols: int, rows: int, mode: str, pal_items: tuple, fit: str) -> Runs:
    return RENDERERS[mode](_base(path, mtime), cols, rows, dict(pal_items), fit)


def render(path, cols: int, rows: int, mode: str = "dither", pal: Optional[Dict[str, str]] = None,
           fit: str = "contain") -> Runs:
    from .export import PALETTES
    pal = pal or PALETTES["ink"]
    p = Path(path)
    return _render(str(p), p.stat().st_mtime, cols, rows, mode if mode in RENDERERS else "dither",
                   tuple(sorted(pal.items())), fit)


def halfblock(path, cols: int, rows: int, bg: str = "#000000", fit: str = "contain",
              enhance: bool = True) -> Runs:
    """True-colour half-blocks (kept for callers and tests). enhance=False skips the stretch."""
    from .export import PALETTES
    pal = {**PALETTES["ink"], "bg": bg}
    if enhance:
        return render(path, cols, rows, "true", pal, fit)
    from PIL import Image
    with Image.open(path) as im:
        a = np.asarray(im.convert("RGB"), dtype=np.float32)
    return true(a, cols, rows, pal, fit)


def gallery(limit: int = 200) -> List[Path]:
    """Exports newest first (wallpapers, finding charts, light curves, binary models)."""
    if not EXPORTS.exists():
        return []
    files = [p for p in EXPORTS.glob("*.png") if not p.name.startswith("_")]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)[:limit]


def describe(p: Path) -> str:
    kind = p.stem.split("-")[0]
    return {"wallpaper": "wallpaper", "finding": "finding chart", "lightcurve": "light curve",
            "binary": "binary model"}.get(kind, kind)


def size_info(p: Path) -> Optional[str]:
    try:
        from PIL import Image
        with Image.open(p) as im:
            return f"{im.width}×{im.height}"
    except Exception:  # noqa: BLE001
        return None
