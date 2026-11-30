#!/usr/bin/env python
"""Object resolution & per-object bibliography — SIMBAD + NED.

Automates the EsaSky -> ADS "what is this object / what's been written about it"
lookup. SIMBAD for identity/type/bibliography, NED for extragalactic redshifts
and cross-IDs. See ../docs/reference/toolbox.md S2.
Docs: https://astroquery.readthedocs.io/en/latest/simbad/simbad.html
      https://astroquery.readthedocs.io/en/latest/ipac/ned/ned.html
"""
from astroquery.simbad import Simbad
from astroquery.ipac.ned import Ned

from celestrium.net import set_timeout, SLOW_TIMEOUT

set_timeout(Simbad)
set_timeout(Ned, SLOW_TIMEOUT)  # NED is a known-slow server (see README)


SIMBAD_MIRRORS = ("simbad.cds.unistra.fr", "simbad.idia.ac.za", "simbad.cfa.harvard.edu")   # CfA hung 60 s on 2026-11-30


from pathlib import Path as _Path

# The last mirror that answered is remembered on disk (24 h), so a new process does not first spend ~15 s timing
# out on a primary that is still down. After a day the primary is tried first again.
def _ok_file() -> _Path:
    try:                                              # an installed deck keeps it in the user cache, not site-packages
        from celestrium.deck import paths
        if paths.REPO is None:
            return paths.CACHE / "simbad_mirror.txt"
    except Exception:  # noqa: BLE001
        pass
    return _Path(__file__).resolve().parents[2] / "data" / "cache" / "simbad_mirror.txt"


_OK_FILE = _ok_file()


def _remembered() -> str:
    import time
    try:
        if time.time() - _OK_FILE.stat().st_mtime < 86400:
            m = _OK_FILE.read_text(encoding="utf-8").strip()
            if m in SIMBAD_MIRRORS:
                return m
    except OSError:
        pass
    return SIMBAD_MIRRORS[0]


_SIMBAD_OK = [_remembered()]


def _simbad(server: str):
    """A Simbad instance bound to `server` (astroquery's setter only accepts its built-in names, and its Harvard
    name is stale, so the private attribute is set directly)."""
    s = Simbad()
    s._server = server
    s._timeout = 15      # fail over in seconds, not minutes, when a mirror is down (setter would query the server)
    return s


def _with_mirrors(fn):
    """Run fn(server) against SIMBAD, failing over to the official mirrors when the primary is down (as on
    2026-11-30, when simbad.cds.unistra.fr served a fallback page). The working server is kept for later calls."""
    order = [_SIMBAD_OK[0]] + [m for m in SIMBAD_MIRRORS if m != _SIMBAD_OK[0]]
    err = None
    for server in order:
        try:
            out = fn(server)
            if server != _SIMBAD_OK[0] or server != SIMBAD_MIRRORS[0]:
                try:
                    _OK_FILE.parent.mkdir(parents=True, exist_ok=True)
                    _OK_FILE.write_text(server, encoding="utf-8")
                except OSError:
                    pass
            _SIMBAD_OK[0] = server
            return out
        except Exception as e:  # noqa: BLE001 - try the next mirror
            err = e
    raise err


def identify(name: str):
    """SIMBAD: name -> coords, object type, basic data (astropy Table)."""
    def q(server):
        s = _simbad(server)
        s.add_votable_fields("otype")  # request object type alongside defaults
        return s.query_object(name)
    return _with_mirrors(q)


def search(name: str, limit: int = 8):
    """SIMBAD relaxed/alias lookup (wildcard) -> Table of candidates or None.

    The fuzzy companion to `identify`: when an exact name misses, a wildcard
    query surfaces near-spellings and catalogue aliases. Returns multiple rows
    for the planner to present as an ambiguity list."""
    def q(server):
        s = _simbad(server)
        s.add_votable_fields("otype")
        s.ROW_LIMIT = limit
        return s.query_object(name, wildcard=True)
    try:
        return _with_mirrors(q)
    except Exception:
        return None


def nearby(ra: float, dec: float, radius_arcmin: float = 3.0, limit: int = 8):
    """SIMBAD cone search around a position -> Table of nearby objects or None.

    Lets the planner attach an identity to a bare coordinate (and fall back to
    blank-field planning when nothing is catalogued here)."""
    from astropy import units as u
    from astropy.coordinates import SkyCoord
    def q(server):
        s = _simbad(server)
        s.add_votable_fields("otype")
        s.ROW_LIMIT = limit
        return s.query_region(SkyCoord(ra, dec, unit=u.deg), radius=radius_arcmin * u.arcmin)
    try:
        return _with_mirrors(q)
    except Exception:
        return None


def bibliography(name: str, limit: int = 10):
    """SIMBAD: papers (bibcodes + titles) referencing an object, via TAP.

    Per-object bibliography moved to SIMBAD's TAP tables (ref/has_ref/ident);
    the old query_bibobj goes the *other* way (objects in a given paper).
    """
    q = (f"SELECT TOP {int(limit)} bibcode, title "
         "FROM ref JOIN has_ref ON ref.oidbib = has_ref.oidbibref "
         "JOIN ident ON has_ref.oidref = ident.oidref "
         f"WHERE id = {adql_string(name)}")
    return Simbad.query_tap(q)


def adql_string(value: str) -> str:
    """An ADQL string literal: quotes doubled, so "Barnard's Star" is a name,
    not a syntax error (or an injection)."""
    return "'" + str(value).replace("'", "''") + "'"


def extragalactic(name: str):
    """NED: redshift + cross-identifications for an extragalactic object."""
    return Ned.query_object(name)


_SOLAR_SYSTEM_IDS = {
    "sun": "10", "sol": "10",
    "mercury": "199", "venus": "299",
    "earth": "399", "moon": "301",
    "mars": "499", "jupiter": "599",
    "saturn": "699", "uranus": "799",
    "neptune": "899", "pluto": "999",
}

def dynamic(name: str):
    """JPL Horizons: resolve a solar system body to its current Ephemeris (RA/Dec).

    Returns a list of dicts (for ambiguity handling or exact match) or None.
    """
    try:
        from astroquery.jplhorizons import Horizons

        target_id = _SOLAR_SYSTEM_IDS.get(name.lower().strip(), name.strip())

        try:
            obj = Horizons(id=target_id)
            eph = obj.ephemerides()
        except ValueError as e:
            err = str(e)
            if "Ambiguous target name" in err:
                import re
                lines = err.split('\n')
                matches = []
                for line in lines:
                    m = re.match(r'^\s*(-?\d+)\s+([A-Za-z0-9 ]+?)\s', line)
                    if m:
                        # Return ambiguity list without coordinates (require selection)
                        matches.append({
                            "main_id": m.group(2).strip(),
                            "otype": "Solar System",
                            "ra": float("nan"),
                            "dec": float("nan"),
                            "jpl_id": m.group(1).strip()
                        })
                return matches if matches else None
            return None

        if eph and len(eph) > 0:
            row = eph[0]
            return [{
                "main_id": str(row["targetname"]).strip(),
                "otype": "Solar System",
                "ra": float(row["RA"]),
                "dec": float(row["DEC"]),
            }]
    except Exception:
        pass
    return None


# --------------------------------------------------------------------------- #
# Target Data Models & Layered Resolution
# --------------------------------------------------------------------------- #
import math
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class ParsedRequest:
    raw: str
    target_text: str
    modality_hint: str | None = None
    parameter_hints: dict[str, Any] = field(default_factory=dict)
    coordinates: tuple[float, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ResolvedTarget:
    display_name: str
    aliases: tuple[str, ...]
    ra: float
    dec: float
    otype: str
    object_class: str
    confidence: float
    match_kind: str
    alternatives: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_MATCH_CONFIDENCE = {
    "exact": 1.0,
    "ephemeris": 0.95,
    "coordinate": 0.9,
    "nearby": 0.8,
    "relaxed": 0.5,
    "ambiguous": 0.4,
    "blank": 0.3,
}

_OTYPE_CLASS_MAP = {
    "G": "galaxy_agn", "Gal": "galaxy_agn", "AGN": "galaxy_agn", "QSO": "galaxy_agn",
    "Sy1": "galaxy_agn", "Sy2": "galaxy_agn", "Blaz": "galaxy_agn", "BLL": "galaxy_agn",
    "ClG": "cluster", "Group": "cluster", "SubG": "cluster",
    "Star": "star", "*": "star", "PM*": "star", "V*": "star", "WD*": "star",
    "X": "high_energy", "gamma": "high_energy", "pulsar": "high_energy", "PSR": "high_energy",
    "SNR": "nebula", "PN": "nebula", "HII": "nebula",
    "Solar System": "solar", "Sun": "solar", "Planet": "solar", "Asteroid": "solar",
}


def classify_otype(otype: str) -> str:
    if not otype:
        return "unknown"
    for key, cls in _OTYPE_CLASS_MAP.items():
        if key.lower() in otype.lower():
            return cls
    return "unknown"


def parse_request(raw_text: str) -> ParsedRequest:
    text = raw_text.strip()
    coords = parse_coordinates(text)
    return ParsedRequest(raw=raw_text, target_text=text, coordinates=coords)


def parse_coordinates(target_text: str) -> tuple[float, float] | None:
    parts = target_text.split()
    if len(parts) == 2:
        try:
            ra, dec = (float(part) for part in parts)
        except ValueError:
            pass
        else:
            if 0 <= ra <= 360 and -90 <= dec <= 90:
                return (ra, dec)
            return None

    return _parse_skycoord(target_text)


def _parse_skycoord(target_text: str) -> tuple[float, float] | None:
    try:
        from astropy.coordinates import SkyCoord
        from astropy import units as u
        coord = SkyCoord(target_text, unit=(u.hourangle, u.deg))
        return (float(coord.ra.deg), float(coord.dec.deg))
    except Exception:
        pass

    try:
        from astropy.coordinates import SkyCoord
        coord = SkyCoord(target_text)
        return (float(coord.ra.deg), float(coord.dec.deg))
    except Exception:
        pass

    return None


def resolve_target(
    text: str,
    *,
    identify_fn=None,
    dynamic_fn=None,
    search_fn=None,
    nearby_fn=None,
) -> ResolvedTarget | None:
    identify_fn = identify_fn or identify
    dynamic_fn = dynamic_fn if dynamic_fn is not None else dynamic
    search_fn = search_fn if search_fn is not None else search
    nearby_fn = nearby_fn if nearby_fn is not None else nearby

    req = parse_request(text)
    if req.coordinates is not None:
        return _resolve_coordinates(req.coordinates, nearby_fn)

    # A target without a finite position is not resolved: every caller does
    # arithmetic on ra/dec. (The Sun is no special case — Horizons id 10 gives
    # it a real, current position via `dynamic`.)
    rows = _safe(identify_fn, req.target_text)
    if rows is not None and len(rows) >= 1:
        found = _target_from_row(rows[0], "exact", alternatives=_alternatives(rows[1:]))
        if _has_position(found):
            return found

    if dynamic_fn is not None:
        dyn = _safe(dynamic_fn, req.target_text)
        if dyn is not None and len(dyn) >= 1:
            # Ambiguous Horizons names come back with nan coordinates.
            found = _target_from_row(dyn[0], "ephemeris", alternatives=_alternatives(dyn[1:]))
            if _has_position(found):
                return found

    if search_fn is not None:
        hits = _safe(search_fn, req.target_text)
        if hits is not None and len(hits) >= 1:
            kind = "ambiguous" if len(hits) > 1 else "relaxed"
            found = _target_from_row(hits[0], kind, alternatives=_alternatives(hits[1:]))
            if _has_position(found):
                return found

    return None


def _resolve_coordinates(coords, nearby_fn) -> ResolvedTarget:
    ra, dec = coords
    if nearby_fn is not None:
        res = _safe(nearby_fn, ra, dec)
        if res is not None and len(res) >= 1:
            return _target_from_row(res[0], "nearby", ra=ra, dec=dec,
                                    alternatives=_alternatives(res[1:]))
    return ResolvedTarget(
        display_name=f"field {ra:.4f} {dec:+.4f}", aliases=(), ra=ra, dec=dec,
        otype="", object_class="unknown",
        confidence=_MATCH_CONFIDENCE["blank"], match_kind="blank",
    )


def _target_from_row(row, match_kind, *, ra=None, dec=None,
                     alternatives=()) -> ResolvedTarget:
    name, otype, row_ra, row_dec = _row_fields(row)
    return ResolvedTarget(
        display_name=name, aliases=(),
        ra=ra if ra is not None else row_ra,
        dec=dec if dec is not None else row_dec,
        otype=otype, object_class=classify_otype(otype),
        confidence=_MATCH_CONFIDENCE.get(match_kind, 0.5), match_kind=match_kind,
        alternatives=alternatives,
    )


def _has_position(target: ResolvedTarget) -> bool:
    return math.isfinite(target.ra) and math.isfinite(target.dec)


def _row_fields(row):
    if isinstance(row, dict):
        name = str(row.get("main_id", "?"))
        otype = str(row.get("otype", ""))
        ra = float(row.get("ra", float("nan")))
        dec = float(row.get("dec", float("nan")))
        return name, otype, ra, dec

    colnames = getattr(row, "colnames", ())
    name = str(row["main_id"]) if "main_id" in colnames else "?"
    otype = str(row["otype"]) if "otype" in colnames else ""
    try:
        ra = float(row["ra"]) if "ra" in colnames else float("nan")
        dec = float(row["dec"]) if "dec" in colnames else float("nan")
    except (TypeError, ValueError):
        ra = dec = float("nan")
    return name, otype, ra, dec


def _alternatives(rows) -> tuple[dict[str, Any], ...]:
    out = []
    for row in (rows or [])[:6]:
        name, otype, ra, dec = _row_fields(row)
        out.append({"name": name, "otype": otype, "ra": ra, "dec": dec})
    return tuple(out)


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:
        return None


def image_coverage_note(dec: float, survey: str = "auto") -> str:
    from celestrium.archives import cutouts
    auto_meta = cutouts.color_survey_metadata(dec)
    auto_labels = [meta["label"] for meta in auto_meta]

    if survey != "auto":
        selected = cutouts.COLOR_SURVEYS.get(survey)
        if selected is None:
            return (
                f"Requested colour survey '{survey}' is unknown or unavailable. "
                f"Image fetch will use auto candidates with fallback: "
                f"{', '.join(auto_labels)}."
            )
        label = selected[1]
        return (
            f"Selected colour survey: {label}. If that frame is blank or outside "
            f"coverage, image fetch falls back through auto candidates: "
            f"{', '.join(auto_labels)}."
        )

    return (
        "Auto colour coverage tries "
        f"{', '.join(auto_labels)} in order; DSS2 is the all-sky fallback."
    )


def recommend_plans(target: ResolvedTarget, modality: str | None = None) -> list:
    """Rank capabilities applicable to a resolved target."""
    from celestrium.core import capability as capmod
    capmod.load_all()
    caps = capmod.for_target(target)
    if modality:
        mod_low = modality.lower()
        return [c for c in caps if mod_low in c.kind.lower() or mod_low in c.name.lower()]
    return list(caps)


def execute_product(target: ResolvedTarget, plan_or_cap: Any,
                    settings: dict | None = None, kernel: Any = None):
    """Execute a capability for a target directly through the kernel."""
    from celestrium.core.kernel import Kernel
    k = kernel or Kernel()
    cap_key = getattr(plan_or_cap, "name", None) or getattr(getattr(plan_or_cap, "product", None), "key", str(plan_or_cap))
    params: dict[str, Any] = {"target": target.display_name}
    if settings:
        if "fov" in settings and settings["fov"] is not None:
            params["fov"] = settings["fov"]
        if "pix" in settings and settings["pix"] is not None:
            params["pix"] = settings["pix"]
        if "survey" in settings and settings["survey"] not in (None, "auto"):
            params["survey"] = settings["survey"]

    return k.run(cap_key, params)
