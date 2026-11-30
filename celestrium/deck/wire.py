"""A small 3D wireframe engine for physical models, drawn on the Braille canvas.

The flagship model is a semi-detached binary: the donor's Roche lobe (the equipotential through L1, solved from
the Roche potential, not drawn as a sphere), the accretor, a disc in the orbital plane and the L1 stream, seen at
the system's inclination and at a given orbital phase. Phase 0 = donor at inferior conjunction (in front).
Everything here is a model and is labelled as one where it is shown.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .braille import Canvas

Vec = Tuple[float, float, float]


def _phi(x, y, z, q):
    """Dimensionless Roche potential; accretor (mass 1) at origin, donor (mass q) at (1,0,0), units of a."""
    r1 = math.sqrt(x * x + y * y + z * z) or 1e-9
    r2 = math.sqrt((x - 1) ** 2 + y * y + z * z) or 1e-9
    xc = q / (1 + q)
    return -1 / r1 - q / r2 - 0.5 * (1 + q) * ((x - xc) ** 2 + y * y)


def l1(q: float) -> float:
    """x of the inner Lagrange point (between accretor at 0 and donor at 1)."""
    def g(x):
        return 1 / x ** 2 - q / (1 - x) ** 2 - (1 + q) * (x - q / (1 + q))     # dPhi/dx on the axis
    lo, hi = 1e-4, 1 - 1e-4
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if g(lo) * g(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def eggleton(q: float) -> float:
    """Roche-lobe volume radius of the body of mass q relative to its companion (Eggleton 1983), units of a."""
    return 0.49 * q ** (2 / 3) / (0.6 * q ** (2 / 3) + math.log(1 + q ** (1 / 3)))


def roche_lobe(q: float, n_lat: int = 7, n_lon: int = 14) -> Tuple[List[Vec], List[Tuple[int, int]]]:
    """Donor Roche-lobe surface as a lat/long wire mesh. Rays from the donor centre (1,0,0); the polar axis points at
    the accretor so the L1 cusp is a pole of the mesh."""
    xl = l1(q)
    target = _phi(xl, 0, 0, q)
    verts: List[Vec] = []
    for i in range(n_lat + 1):
        th = math.pi * i / n_lat                      # 0 = towards L1 (−x from donor)
        for j in range(n_lon):
            ph = 2 * math.pi * j / n_lon
            d = (-math.cos(th), math.sin(th) * math.cos(ph), math.sin(th) * math.sin(ph))
            if i == 0:
                r = 1 - xl
            else:
                # march out to the first crossing (beyond it the centrifugal term can turn the potential down
                # again, so a plain bisection over a wide bracket can land on the wrong root)
                r0 = 0.005
                while r0 < 1.5 and _phi(1 + d[0] * r0, d[1] * r0, d[2] * r0, q) < target:
                    r0 += 0.005
                lo, hi = r0 - 0.005, r0
                for _ in range(30):
                    mid = 0.5 * (lo + hi)
                    p = _phi(1 + d[0] * mid, d[1] * mid, d[2] * mid, q)
                    if p < target:
                        lo = mid
                    else:
                        hi = mid
                r = 0.5 * (lo + hi)
            verts.append((1 + d[0] * r, d[1] * r, d[2] * r))
    edges = []
    for i in range(n_lat + 1):
        for j in range(n_lon):
            a = i * n_lon + j
            edges.append((a, i * n_lon + (j + 1) % n_lon))
            if i < n_lat:
                edges.append((a, (i + 1) * n_lon + j))
    return verts, edges


def ring(cx: float, r: float, n: int = 40) -> Tuple[List[Vec], List[Tuple[int, int]]]:
    v = [(cx + r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), 0.0) for k in range(n)]
    return v, [(k, (k + 1) % n) for k in range(n)]


@dataclass
class Binary:
    q: float = 0.69                 # donor / accretor mass ratio (T CrB: 0.93 / 1.35)
    incl_deg: float = 61.0
    phase: float = 0.0              # orbital phase, 0 = donor in front
    label: str = ""
    _mesh: Optional[tuple] = field(default=None, repr=False)

    def mesh(self):
        if self._mesh is None:
            lobe = roche_lobe(self.q)
            rl1 = eggleton(1 / self.q)               # accretor's own lobe radius
            disc = ring(0.0, 0.55 * rl1)
            self._mesh = (lobe, disc, l1(self.q))
        return self._mesh

    def view_basis(self):
        """Observer direction in the co-rotating frame; donor faces the observer at phase 0."""
        i = math.radians(self.incl_deg)
        xc = self.q / (1 + self.q)
        psi = -2 * math.pi * self.phase
        n = (math.sin(i) * math.cos(psi), math.sin(i) * math.sin(psi), math.cos(i))
        up = (-math.cos(i) * math.cos(psi), -math.cos(i) * math.sin(psi), math.sin(i))
        right = (n[1] * up[2] - n[2] * up[1], n[2] * up[0] - n[0] * up[2], n[0] * up[1] - n[1] * up[0])
        return n, up, right, xc

    def segments(self):
        """Projected geometry in units of a: list of (x0, y0, x1, y1, style) with style in
        {front, back, disc, disc_back, stream}, plus the accretor position. Shared by the terminal and PNG paths."""
        n, up, right, xc = self.view_basis()
        (lv, le), (dv, de), xl = self.mesh()

        def P(v, c=(0.0, 0.0, 0.0)):
            """Screen x, y (about the centre of mass) and depth towards the observer relative to body centre c."""
            x, y, z = v[0] - xc, v[1], v[2]
            d = (v[0] - c[0]) * n[0] + (v[1] - c[1]) * n[1] + (v[2] - c[2]) * n[2]
            return (x * right[0] + y * right[1] + z * right[2], x * up[0] + y * up[1] + z * up[2], d)

        out = []
        lp = [P(v, (1.0, 0.0, 0.0)) for v in lv]
        for a, b in le:
            out.append((lp[a][0], lp[a][1], lp[b][0], lp[b][1], "front" if lp[a][2] + lp[b][2] > 0 else "back"))
        dp = [P(v) for v in dv]
        for a, b in de:
            out.append((dp[a][0], dp[a][1], dp[b][0], dp[b][1], "disc" if dp[a][2] + dp[b][2] > 0 else "disc_back"))
        s0, s1 = P((xl, 0, 0)), P((0.55 * eggleton(1 / self.q) * 0.9, -0.12, 0))
        out.append((s0[0], s0[1], s1[0], s1[1], "stream"))
        w = P((0, 0, 0))
        return out, (w[0], w[1])

    def draw(self, cols: int, rows: int, ink: str = "ink", dim: str = "dim", hot: str = "accent") -> Canvas:
        cv = Canvas(cols, rows)
        segs, wd = self.segments()
        scale = min(cv.w / 2.4, cv.h / 1.5)
        X = lambda x: cv.w / 2 + x * scale
        Y = lambda y: cv.h / 2 - y * scale
        style = {"front": (ink, 0), "back": (dim, 2), "disc": (hot, 0), "disc_back": (dim, 0), "stream": (hot, 1)}
        for order in (("back", "disc_back"), ("front", "disc", "stream")):
            for x0, y0, x1, y1, st in segs:
                if st in order:
                    col, dash = style[st]
                    cv.line(X(x0), Y(y0), X(x1), Y(y1), col, dash=dash)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                cv.dot(X(wd[0]) + dx, Y(wd[1]) + dy, "bright")
        return cv


def orbit_phase(jd: float, t0: float, period: float) -> float:
    return ((jd - t0) / period) % 1.0


# T CrB: giant in front (deeper ellipsoidal minimum) at JD 2461061.17, P = 227.6 d (calendar ephemeris);
# M_WD 1.35, M_giant 0.93 Msun, i = 61 deg (the pre-registered DR4 fiducials).
TCRB = {"t0": 2461061.17, "period": 227.6, "q": 0.93 / 1.35, "incl": 61.0}

# Binary models the deck knows by name (lower-case, no spaces). Literature values; i and q are model inputs.
_BUILTIN_HINTS = {
    "tcrb": {"period_d": 227.6, "q": TCRB["q"], "incl_deg": 61.0, "t0_jd": TCRB["t0"],
             "source": "M_WD 1.35, M_giant 0.93 (DR4 pre-registration fiducials); ephemeris: calendar"},
    "rsoph": {"period_d": 453.6, "q": 0.68 / 1.35, "incl_deg": 50.0,
              "source": "P Brandi+ 2009; masses/inclination approximate"},
    "v3890sgr": {"period_d": 747.6, "q": 0.6, "incl_deg": 67.0, "source": "approximate"},
    "usco": {"period_d": 1.2305, "q": 0.6, "incl_deg": 82.0, "source": "eclipsing; approximate q"},
}
