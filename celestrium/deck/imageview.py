"""Images in the terminal, in the deck's own idiom: half-block cells.

Each character cell shows two vertically stacked pixels: "▀" with the top pixel as foreground and the bottom one as
background. That gives square-ish pixels at twice the vertical resolution of text, in true colour, with no terminal
graphics protocol, so it works everywhere the deck does (and in a screenshot). Pure: rows of (text, style) runs.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
EXPORTS = ROOT / "data" / "deck" / "exports"


def _hex(p) -> str:
    return f"#{int(p[0]):02x}{int(p[1]):02x}{int(p[2]):02x}"


def halfblock(path, cols: int, rows: int, bg: str = "#000000", fit: str = "contain",
              enhance: bool = True) -> List[List[Tuple[str, str]]]:
    """Render an image into cols x rows cells (2 pixels per cell vertically). fit='contain' letterboxes onto bg.
    enhance=True stretches contrast (0.5 % clip) and sharpens after downsampling: a ~150x90-pixel preview of a
    4K star field otherwise turns to grey mush. Preview only; the file is untouched."""
    from PIL import Image, ImageFilter, ImageOps
    im = Image.open(path).convert("RGB")
    if enhance:
        # max-pool first so single-pixel stars survive the downsample, then stretch
        f = max(1, min(im.width // (cols * 2), im.height // (rows * 4)))
        if f > 1:
            im = im.filter(ImageFilter.MaxFilter(3 if f < 4 else 5))
        im = ImageOps.autocontrast(im, cutoff=0.5)
    W, H = cols, rows * 2
    if fit == "contain":
        s = min(W / im.width, H / im.height)
        w, h = max(1, int(im.width * s)), max(1, int(im.height * s))
        im = im.resize((w, h), Image.LANCZOS)
        canvas = Image.new("RGB", (W, H), tuple(int(bg[i:i + 2], 16) for i in (1, 3, 5)))
        canvas.paste(im, ((W - w) // 2, (H - h) // 2 // 2 * 2))
        im = canvas
    else:
        im = im.resize((W, H), Image.LANCZOS)
    if enhance:
        im = im.filter(ImageFilter.UnsharpMask(radius=1.2, percent=80, threshold=2))
    px = im.load()
    out = []
    for r in range(rows):
        row, cur, n = [], None, 0
        for c in range(cols):
            st = f"{_hex(px[c, 2 * r])} on {_hex(px[c, 2 * r + 1])}"
            if st == cur:
                n += 1
            else:
                if cur is not None:
                    row.append(("▀" * n, cur))
                cur, n = st, 1
        row.append(("▀" * n, cur))
        out.append(row)
    return out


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
