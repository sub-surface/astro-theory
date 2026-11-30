"""The local sky: sidereal time, Sun, Moon, twilight and target altitude for the observer in .env.

OBS_NAME / OBS_LAT / OBS_LON / OBS_HEIGHT_M live in the git-ignored .env. Nothing here goes to the site.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Site:
    name: str
    lat: float
    lon: float
    height: float = 0.0


def site() -> Optional[Site]:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    try:
        return Site(os.environ.get("OBS_NAME", "site"), float(os.environ["OBS_LAT"]), float(os.environ["OBS_LON"]),
                    float(os.environ.get("OBS_HEIGHT_M", 0)))
    except (KeyError, ValueError):
        return None


def _loc(s: Site):
    import astropy.units as u
    from astropy.coordinates import EarthLocation
    return EarthLocation(lat=s.lat * u.deg, lon=s.lon * u.deg, height=s.height * u.m)


TWILIGHT = [(-0.833, "day"), (-6, "civil twilight"), (-12, "nautical twilight"), (-18, "astronomical twilight")]


def twilight(sun_alt: float) -> str:
    for lim, name in TWILIGHT:
        if sun_alt > lim:
            return name
    return "night"


def moon_glyph(illum: float) -> str:
    return "○" if illum < 0.06 else "◔" if illum < 0.35 else "◑" if illum < 0.65 else "◕" if illum < 0.94 else "●"


def now(s: Optional[Site] = None, when: Optional[datetime] = None) -> Dict:
    """Sky state at `when` (UTC now by default)."""
    import numpy as np
    import astropy.units as u
    from astropy.coordinates import AltAz, get_body, get_sun
    from astropy.time import Time
    s = s or site()
    when = when or datetime.now(timezone.utc)
    t = Time(when)
    out = {"utc": when.strftime("%Y-%m-%d %H:%M"), "site": None}
    if s is None:
        return out
    loc = _loc(s)
    frame = AltAz(obstime=t, location=loc)
    sun = get_sun(t); moon = get_body("moon", t, loc); moon_geo = get_body("moon", t)
    sun_alt = float(sun.transform_to(frame).alt.deg); moon_alt = float(moon.transform_to(frame).alt.deg)
    elong = float(sun.separation(moon_geo).rad)
    illum = (1 - math.cos(elong)) / 2
    lam_s = sun.geocentrictrueecliptic.lon.deg; lam_m = moon.geocentrictrueecliptic.lon.deg
    waxing = bool(((lam_m - lam_s) % 360) < 180)
    lst = float(t.sidereal_time("apparent", longitude=s.lon * u.deg).hour)
    # dark window (Sun below -18) in the next 24 h, on a 10-minute grid
    grid = t + np.arange(0, 24 * 6 + 1) * 10 * u.min
    salt = get_sun(grid).transform_to(AltAz(obstime=grid, location=loc)).alt.deg
    dark = salt < -18
    win = None
    if dark.any():
        i0 = int(np.argmax(dark))
        i1 = i0 + int(np.argmax(~dark[i0:])) if (~dark[i0:]).any() else len(dark) - 1
        win = (grid[i0].datetime.strftime("%H:%M"), grid[i1].datetime.strftime("%H:%M"))
    out.update({"site": s.name, "lat": s.lat, "lon": s.lon, "lst_h": lst,
                "lst": f"{int(lst):02d}:{int(lst % 1 * 60):02d}",
                "sun_alt": round(sun_alt, 1), "twilight": twilight(sun_alt),
                "moon_alt": round(moon_alt, 1), "moon_illum": round(illum, 3), "moon_waxing": waxing,
                "moon_glyph": moon_glyph(illum), "dark_window_utc": win})
    return out


def altitude_curve(ra: float, dec: float, s: Optional[Site] = None, start: Optional[datetime] = None,
                   hours: float = 18, step_min: int = 10) -> Dict:
    """Altitude of (ra, dec) and of the Sun from `start` (default: 12:00 local-solar noon today) on a grid."""
    import numpy as np
    import astropy.units as u
    from astropy.coordinates import AltAz, SkyCoord, get_sun
    from astropy.time import Time
    s = s or site()
    if s is None:
        return {}
    if start is None:
        nowu = datetime.now(timezone.utc)
        noon = nowu.replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(hours=s.lon / 15)
        start = noon if nowu >= noon else noon - timedelta(days=1)
    grid = Time(start) + np.arange(0, int(hours * 60 / step_min) + 1) * step_min * u.min
    fr = AltAz(obstime=grid, location=_loc(s))
    alt = SkyCoord(ra * u.deg, dec * u.deg).transform_to(fr).alt.deg
    salt = get_sun(grid).transform_to(fr).alt.deg
    hrs = (grid - grid[0]).to(u.hour).value
    dark = salt < -18
    best = float(np.max(np.where(dark, alt, -90))) if dark.any() else None
    return {"start_utc": start.strftime("%Y-%m-%d %H:%M"), "hours": hrs.tolist(), "alt": np.round(alt, 2).tolist(),
            "sun_alt": np.round(salt, 2).tolist(), "max_alt_dark": None if best is None or best < -89 else round(best, 1)}
