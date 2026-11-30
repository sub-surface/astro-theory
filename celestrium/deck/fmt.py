"""The uncertainty grammar. The deck never prints a naked measurement.

    pm(0.0328, 0.0109)        -> "0.033 ± 0.011"
    pm(23.77, 1.5, "km/s")    -> "23.8 ± 1.5 km/s"
    sig_style(3.4)            -> "sig3"   (style class by significance)
Rounding follows the PDG rule: the error keeps two significant figures when its leading digits are 100-354, one
when 355-949 (rounded up to 1000 -> two figures), and the value is rounded to the error's last decimal place.
"""
from __future__ import annotations

import math
from typing import Optional


def _pdg_digits(err: float) -> int:
    """Significant figures to keep on an uncertainty (PDG 2024 rounding rule)."""
    if not (err > 0) or not math.isfinite(err):
        return 2
    lead = int(f"{err:.2e}".replace(".", "")[:3])
    return 2 if lead < 355 else 1 if lead < 950 else 2


def round_pair(value: float, err: float):
    """(value_str, err_str) rounded consistently."""
    if err is None or not math.isfinite(err) or err <= 0:
        return (f"{value:.4g}", None)
    nd = _pdg_digits(err)
    exp = math.floor(math.log10(err))
    dec = -(exp - nd + 1)
    e_r = round(err, dec)
    if e_r >= 10 ** (exp + 1) and nd == 1:          # e.g. 0.96 -> 1.0
        dec = max(dec - 1, -12)
        e_r = round(err, dec)
    if dec > 0:
        return (f"{value:.{dec}f}", f"{e_r:.{dec}f}")
    return (f"{round(value, dec):.0f}", f"{e_r:.0f}")


def pm(value: Optional[float], err: Optional[float], unit: str = "") -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "—"
    v, e = round_pair(float(value), float(err) if err is not None else float("nan"))
    s = f"{v} ± {e}" if e is not None else f"{v} (no error)"
    return f"{s} {unit}".rstrip()


def sig_style(z: Optional[float]) -> str:
    """Style class for a significance: sig0 (<1σ), sig1 (1-2), sig2 (2-3), sig3 (>=3)."""
    if z is None or not math.isfinite(z):
        return "sig0"
    z = abs(z)
    return "sig3" if z >= 3 else "sig2" if z >= 2 else "sig1" if z >= 1 else "sig0"


def sexa(ra: float, dec: float) -> str:
    """RA/Dec as 'hh:mm:ss.ss ±dd:mm:ss.s' with rounding before carry (no 59.999 -> 60)."""
    t = round((ra % 360) / 15 * 3600, 2)
    t %= 86400
    h, rem = divmod(t, 3600); m, s = divmod(rem, 60)
    sign = "-" if dec < 0 else "+"
    d = round(abs(dec) * 3600, 1)
    dd, rem = divmod(d, 3600); dm, ds = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:05.2f} {sign}{int(dd):02d}:{int(dm):02d}:{ds:04.1f}"


def ago(seconds: float) -> str:
    s = abs(seconds)
    if s < 90:
        return f"{s:.0f} s"
    if s < 5400:
        return f"{s / 60:.0f} min"
    if s < 2 * 86400:
        return f"{s / 3600:.0f} h"
    return f"{s / 86400:.0f} d"


def countdown(days: float) -> str:
    if days < 0:
        return "open"
    if days < 1:
        return f"T−{days * 24:.0f}h"
    if days < 60:
        return f"T−{days:.0f}d"
    return f"T−{days / 30.4:.0f}mo"


# ------------------------------------------------------------------------------------------------- clock
def _clock_mode() -> str:
    from .paths import read_settings
    return "local" if read_settings().get("clock") == "local" else "utc"


def clock(utc, fmt: str = "%H:%M", mode: Optional[str] = None) -> str:
    """A UTC time for display: unchanged with the zone suffix in UTC mode, converted to the machine's zone in local
    mode. `utc` is a datetime, a "YYYY-MM-DD HH:MM" string or a bare "HH:MM" (taken as today, UTC). Models and the
    agent protocol stay in UTC; only the screen converts."""
    from datetime import datetime, timezone
    mode = mode or _clock_mode()
    if isinstance(utc, str):
        s = utc.strip()
        if len(s) <= 5:
            d = datetime.now(timezone.utc)
            h, m = (int(x) for x in s.split(":"))
            utc = d.replace(hour=h % 24, minute=m, second=0, microsecond=0)
        else:
            utc = datetime.strptime(s[:16], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    if utc.tzinfo is None:
        utc = utc.replace(tzinfo=timezone.utc)
    if mode == "local":
        loc = utc.astimezone()
        return loc.strftime(fmt) + " " + (loc.tzname() or "local")
    return utc.strftime(fmt) + " UTC"


def clock_range(a: str, b: str, mode: Optional[str] = None) -> str:
    """'HH:MM–HH:MM ZONE' for a pair of UTC 'HH:MM' strings."""
    x, y = clock(a, mode=mode), clock(b, mode=mode)
    return x.rsplit(" ", 1)[0] + "–" + y
