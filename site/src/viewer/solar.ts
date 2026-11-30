// The Solar System for the sky engine: the eight planets from JPL's "Keplerian Elements for Approximate Positions of
// the Major Planets" (E. M. Standish, Table 1: J2000 ecliptic, valid 1800-2050 to about an arcminute; degrading
// slowly outside, so the engine stops drawing positions beyond 1000-3000 AD). Earth is the Earth-Moon barycentre
// (4,700 km from Earth's centre). Sizes are mean radii; geometric albedos and B-V colours are measured (NASA planetary
// fact sheets; Mallama et al. 2017, Icarus 282, 19). Colours go through a stellar B-V -> Gaia BP-RP line, so they
// are approximate: a reflected spectrum is not a star's.
import { GAL, D2R, type V3 } from './ephem';

export type Planet = { name: string; el: number[]; rate: number[]; R_km: number; p: number; bv: number; bp_rp: number };

const P = (name: string, el: number[], rate: number[], R_km: number, p: number, bv: number): Planet =>
  ({ name, el, rate, R_km, p, bv, bp_rp: 0.82 + 1.26 * (bv - 0.65) });   // through the Sun: B-V 0.65 <-> BP-RP 0.82

// a (au), e, I (deg), L (deg), long. perihelion (deg), long. node (deg); rates per Julian century from J2000
export const PLANETS: Planet[] = [
  P('Mercury', [0.38709927, 0.20563593, 7.00497902, 252.2503235, 77.45779628, 48.33076593],
    [0.00000037, 0.00001906, -0.00594749, 149472.67411175, 0.16047689, -0.12534081], 2439.7, 0.142, 0.93),
  P('Venus', [0.72333566, 0.00677672, 3.39467605, 181.9790995, 131.60246718, 76.67984255],
    [0.0000039, -0.00004107, -0.0007889, 58517.81538729, 0.00268329, -0.27769418], 6051.8, 0.689, 0.82),
  P('Earth', [1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0.0],
    [0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0.0], 6371.0, 0.434, 0.2),
  P('Mars', [1.52371034, 0.0933941, 1.84969142, -4.55343205, -23.94362959, 49.55953891],
    [0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343], 3389.5, 0.17, 1.36),
  P('Jupiter', [5.202887, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909],
    [-0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106], 69911, 0.538, 0.83),
  P('Saturn', [9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448],
    [-0.0012506, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794], 58232, 0.499, 1.04),
  P('Uranus', [19.18916464, 0.04725744, 0.77263783, 313.23810451, 170.9542763, 74.01692503],
    [-0.00196176, -0.00004397, -0.00242939, 428.48202785, 0.40805281, 0.04240589], 25362, 0.488, 0.56),
  P('Neptune', [30.06992276, 0.00859048, 1.77004347, -55.12002969, 44.96476227, 131.78422574],
    [0.00026291, 0.00005105, 0.00035372, 218.45945325, -0.32241464, -0.00508664], 24622, 0.442, 0.41),
];
export const AU_KM = 149597870.7;
export const R_SUN_KM = 695700;
export const YEAR_VALID: [number, number] = [1000, 3000];

const EPS = 23.43928 * D2R;                         // obliquity of the ecliptic, J2000
// ecliptic J2000 -> galactic, via equatorial (ICRS to well under an arcsecond for this purpose)
export function eclToGal(v: V3): V3 {
  const q: V3 = [v[0], v[1] * Math.cos(EPS) - v[2] * Math.sin(EPS), v[1] * Math.sin(EPS) + v[2] * Math.cos(EPS)];
  return [GAL[0][0] * q[0] + GAL[0][1] * q[1] + GAL[0][2] * q[2],
          GAL[1][0] * q[0] + GAL[1][1] * q[1] + GAL[1][2] * q[2],
          GAL[2][0] * q[0] + GAL[2][1] * q[1] + GAL[2][2] * q[2]];
}

export type Elements = { a: number; e: number; I: number; w: number; O: number; M: number };
export function elements(pl: Planet, year: number): Elements {
  const T = (year - 2000) / 100;                    // Julian centuries (decimal years of 365.25 d)
  const k = (i: number) => pl.el[i] + pl.rate[i] * T;
  const L = k(3), wbar = k(4), O = k(5);
  let M = (L - wbar) % 360;
  if (M > 180) M -= 360; if (M < -180) M += 360;
  return { a: k(0), e: k(1), I: k(2) * D2R, w: (wbar - O) * D2R, O: O * D2R, M: M * D2R };
}
function kep(M: number, e: number) {
  let E = M + e * Math.sin(M);
  for (let i = 0; i < 20; i++) { const d = (E - e * Math.sin(E) - M) / (1 - e * Math.cos(E)); E -= d; if (Math.abs(d) < 1e-13) break; }
  return E;
}
// heliocentric position in au, galactic frame, at eccentric anomaly E (or at the epoch's own when omitted)
export function posAt(g: Elements, E?: number): V3 {
  const EE = E ?? kep(g.M, g.e);
  const x = g.a * (Math.cos(EE) - g.e), y = g.a * Math.sqrt(1 - g.e * g.e) * Math.sin(EE);
  const cw = Math.cos(g.w), sw = Math.sin(g.w), cO = Math.cos(g.O), sO = Math.sin(g.O), cI = Math.cos(g.I), sI = Math.sin(g.I);
  return eclToGal([
    (cw * cO - sw * sO * cI) * x + (-sw * cO - cw * sO * cI) * y,
    (cw * sO + sw * cO * cI) * x + (-sw * sO + cw * cO * cI) * y,
    sw * sI * x + cw * sI * y]);
}
export const planetPos = (pl: Planet, year: number): V3 => posAt(elements(pl, year));
// Earth's velocity / c (annual aberration), from a centred difference of one day
export function earthBeta(year: number): V3 {
  const d = 1 / 365.25, a = planetPos(PLANETS[2], year - d / 2), b = planetPos(PLANETS[2], year + d / 2);
  const C = 173.1446327;                            // au per day
  return [(b[0] - a[0]) / C, (b[1] - a[1]) / C, (b[2] - a[2]) / C];
}
// Lambert phase function (fraction of a full disc's reflected light at phase angle alpha)
export const lambert = (alpha: number) => (Math.sin(alpha) + (Math.PI - alpha) * Math.cos(alpha)) / Math.PI;
