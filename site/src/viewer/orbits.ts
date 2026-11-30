// Exoplanet orbits for the sky engine. Values come from the NASA Exoplanet Archive composite table; what is not
// measured is drawn by a stated convention and the engine says which: an unmeasured inclination is drawn face-on
// as seen from the Sun, the node (orientation on the sky) is never measured and is drawn the same for every planet,
// and a planet's place along its orbit is known only from a transit time.
import { D2R, type V3 } from './ephem';

export type XPlanet = { pl_name: string; pl_orbper: number | null; pl_orbsmax: number | null; pl_orbsmaxerr1: number | null; pl_orbsmaxerr2: number | null;
  pl_orbeccen: number | null; pl_orbincl: number | null; pl_orblper: number | null; pl_tranmid: number | null; pl_rade: number | null;
  pl_bmasse: number | null; pl_bmassprov: string | null; pl_eqt: number | null; discoverymethod: string; disc_year: number; pl_controv_flag: number };
export type System = { host: string; xyz: V3; d: number; d_err: [number | null, number | null]; ra: number; dec: number;
  star: { st_teff: number | null; st_rad: number | null; st_mass: number | null; st_lum: number | null; st_spectype: string | null; sy_snum: number; sy_gaiamag: number | null };
  gaia: ['near' | 'far', number] | null; planets: XPlanet[] };

// Habitable zone: Kopparapu et al. 2013 (ApJ 765, 131; erratum coefficients), conservative limits, 2600-7200 K
const HZ = { inner: [1.107, 1.332e-4, 1.58e-8, -8.308e-12, -1.931e-15], outer: [0.356, 6.171e-5, 1.698e-9, -3.198e-12, -5.575e-16] };
export function hz(teff: number | null, logL: number | null): [number, number] | null {
  if (teff == null || logL == null || teff < 2600 || teff > 7200) return null;
  const T = teff - 5780, L = 10 ** logL;
  const s = (c: number[]) => c[0] + c[1] * T + c[2] * T * T + c[3] * T ** 3 + c[4] * T ** 4;
  return [Math.sqrt(L / s(HZ.inner)), Math.sqrt(L / s(HZ.outer))];
}
export function kepler(M: number, e: number) {
  let E = e < 0.8 ? M : Math.PI;
  for (let k = 0; k < 30; k++) { const dE = (E - e * Math.sin(E) - M) / (1 - e * Math.cos(E)); E -= dE; if (Math.abs(dE) < 1e-12) break; }
  return E;
}
export const hash01 = (s: string) => { let h = 2166136261; for (const ch of s) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return ((h >>> 0) % 100000) / 100000; };

export type OrbitGeom = { a: number; e: number; w: number; inc: number; incKnown: boolean; M0: number | null; P: number | null; phaseKnown: boolean };
export function orbitGeom(p: XPlanet, smaFromP: number | null): OrbitGeom | null {
  const a = p.pl_orbsmax ?? smaFromP;
  if (a == null || !(a > 0)) return null;
  const e = Math.min(Math.max(p.pl_orbeccen ?? 0, 0), 0.99);
  const w = (p.pl_orblper ?? 90) * D2R;                 // unmeasured: 90 deg (periastron toward us); only matters if e > 0
  const incKnown = p.pl_orbincl != null;
  const inc = (p.pl_orbincl ?? 0) * D2R;
  let M0: number | null = null;
  const P = p.pl_orbper;
  const phaseKnown = p.pl_tranmid != null && P != null;
  if (phaseKnown) {                                     // at mid-transit the planet is between the star and us: f = 90 deg - w
    const f = Math.PI / 2 - w;
    const E = 2 * Math.atan2(Math.sqrt(1 - e) * Math.sin(f / 2), Math.sqrt(1 + e) * Math.cos(f / 2));
    M0 = E - e * Math.sin(E);
  }
  return { a, e, w, inc, incKnown, M0, P, phaseKnown };
}
// position in the orbit frame (au): x along the node line, y in the sky plane, z toward the observer
export function orbitPos(g: OrbitGeom, M: number): V3 {
  const E = kepler(M, g.e);
  const f = 2 * Math.atan2(Math.sqrt(1 + g.e) * Math.sin(E / 2), Math.sqrt(1 - g.e) * Math.cos(E / 2));
  const r = g.a * (1 - g.e * Math.cos(E));
  const u = g.w + f;
  return [r * Math.cos(u), r * Math.sin(u) * Math.cos(g.inc), r * Math.sin(u) * Math.sin(g.inc)];
}
// mean anomaly at Julian date jd: from the transit time where there is one, else an arbitrary (stated) phase
export function meanAnomaly(p: XPlanet, g: OrbitGeom, jd: number) {
  if (g.phaseKnown && g.M0 != null && g.P) return g.M0 + (2 * Math.PI * (jd - (p.pl_tranmid as number))) / g.P;
  return 2 * Math.PI * hash01(p.pl_name) + (g.P ? (2 * Math.PI * (jd - 2461000)) / g.P : 0);
}
