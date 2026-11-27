// Geometry for the sky viewer: frames, Earth's barycentric state (for annual parallax and aberration), formatting.
// Vectors are ICRS unit vectors x = cos(dec) cos(ra), y = cos(dec) sin(ra), z = sin(dec).

export type V3 = [number, number, number];

export const D2R = Math.PI / 180;
export const MAS = D2R / 3.6e6;

// ICRS -> Galactic rotation (Hipparcos definition, ESA 1997 vol. 1 sec. 1.5.3); galactic = G * icrs
export const GAL: number[][] = [
  [-0.0548755604, -0.8734370902, -0.4838350155],
  [0.4941094279, -0.44482963, 0.7469822445],
  [-0.867666149, -0.1980763734, 0.4559837762],
];
export const IDENT: number[][] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];

export const dir = (lon: number, lat: number): V3 => {
  const a = lon * D2R, d = lat * D2R;
  return [Math.cos(d) * Math.cos(a), Math.cos(d) * Math.sin(a), Math.sin(d)];
};
export const lonlat = (v: V3): [number, number] => {
  const lon = Math.atan2(v[1], v[0]) / D2R;
  return [(lon + 360) % 360, Math.asin(Math.max(-1, Math.min(1, v[2]))) / D2R];
};
export const mul = (m: number[][], v: V3): V3 => [
  m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
  m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
  m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
];
export const mulT = (m: number[][], v: V3): V3 => [
  m[0][0] * v[0] + m[1][0] * v[1] + m[2][0] * v[2],
  m[0][1] * v[0] + m[1][1] * v[1] + m[2][1] * v[2],
  m[0][2] * v[0] + m[1][2] * v[1] + m[2][2] * v[2],
];
export const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const norm = (a: V3): V3 => { const n = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / n, a[1] / n, a[2] / n]; };

export const jd = (t: Date) => t.getTime() / 86400000 + 2440587.5;
export const jyear = (t: Date) => 2000 + (jd(t) - 2451545) / 365.25;

// Earth relative to the Sun, from the Astronomical Almanac's low-precision solar coordinates (good to ~0.01 deg,
// which is all annual parallax and aberration need). Returns ICRS-aligned position (au) and velocity (au/day).
function earthPos(j: number): V3 {
  const n = j - 2451545;
  const L = (280.46 + 0.9856474 * n) * D2R, g = (357.528 + 0.9856003 * n) * D2R;
  const lam = L + (1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * D2R;
  const R = 1.00014 - 0.01671 * Math.cos(g) - 0.00014 * Math.cos(2 * g);
  const eps = (23.439 - 4e-7 * n) * D2R;
  const x = -R * Math.cos(lam), y = -R * Math.sin(lam); // the Sun's direction reversed
  return [x, y * Math.cos(eps), y * Math.sin(eps)];
}
export function earthState(t: Date): { pos: V3; beta: V3 } {
  const j = jd(t);
  const a = earthPos(j - 0.5), b = earthPos(j + 0.5);
  const C = 173.1446327; // speed of light, au/day
  return { pos: earthPos(j), beta: [(b[0] - a[0]) / C, (b[1] - a[1]) / C, (b[2] - a[2]) / C] };
}

// Sexagesimal with the rounding done on total units first (no "59:60.0"), RA wrapped to 24 h (CLAUDE.md I.2)
export function sexa(deg: number, hours: boolean, dp = 1): string {
  const sign = !hours && deg < 0 ? '-' : hours ? '' : '+';
  let v = Math.abs(hours ? (((deg % 360) + 360) % 360) / 15 : deg);
  const f = 10 ** dp;
  let tot = Math.round(v * 3600 * f);
  if (hours) tot %= 24 * 3600 * f;
  const s = (tot % (60 * f)) / f;
  const m = Math.floor(tot / (60 * f)) % 60;
  const d = Math.floor(tot / (3600 * f));
  const p2 = (x: number) => String(x).padStart(2, '0');
  return `${sign}${p2(d)}${hours ? 'h' : '°'}${p2(m)}${hours ? 'm' : '′'}${s.toFixed(dp).padStart(dp ? 3 + dp : 2, '0')}${hours ? 's' : '″'}`;
}
