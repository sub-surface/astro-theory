// The explorer (/explore/): catalogued stars and planetary systems as places in 3D. Data and provenance:
// /explorer/manifest.json, written by scripts/infra/export_explorer.py. Light is computed the same way as /sky/
// (the same Gaia XP colour table and point-spread pipeline), so from the Sun's position this is the /sky/ sky;
// "map" mode is the one deliberate departure (every catalogued star gets a dot), and it says so.
//
// Frame: Galactic Cartesian parsecs, Sun at the origin. The camera orbits a target; positions reach the GPU as
// int16 steps and the camera as a hi/lo float pair, so a star 1 kpc away can still be approached to a few au
// without jitter. Planetary systems are drawn in their own au frame, offset in double precision on the CPU.
import { STAR_FS, QUAD_VS, TONE_FS } from './shaders';
import { GAL, D2R, mul, cross, dot, norm, jd, sexa, lonlat, type V3 } from './ephem';

type Layer = { file: string; ids: string; n: number; scale_pc: number };
type Obj = { name: string; link: string; note: string; d: number; rel: number; plx: number; plx_err: number; xyz: V3 };
type Manifest = {
  near: Layer; far: Layer; flags: Record<string, number>; names: { name: string; layer: 'near' | 'far'; i: number }[];
  systems: { file: string; n_systems: number; n_planets: number; linked_to_gaia_star: number }; objects: Obj[];
  generated: string;
};
type ColourMan = { colour: { bp_rp: number[]; x: number[]; y: number[]; a: number[]; s: number[]; white_bp_rp: number } };
type Planet = { pl_name: string; pl_orbper: number | null; pl_orbsmax: number | null; pl_orbsmaxerr1: number | null; pl_orbsmaxerr2: number | null;
  pl_orbeccen: number | null; pl_orbincl: number | null; pl_orblper: number | null; pl_tranmid: number | null; pl_rade: number | null;
  pl_bmasse: number | null; pl_bmassprov: string | null; pl_eqt: number | null; discoverymethod: string; disc_year: number; pl_controv_flag: number };
type System = { host: string; xyz: V3; d: number; d_err: [number | null, number | null]; ra: number; dec: number;
  star: { st_teff: number | null; st_rad: number | null; st_mass: number | null; st_lum: number | null; st_spectype: string | null; sy_snum: number; sy_gaiamag: number | null };
  gaia: [string, number] | null; planets: Planet[] };
type Data = { name: 'near' | 'far'; n: number; x: Float32Array; y: Float32Array; z: Float32Array; mg: Float32Array; c: Float32Array;
  rel: Float32Array; flags: Uint8Array; vao: WebGLVertexArrayObject; smear: WebGLVertexArrayObject; ids?: BigInt64Array };

const BASE = '/explorer/';
const AU_PC = 1 / 206264.806;
const R_SUN_AU = 0.00465047;
const SUN_MG = 4.67, SUN_BPRP = 0.82;          // the Sun in Gaia G (Casagrande & VandenBerg 2018) and its BP-RP
const esc = (s: string) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!);
const prefersReduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

// ------------------------------------------------------------------------------------------------ shaders
const STAR_VS = `#version 300 es
precision highp float;
precision highp sampler2D;
in vec3 aPos;            // int16 steps
in vec2 aPhot;           // M_G, BP-RP
in float aRel;           // relative distance error (smear)
uniform float uStep;     // pc per step
uniform vec3 uCamHi, uCamLo;   // camera position in step units
uniform mat3 uView;      // galactic -> camera (x right, y up, z forward)
uniform vec2 uProj;      // focal lengths (NDC per unit tan)
uniform float uPx0, uSigma, uWhite, uFloor, uMoffat, uMaxPt, uMap, uSmear;
uniform sampler2D uLut;
uniform vec3 uLutRange;
out vec4 vLight;
out float vSig, vPx, vSize;
vec4 lut(float c) {
  float t = clamp((c - uLutRange.x) / (uLutRange.y - uLutRange.x), 0.0, 1.0);
  return texture(uLut, vec2((0.5 + t * (uLutRange.z - 1.0)) / uLutRange.z, 0.5));
}
void main() {
  // camera in the layer's int16 step units (hi + lo): the subtraction is exact, then scaled to pc
  vec3 q = aPos;
  if (uSmear > 0.5) q *= 1.0 + (float(gl_VertexID % 2) * 2.0 - 1.0) * aRel;   // line-of-sight 16-84 % ends
  vec3 rel = ((q - uCamHi) - uCamLo) * uStep;
  vec3 v = uView * rel;
  vSize = 0.0;
  if (v.z <= 1e-9) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; return; }
  gl_Position = vec4(v.x * uProj.x, v.y * uProj.y, 0.0, v.z);
  float d = max(length(rel), 1e-7);                    // pc
  vec4 L = lut(aPhot.y);
  float m = aPhot.x + 5.0 * log(d) / 2.302585 - 5.0;    // apparent G from here
  float E = pow(10.0, L.b - 0.4 * m) / uWhite;        // illuminance (lux) in display-white units
  float px = uPx0;
  float sig = sqrt(uSigma * uSigma + 0.36 * px * px);
  float a = 2.3548 * sig / (2.0 * sqrt(pow(2.0, 1.0 / uMoffat) - 1.0));
  float k = (uMoffat - 1.0) / (3.1415927 * a * a);
  if (uMap > 0.5) E = max(E, uFloor * 6.0 / k);        // map mode: every catalogued star at least a faint dot
  if (uSmear > 0.5) {                                  // smear lines: faint, coloured, no PSF
    vLight = vec4(L.r / L.g, 1.0, (1.0 - L.r - L.g) / L.g, 0.0) * 0.06;
    vSig = 1.0; vPx = 1.0; gl_PointSize = 1.0; return;
  }
  float peak = E * k;
  float r = peak > uFloor ? a * sqrt(pow(peak / uFloor, 1.0 / uMoffat) - 1.0) : 0.0;
  if (r == 0.0) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; return; }
  vSize = clamp(2.0 * r / px + 1.0, 1.0, uMaxPt);
  gl_PointSize = vSize;
  vLight = E * vec4(L.r / L.g, 1.0, (1.0 - L.r - L.g) / L.g, 0.0);
  vSig = a; vPx = px;
}`;

const SMEAR_FS = `#version 300 es
precision highp float;
in vec4 vLight;
out vec4 o;
void main() { o = vLight; }`;

// overlay lines and markers: camera-relative positions computed on the CPU in double precision
const LINE_VS = `#version 300 es
precision highp float;
in vec3 aRel;
uniform mat3 uView;
uniform vec2 uProj;
void main() {
  vec3 v = uView * aRel;
  gl_Position = vec4(v.x * uProj.x, v.y * uProj.y, 0.0, max(v.z, 1e-9));
  if (v.z <= 1e-9) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
  gl_PointSize = 5.0;
}`;
const LINE_FS = `#version 300 es
precision highp float;
uniform vec4 uColor;
out vec4 o;
void main() { o = uColor; }`;
const DOT_FS = `#version 300 es
precision highp float;
uniform vec4 uColor;
out vec4 o;
void main() { vec2 q = gl_PointCoord - 0.5; if (dot(q, q) > 0.25) discard; o = uColor; }`;

// ------------------------------------------------------------------------------------------------ orbits
// Habitable zone: Kopparapu et al. 2013 (ApJ 765, 131; erratum coefficients), conservative limits, 2600-7200 K
const HZ = { inner: [1.107, 1.332e-4, 1.58e-8, -8.308e-12, -1.931e-15], outer: [0.356, 6.171e-5, 1.698e-9, -3.198e-12, -5.575e-16] };
function hz(teff: number | null, logL: number | null): [number, number] | null {
  if (teff == null || logL == null || teff < 2600 || teff > 7200) return null;
  const T = teff - 5780, L = 10 ** logL;
  const s = (c: number[]) => c[0] + c[1] * T + c[2] * T * T + c[3] * T ** 3 + c[4] * T ** 4;
  return [Math.sqrt(L / s(HZ.inner)), Math.sqrt(L / s(HZ.outer))];
}
function kepler(M: number, e: number) {
  let E = e < 0.8 ? M : Math.PI;
  for (let k = 0; k < 30; k++) { const dE = (E - e * Math.sin(E) - M) / (1 - e * Math.cos(E)); E -= dE; if (Math.abs(dE) < 1e-12) break; }
  return E;
}
const hash01 = (s: string) => { let h = 2166136261; for (const ch of s) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return ((h >>> 0) % 100000) / 100000; };

type OrbitGeom = { a: number; e: number; w: number; inc: number; incKnown: boolean; M0: number | null; P: number | null; phaseKnown: boolean };
function orbitGeom(p: Planet, smaFromP: number | null): OrbitGeom | null {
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
function orbitPos(g: OrbitGeom, M: number): V3 {
  const E = kepler(M, g.e);
  const f = 2 * Math.atan2(Math.sqrt(1 + g.e) * Math.sin(E / 2), Math.sqrt(1 - g.e) * Math.cos(E / 2));
  const r = g.a * (1 - g.e * Math.cos(E));
  const u = g.w + f;
  return [r * Math.cos(u), r * Math.sin(u) * Math.cos(g.inc), r * Math.sin(u) * Math.sin(g.inc)];
}

// ------------------------------------------------------------------------------------------------ main
export async function startExplorer(root: HTMLElement) {
  const canvas = root.querySelector('canvas') as HTMLCanvasElement;
  const $ = (s: string) => root.querySelector(s) as HTMLElement;
  const status = $('.ex-status');
  const gl = canvas.getContext('webgl2', { antialias: true, alpha: false });
  if (!gl) { status.textContent = 'The explorer needs WebGL2, which this browser does not provide.'; return; }
  const floatRT = !!(gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'));
  const prog = (vs: string, fs: string) => {
    const p = gl.createProgram()!;
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]] as const) {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) || 'shader');
      gl.attachShader(p, s);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) || 'link');
    const u: Record<string, WebGLUniformLocation | null> = {};
    return { p, u: (n: string) => (n in u ? u[n] : (u[n] = gl.getUniformLocation(p, n))) };
  };
  const P = { star: prog(STAR_VS, STAR_FS), smear: prog(STAR_VS, SMEAR_FS), tone: prog(QUAD_VS, TONE_FS),
              line: prog(LINE_VS, LINE_FS), dot: prog(LINE_VS, DOT_FS) };

  status.textContent = 'Loading the catalogues…';
  const [man, cman]: [Manifest, ColourMan] = await Promise.all([
    fetch(BASE + 'manifest.json').then((r) => r.json()), fetch('/viewer/manifest.json').then((r) => r.json())]);
  const C = cman.colour;

  // colour table and white point: identical to /sky/
  const lutTex = gl.createTexture()!;
  {
    const n = C.bp_rp.length, d = new Float32Array(4 * n);
    for (let i = 0; i < n; i++) d.set([C.x[i], C.y[i], C.a[i], C.s[i]], 4 * i);
    gl.bindTexture(gl.TEXTURE_2D, lutTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, n, 1, 0, gl.RGBA, gl.FLOAT, d);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  }
  const lutAt = (arr: number[], c: number) => {
    const t = Math.min(Math.max((c - C.bp_rp[0]) / (C.bp_rp[C.bp_rp.length - 1] - C.bp_rp[0]), 0), 1) * (arr.length - 1);
    const i = Math.min(Math.floor(t), arr.length - 2);
    return arr[i] + (arr[i + 1] - arr[i]) * (t - i);
  };
  const toRgb = (() => {
    const xw = lutAt(C.x, C.white_bp_rp), yw = lutAt(C.y, C.white_bp_rp);
    const src: V3 = [xw / yw, 1, (1 - xw - yw) / yw], d65: V3 = [0.95047, 1, 1.08883];
    const B = [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]];
    const Bi = [[0.9869929, -0.1470543, 0.1599627], [0.4323053, 0.5183603, 0.0492912], [-0.0085287, 0.0400428, 0.9684867]];
    const S = [[3.2404542, -1.5371385, -0.4985314], [-0.969266, 1.8760108, 0.041556], [0.0556434, -0.2040259, 1.0572252]];
    const ls = mul(B, src), ld = mul(B, d65);
    const D = [[ld[0] / ls[0], 0, 0], [0, ld[1] / ls[1], 0], [0, 0, ld[2] / ls[2]]];
    const mm = (a: number[][], b: number[][]) => a.map((r) => [0, 1, 2].map((j) => r[0] * b[0][j] + r[1] * b[1][j] + r[2] * b[2][j]));
    const M = mm(S, mm(Bi, mm(D, B)));
    return new Float32Array([M[0][0], M[1][0], M[2][0], M[0][1], M[1][1], M[2][1], M[0][2], M[1][2], M[2][2]]);
  })();
  // sRGB of a BP-RP colour, for markers and the star disc (same calibration, normalised)
  const srgb = (c: number): [number, number, number] => {
    const x = lutAt(C.x, c), y = lutAt(C.y, c);
    const X = x / y, Z = (1 - x - y) / y;
    const m = toRgb;
    const r = m[0] * X + m[3] + m[6] * Z, g = m[1] * X + m[4] + m[7] * Z, b = m[2] * X + m[5] + m[8] * Z;
    const mx = Math.max(r, g, b, 1e-6);
    return [r / mx, g / mx, b / mx];
  };

  // ---------------------------------------------------------------- star layers
  async function loadLayer(name: 'near' | 'far', L: Layer, extra?: { xyz: V3; mg: number; c: number }): Promise<Data> {
    const buf = await (await fetch(BASE + L.file)).arrayBuffer();
    const n0 = L.n, n = n0 + (extra ? 1 : 0);
    let o = 0;
    const i16 = (k: number) => { const a = new Int16Array(buf, o, k); o += 2 * k; return a; };
    const qx = i16(n0), qy = i16(n0), qz = i16(n0), qm = i16(n0), qc = i16(n0);
    const qr = new Uint8Array(buf, o, n0); o += n0;
    const qf = new Uint8Array(buf, o, n0);
    const pos = new Int16Array(3 * n), phot = new Float32Array(2 * n), rel = new Float32Array(n);
    const d: Data = { name, n, x: new Float32Array(n), y: new Float32Array(n), z: new Float32Array(n), mg: new Float32Array(n),
      c: new Float32Array(n), rel, flags: new Uint8Array(n), vao: gl.createVertexArray()!, smear: gl.createVertexArray()! };
    for (let i = 0; i < n0; i++) {
      pos[3 * i] = qx[i]; pos[3 * i + 1] = qy[i]; pos[3 * i + 2] = qz[i];
      d.x[i] = qx[i] * L.scale_pc; d.y[i] = qy[i] * L.scale_pc; d.z[i] = qz[i] * L.scale_pc;
      d.mg[i] = qm[i] / 1000; d.c[i] = qc[i] / 1000; rel[i] = qr[i] / 1000; d.flags[i] = qf[i];
      phot[2 * i] = d.mg[i]; phot[2 * i + 1] = d.c[i];
    }
    if (extra) {                                         // the Sun, at the origin
      d.mg[n0] = extra.mg; d.c[n0] = extra.c; phot[2 * n0] = extra.mg; phot[2 * n0 + 1] = extra.c;
    }
    const attr = (vao: WebGLVertexArrayObject, divisor: number) => {
      gl.bindVertexArray(vao);
      const b1 = gl.createBuffer()!; gl.bindBuffer(gl.ARRAY_BUFFER, b1); gl.bufferData(gl.ARRAY_BUFFER, pos, gl.STATIC_DRAW);
      let loc = gl.getAttribLocation(P.star.p, 'aPos'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 3, gl.SHORT, false, 0, 0); gl.vertexAttribDivisor(loc, divisor);
      const b2 = gl.createBuffer()!; gl.bindBuffer(gl.ARRAY_BUFFER, b2); gl.bufferData(gl.ARRAY_BUFFER, phot, gl.STATIC_DRAW);
      loc = gl.getAttribLocation(P.star.p, 'aPhot'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(loc, divisor);
      const b3 = gl.createBuffer()!; gl.bindBuffer(gl.ARRAY_BUFFER, b3); gl.bufferData(gl.ARRAY_BUFFER, rel, gl.STATIC_DRAW);
      loc = gl.getAttribLocation(P.star.p, 'aRel'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 1, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(loc, divisor);
      gl.bindVertexArray(null);
    };
    attr(d.vao, 0);
    attr(d.smear, 1);                                    // instanced: two vertices (gl_VertexID 0/1) per star
    return d;
  }
  const layers: Data[] = [];
  layers.push(await loadLayer('near', man.near, { xyz: [0, 0, 0], mg: SUN_MG, c: SUN_BPRP }));
  status.textContent = 'Loading the distant bright stars…';
  loadLayer('far', man.far).then((d) => { layers.push(d); request(); });
  const SUN_I = man.near.n;
  let systems: System[] = [];
  fetch(BASE + man.systems.file).then((r) => r.json()).then((j: { planet_keys: string[]; systems: (Omit<System, 'planets'> & { planets: unknown[][] })[] }) => {
    // planets arrive as rows under one key list; missing values are null, missing star fields are absent
    systems = j.systems.map((s) => ({ ...s, star: s.star || {}, d_err: (s as System).d_err || [null, null],
      planets: s.planets.map((row) => Object.fromEntries(j.planet_keys.map((k, i) => [k, row[i]])) as Planet) })) as System[];
    buildSearch(); request();
  });

  // ---------------------------------------------------------------- camera
  // target T (pc, double), yaw/pitch around it, distance r (pc). Galactic frame; "up" is the north Galactic pole.
  const st = { T: [0, 0, 0] as V3, yaw: 0, pitch: -8 * D2R, r: 1.0, fov: 60, expo: -2.5, map: false, smear: false,
               grid: true, labels: true, hosts: true, hz: true, rate: 0, t: Date.now() };
  let focus: { kind: 'star'; layer: Data; i: number } | { kind: 'system'; s: System } | { kind: 'object'; o: Obj } | null = null;
  const camPos = (): V3 => {
    const cp = Math.cos(st.pitch);
    return [st.T[0] - st.r * cp * Math.cos(st.yaw), st.T[1] - st.r * cp * Math.sin(st.yaw), st.T[2] - st.r * Math.sin(st.pitch)];
  };
  const basis = () => {
    const cp = Math.cos(st.pitch);
    const f: V3 = [cp * Math.cos(st.yaw), cp * Math.sin(st.yaw), Math.sin(st.pitch)];
    const r = norm(cross(f, [0, 0, 1]));
    const u = cross(r, f);
    return { f, r, u };
  };

  let W = 0, H = 0, hdr: WebGLTexture | null = null, fbo: WebGLFramebuffer | null = null;
  function resize() {
    const dpr = Math.min(devicePixelRatio || 1, 2);
    const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (w === W && h === H) return;
    W = canvas.width = w; H = canvas.height = h;
    if (hdr) gl.deleteTexture(hdr);
    hdr = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, hdr);
    gl.texImage2D(gl.TEXTURE_2D, 0, floatRT ? gl.RGBA16F : gl.RGBA8, W, H, 0, gl.RGBA, floatRT ? gl.HALF_FLOAT : gl.UNSIGNED_BYTE, null);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
    fbo = fbo || gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, hdr, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }
  const tanH = () => Math.tan((st.fov * D2R) / 2);
  const proj = (): [number, number] => [1 / tanH(), W / H / tanH()];
  const project = (rel: V3, b: ReturnType<typeof basis>): [number, number, number] | null => {
    const z = dot(rel, b.f);
    if (z <= 0) return null;
    const [px, py] = proj();
    const x = (dot(rel, b.r) / z) * px, y = (dot(rel, b.u) / z) * py;
    if (Math.abs(x) > 1.3 || Math.abs(y) > 1.3) return null;
    return [(x * 0.5 + 0.5) * canvas.clientWidth, (0.5 - y * 0.5) * canvas.clientHeight, z];
  };

  // ---------------------------------------------------------------- overlay geometry (CPU, double precision)
  const lineBuf = gl.createBuffer()!, lineVao = gl.createVertexArray()!;
  gl.bindVertexArray(lineVao);
  gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf);
  { const loc = gl.getAttribLocation(P.line.p, 'aRel'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0); }
  gl.bindVertexArray(null);
  type Batch = { mode: number; data: number[]; color: [number, number, number, number]; dot?: boolean };
  const drawBatches = (batches: Batch[], V: Float32Array, pj: [number, number]) => {
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(lineVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf);
    for (const b of batches) {
      if (!b.data.length) continue;
      const p = b.dot ? P.dot : P.line;
      gl.useProgram(p.p);
      gl.uniformMatrix3fv(p.u('uView'), false, V);
      gl.uniform2f(p.u('uProj'), pj[0], pj[1]);
      gl.uniform4f(p.u('uColor'), ...b.color);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(b.data), gl.STREAM_DRAW);
      gl.drawArrays(b.mode, 0, b.data.length / 3);
    }
    gl.bindVertexArray(null);
    gl.disable(gl.BLEND);
  };

  // the focused system's orbits, in its own au frame: z toward the Sun (the observer), x along an arbitrary node line
  function systemFrame(s: System): { ex: V3; ey: V3; ez: V3 } {
    const ez = norm([-s.xyz[0], -s.xyz[1], -s.xyz[2]]);
    const ex = norm(cross([0, 0, 1], ez));
    const ey = cross(ez, ex);
    return { ex, ey, ez };
  }
  const now = () => st.t;
  function planetState(s: System) {
    const mstar = s.star.st_mass;
    return s.planets.map((p) => {
      const smaFromP = p.pl_orbper && mstar ? Math.cbrt(mstar * (p.pl_orbper / 365.25) ** 2) : null;
      const g = orbitGeom(p, smaFromP);
      if (!g) return { p, g: null as OrbitGeom | null, M: 0 };
      let M: number;
      if (g.phaseKnown && g.M0 != null && g.P) M = g.M0 + (2 * Math.PI * (jd(new Date(now())) - (p.pl_tranmid as number))) / g.P;
      else M = 2 * Math.PI * hash01(p.pl_name) + (g.P ? (2 * Math.PI * (jd(new Date(now())) - 2461000)) / g.P : 0);
      return { p, g, M };
    });
  }

  // ---------------------------------------------------------------- draw
  let pending = false;
  const request = () => { if (!pending) { pending = true; requestAnimationFrame(draw); } };
  const maxPt = (gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE) as Float32Array)[1];
  let lastFrame = performance.now();

  function draw() {
    pending = false;
    resize();
    const t0 = performance.now();
    if (st.rate) { st.t += (t0 - lastFrame) * st.rate; }
    lastFrame = t0;
    anim(t0);
    const b = basis(), cam = camPos(), pj = proj();
    const V = new Float32Array([b.r[0], b.u[0], b.f[0], b.r[1], b.u[1], b.f[1], b.r[2], b.u[2], b.f[2]]);
    const white = 10 ** st.expo;
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.viewport(0, 0, W, H);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, lutTex);
    const px0 = (2 * tanH()) / W;
    for (const [p, smear] of [[P.star, false], ...(st.smear ? [[P.smear, true]] : [])] as [typeof P.star, boolean][]) {
      gl.useProgram(p.p);
      gl.uniformMatrix3fv(p.u('uView'), false, V);
      gl.uniform2f(p.u('uProj'), pj[0], pj[1]);
      gl.uniform1i(p.u('uLut'), 1);
      gl.uniform3f(p.u('uLutRange'), C.bp_rp[0], C.bp_rp[C.bp_rp.length - 1], C.bp_rp.length);
      gl.uniform1f(p.u('uWhite'), white);
      gl.uniform1f(p.u('uPx0'), px0);
      gl.uniform1f(p.u('uSigma'), (2.0 / 2.3548) * (D2R / 3600));
      gl.uniform1f(p.u('uFloor'), 2e-4);
      gl.uniform1f(p.u('uMoffat'), 2.5);
      gl.uniform1f(p.u('uMaxPt'), maxPt);
      gl.uniform1f(p.u('uMap'), st.map ? 1 : 0);
      gl.uniform1f(p.u('uSmear'), smear ? 1 : 0);
      gl.uniform1f(p.u('uGlare'), 0);
      for (const L of layers) {
        const step = L.name === 'near' ? man.near.scale_pc : man.far.scale_pc;
        const cs = [cam[0] / step, cam[1] / step, cam[2] / step];
        const h = new Float32Array(cs);
        gl.uniform3f(p.u('uCamHi'), h[0], h[1], h[2]);
        gl.uniform3f(p.u('uCamLo'), cs[0] - h[0], cs[1] - h[1], cs[2] - h[2]);
        gl.uniform1f(p.u('uStep'), step);
        if (smear) { gl.bindVertexArray(L.smear); gl.drawArraysInstanced(gl.LINES, 0, 2, L.n); }
        else { gl.bindVertexArray(L.vao); gl.drawArrays(gl.POINTS, 0, L.n); }
      }
    }
    gl.bindVertexArray(null);
    gl.disable(gl.BLEND);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, W, H);
    gl.useProgram(P.tone.p);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, hdr);
    gl.uniform1i(P.tone.u('uHdr'), 0);
    gl.uniformMatrix3fv(P.tone.u('uToRgb'), false, toRgb);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    // overlays: Galactic grid around the Sun, the focused system's orbits and habitable zone
    const batches: Batch[] = [];
    const rel = (p: V3): V3 => [p[0] - cam[0], p[1] - cam[1], p[2] - cam[2]];
    if (st.grid) {
      const ring: number[] = [], spokes: number[] = [];
      for (const R of [10, 30, 100, 300, 1000]) {
        if (R < st.r * 0.02 || R > st.r * 400 + Math.hypot(...cam) * 2) continue;
        for (let k = 0; k < 128; k++) {
          const a0 = (k / 128) * 2 * Math.PI, a1 = ((k + 1) / 128) * 2 * Math.PI;
          ring.push(...rel([R * Math.cos(a0), R * Math.sin(a0), 0]), ...rel([R * Math.cos(a1), R * Math.sin(a1), 0]));
        }
      }
      for (let k = 0; k < 12; k++) {
        const a = (k / 12) * 2 * Math.PI;
        spokes.push(...rel([10 * Math.cos(a), 10 * Math.sin(a), 0]), ...rel([1000 * Math.cos(a), 1000 * Math.sin(a), 0]));
      }
      batches.push({ mode: gl.LINES, data: ring, color: [0.45, 0.6, 1.0, 0.16] }, { mode: gl.LINES, data: spokes, color: [0.45, 0.6, 1.0, 0.07] });
    }
    sysOverlay = null;
    if (focus && focus.kind === 'system' && st.r < 0.05) {
      const s = focus.s, F = systemFrame(s), base = rel(s.xyz);
      const fade = Math.min(1, Math.max(0, Math.log10(0.05 / st.r) / 1.0));
      const toW = (q: V3): V3 => [
        base[0] + (q[0] * F.ex[0] + q[1] * F.ey[0] + q[2] * F.ez[0]) * AU_PC,
        base[1] + (q[0] * F.ex[1] + q[1] * F.ey[1] + q[2] * F.ez[1]) * AU_PC,
        base[2] + (q[0] * F.ex[2] + q[1] * F.ey[2] + q[2] * F.ez[2]) * AU_PC];
      const known: number[] = [], guessed: number[] = [], dots: number[] = [], hzl: number[] = [];
      const ps = planetState(s);
      for (const { g, M } of ps) {
        if (!g) continue;
        const tgt = g.incKnown ? known : guessed;
        for (let k = 0; k < 160; k++) {
          tgt.push(...toW(orbitPos(g, (k / 160) * 2 * Math.PI)), ...toW(orbitPos(g, ((k + 1) / 160) * 2 * Math.PI)));
        }
        dots.push(...toW(orbitPos(g, M)));
      }
      const z = st.hz ? hz(s.star.st_teff, s.star.st_lum) : null;
      if (z) {
        const inc = ps.find((x) => x.g?.incKnown)?.g?.inc ?? 0;   // in the plane of the planets where known
        for (const R of z) for (let k = 0; k < 160; k++) {
          const a0 = (k / 160) * 2 * Math.PI, a1 = ((k + 1) / 160) * 2 * Math.PI;
          if (k % 4 > 1) continue;                     // dashed: a model, not a measurement
          hzl.push(...toW([R * Math.cos(a0), R * Math.sin(a0) * Math.cos(inc), R * Math.sin(a0) * Math.sin(inc)]),
                   ...toW([R * Math.cos(a1), R * Math.sin(a1) * Math.cos(inc), R * Math.sin(a1) * Math.sin(inc)]));
        }
      }
      batches.push({ mode: gl.LINES, data: hzl, color: [0.4, 0.85, 0.55, 0.35 * fade] },
                   { mode: gl.LINES, data: known, color: [0.85, 0.85, 0.9, 0.55 * fade] },
                   { mode: gl.LINES, data: guessed, color: [0.85, 0.75, 0.5, 0.3 * fade] },
                   { mode: gl.POINTS, data: dots, color: [1, 1, 1, 0.95 * fade], dot: true });
      sysOverlay = { s, ps, toW, fade };
    }
    drawBatches(batches, V, pj);
    overlay(b, cam);
    readout(cam);
    writeHash();
    if (st.rate || flight) request();
  }
  let sysOverlay: { s: System; ps: ReturnType<typeof planetState>; toW: (q: V3) => V3; fade: number } | null = null;

  // ---------------------------------------------------------------- labels
  const layer = $('.ex-labels');
  const pool: HTMLElement[] = [];
  function overlay(b: ReturnType<typeof basis>, cam: V3) {
    let used = 0;
    const cw = canvas.clientWidth;                        // fewer labels on small screens
    const nNames = Math.round(Math.min(40, Math.max(10, cw / 35))), nRings = Math.round(Math.min(60, Math.max(20, cw / 25))),
          nHostNames = Math.round(Math.min(14, Math.max(4, cw / 100)));
    const put = (x: number, y: number, html: string, cls: string, act?: () => void) => {
      let el = pool[used];
      if (!el) { el = document.createElement('button'); el.type = 'button'; layer.appendChild(el); pool.push(el); }
      el.className = 'ex-mark ' + cls;
      el.innerHTML = html;
      el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
      el.style.display = '';
      el.onclick = act ? (e) => { e.stopPropagation(); act(); } : null;
      used++;
    };
    if (st.labels) {
      // named stars: the brighter as seen from here first
      const cands: [number, number, number, string, () => void][] = [];
      for (const nm of man.names) {
        const L = layers.find((l) => l.name === nm.layer);
        if (!L) continue;
        const p: V3 = [L.x[nm.i] - cam[0], L.y[nm.i] - cam[1], L.z[nm.i] - cam[2]];
        const d = Math.hypot(...p);
        const m = L.mg[nm.i] + 5 * Math.log10(Math.max(d, 1e-9)) - 5;
        if (m > 4.5 && !st.map) continue;
        const q = project(p, b);
        if (q) cands.push([m, q[0], q[1], nm.name, () => focusStar(L, nm.i)]);
      }
      cands.sort((a, c) => a[0] - c[0]);
      for (const [, x, y, name, act] of cands.slice(0, nNames)) put(x, y, esc(name), 'star', act);
      const sd = Math.hypot(...cam);
      if (sd > 1e-4) { const q = project([-cam[0], -cam[1], -cam[2]], b); if (q) put(q[0], q[1], 'Sun', 'sun', () => goHome()); }
      for (const o of man.objects) {
        const q = project([o.xyz[0] - cam[0], o.xyz[1] - cam[1], o.xyz[2] - cam[2]], b);
        if (q) put(q[0], q[1], `<i></i>${esc(o.name)}`, 'obj', () => focusObject(o));
      }
    }
    if (st.hosts && systems.length) {
      // planet hosts as small rings; label the nearer (to the camera) ones
      let k = 0;
      const near: [number, number, number, System][] = [];
      for (const s of systems) {
        const p: V3 = [s.xyz[0] - cam[0], s.xyz[1] - cam[1], s.xyz[2] - cam[2]];
        const q = project(p, b);
        if (q) near.push([q[2], q[0], q[1], s]);
      }
      near.sort((a, c) => a[0] - c[0]);
      for (const [, x, y, s] of near.slice(0, nRings)) {
        put(x, y, `<i></i>${k < nHostNames ? esc(s.host) : ''}`, 'host', () => focusSystem(s));
        k++;
      }
    }
    if (sysOverlay && sysOverlay.fade > 0.3) {
      for (const { p, g, M } of sysOverlay.ps) {
        if (!g) continue;
        const w = sysOverlay.toW(orbitPos(g, M));
        const q = project(w, b);
        if (q) put(q[0], q[1], esc(p.pl_name.replace(sysOverlay.s.host, '').trim() || p.pl_name), 'planet');
      }
    }
    for (let i = used; i < pool.length; i++) pool[i].style.display = 'none';
  }

  // ---------------------------------------------------------------- readout + info
  const fmtD = (pc: number) => pc >= 1 ? `${pc < 10 ? pc.toFixed(2) : pc < 100 ? pc.toFixed(1) : pc.toFixed(0)} pc (${(pc * 3.26156).toPrecision(3)} ly)`
    : pc * 206265 >= 1000 ? `${(pc * 206265).toFixed(0)} au` : `${(pc * 206265).toPrecision(3)} au`;
  function readout(cam: V3) {
    const sd = Math.hypot(...cam);
    const span = 2 * st.r * tanH();
    const t = new Date(st.t).toISOString().slice(0, 16).replace('T', ' ');
    $('.ex-readout').textContent = `${sd < 1e-4 ? 'at the Sun' : fmtD(sd) + ' from the Sun'} · field ${fmtD(span)} across` +
      (st.rate || Math.abs(st.t - Date.now()) > 6e4 ? ` · ${t} UTC` : '');
  }
  const info = $('.ex-info');
  const row = (k: string, v: string) => `<tr><td>${k}</td><td>${v}</td></tr>`;
  const pmv = (v: number | null, e1?: number | null, e2?: number | null, dp = 3) => v == null ? '—'
    : e1 != null && e2 != null ? `${v.toPrecision(dp)} <span class="small">+${Math.abs(e1).toPrecision(2)} −${Math.abs(e2).toPrecision(2)}</span>` : v.toPrecision(dp);
  async function ids(L: Data) {
    if (!L.ids) L.ids = new BigInt64Array(await (await fetch(BASE + (L.name === 'near' ? man.near.ids : man.far.ids))).arrayBuffer());
    return L.ids;
  }
  async function showStar(L: Data, i: number) {
    const d = Math.hypot(L.x[i], L.y[i], L.z[i]);
    if (L.name === 'near' && i === SUN_I) {
      info.innerHTML = `<b>The Sun</b><table>${row('M<sub>G</sub>', SUN_MG.toFixed(2))}${row('BP−RP', SUN_BPRP.toFixed(2))}</table>
        <p class="small">Drawn with the same colour calibration as every other star; its colour defines white on this page.</p>`;
      info.hidden = false; return;
    }
    const nm = man.names.find((n) => n.layer === L.name && n.i === i)?.name;
    const id = (await ids(L))[i];
    const isHip = id < 0n;
    const [l, b] = lonlat(norm([L.x[i], L.y[i], L.z[i]]));
    const icrs = mul([[GAL[0][0], GAL[1][0], GAL[2][0]], [GAL[0][1], GAL[1][1], GAL[2][1]], [GAL[0][2], GAL[1][2], GAL[2][2]]], norm([L.x[i], L.y[i], L.z[i]]));
    const [ra, dec] = lonlat(icrs);
    const label = isHip ? `HIP ${-id}` : `Gaia DR3 ${id}`;
    const simbad = `https://simbad.cds.unistra.fr/simbad/sim-id?Ident=${encodeURIComponent(label)}`;
    const wd = L.flags[i] & man.flags.wd;
    const host = systems.find((s) => s.gaia && s.gaia[0] === L.name && s.gaia[1] === i);
    info.innerHTML = `<b>${esc(nm || label)}</b>${nm ? `<div class="small">${esc(label)}</div>` : ''}
      <table>${row('distance', `${d.toFixed(d < 10 ? 2 : 1)} pc ± ${(L.rel[i] * d).toPrecision(2)} <span class="small">(16–84 %)</span>`)}
      ${row('M<sub>G</sub>', `${L.mg[i].toFixed(2)}${L.name === 'far' ? ' <span class="small">(no dust correction)</span>' : ''}`)}
      ${row('BP−RP', L.flags[i] & man.flags.no_colour ? '— (not measured; drawn white)' : L.c[i].toFixed(2))}
      ${row('l, b', `${l.toFixed(3)}°, ${b.toFixed(3)}°`)}${row('RA, Dec', `${sexa(ra, true, 1)} ${sexa(dec, false, 0)}`)}
      ${wd ? row('class', 'white dwarf (GCNS probability > 0.5)') : ''}</table>
      ${host ? `<button type="button" class="ex-link" data-sys>${host.planets.length} known planet${host.planets.length > 1 ? 's' : ''}: open the system</button>` : ''}
      <p class="small">${L.name === 'near' ? (isHip ? 'Hipparcos (Gaia lacks this bright star); distance 1/parallax.' : 'Gaia Catalogue of Nearby Stars; distance from its posterior.')
        : 'Gaia DR3 / Hipparcos; distance 1/parallax.'} <a href="${simbad}" target="_blank" rel="noopener">SIMBAD</a></p>`;
    info.hidden = false;
    const btn = info.querySelector('[data-sys]') as HTMLElement | null;
    if (btn && host) btn.onclick = () => focusSystem(host);
  }
  function showSystem(s: System) {
    const st_ = s.star;
    const pl = s.planets.map((p) => `<tr><td>${esc(p.pl_name.replace(s.host, '').trim() || p.pl_name)}${p.pl_controv_flag ? ' <span class="small" title="flagged controversial by the archive">(disputed)</span>' : ''}</td>
      <td>${pmv(p.pl_orbsmax, p.pl_orbsmaxerr1, p.pl_orbsmaxerr2)}</td><td>${p.pl_orbper != null ? p.pl_orbper.toPrecision(4) : '—'}</td>
      <td>${p.pl_rade != null ? p.pl_rade.toPrecision(3) : '—'}</td><td>${p.pl_bmasse != null ? `${p.pl_bmasse.toPrecision(3)}${p.pl_bmassprov && /sin/i.test(p.pl_bmassprov) ? ' <span class="small">min</span>' : ''}` : '—'}</td>
      <td class="small">${esc(p.discoverymethod)} ${p.disc_year}</td></tr>`).join('');
    const z = hz(st_.st_teff, st_.st_lum);
    const anyGuess = s.planets.some((p) => p.pl_orbincl == null), anyPhase = s.planets.some((p) => p.pl_tranmid == null);
    info.innerHTML = `<b>${esc(s.host)}</b> <span class="small">${s.planets.length} planet${s.planets.length > 1 ? 's' : ''}${st_.sy_snum > 1 ? ` · ${st_.sy_snum} stars` : ''}</span>
      <table>${row('distance', `${s.d.toPrecision(4)} pc${s.d_err[1] != null ? ` <span class="small">+${Math.abs(s.d_err[1]!).toPrecision(2)} −${Math.abs(s.d_err[0] ?? 0).toPrecision(2)}</span>` : ''}`)}
      ${row('star', `${st_.st_spectype ? esc(st_.st_spectype) + ' · ' : ''}${st_.st_teff ? st_.st_teff.toFixed(0) + ' K' : ''}${st_.st_rad ? ' · ' + st_.st_rad.toPrecision(3) + ' R☉' : ''}${st_.st_mass ? ' · ' + st_.st_mass.toPrecision(3) + ' M☉' : ''}`)}
      ${z ? row('habitable zone', `${z[0].toPrecision(3)}–${z[1].toPrecision(3)} au <span class="small">(model: Kopparapu+ 2013)</span>`) : ''}</table>
      <div class="ex-scroll"><table class="ex-pl"><tr><th></th><th>a (au)</th><th>P (d)</th><th>R (R⊕)</th><th>M (M⊕)</th><th>found</th></tr>${pl}</table></div>
      <p class="small">Solid orbits: inclination measured. Gold: inclination not measured, drawn face-on as seen from the Sun.
      ${anyPhase ? 'Positions are measured only where a transit time exists; the others are placed at an arbitrary phase. ' : ''}
      The orientation of each orbit on the sky (its node) is not measured and is drawn the same for all.
      Values: NASA Exoplanet Archive composite table. <a href="https://exoplanetarchive.ipac.caltech.edu/overview/${encodeURIComponent(s.host)}" target="_blank" rel="noopener">archive page</a></p>`;
    if (!anyGuess) info.querySelector('p.small')!.innerHTML = info.querySelector('p.small')!.innerHTML.replace('Gold: inclination not measured, drawn face-on as seen from the Sun.', '');
    info.hidden = false;
  }
  function showObject(o: Obj) {
    info.innerHTML = `<b>${esc(o.name)}</b><table>${row('distance', `${o.d.toFixed(0)} pc ± ${(o.rel * o.d).toFixed(0)} <span class="small">(1/parallax; parallax ${o.plx.toFixed(3)} ± ${o.plx_err.toFixed(3)} mas)</span>`)}</table>
      <p>${esc(o.note)}</p><p><a href="${o.link}">programme page</a></p>`;
    info.hidden = false;
  }

  // ---------------------------------------------------------------- navigation: smooth flights in log distance
  let flight: { t0: number; dur: number; T0: V3; T1: V3; r0: number; r1: number; peak: number } | null = null;
  function flyTo(T: V3, r: number) {
    const gap = Math.hypot(T[0] - st.T[0], T[1] - st.T[1], T[2] - st.T[2]);
    const peak = Math.max(st.r, r, gap * 0.9);
    flight = { t0: performance.now(), dur: prefersReduced ? 1 : 900 + 500 * Math.log10(1 + peak / Math.max(Math.min(st.r, r), 1e-9)) / 3,
               T0: [...st.T] as V3, T1: T, r0: st.r, r1: r, peak };
    request();
  }
  function anim(t: number) {
    if (!flight) return;
    const u = Math.min(1, (t - flight.t0) / flight.dur);
    const s = u * u * (3 - 2 * u);
    for (let k = 0; k < 3; k++) st.T[k] = flight.T0[k] + (flight.T1[k] - flight.T0[k]) * s;
    // log-distance: up toward the peak and back down (a hop, so the whole route stays in view)
    const l0 = Math.log(flight.r0), l1 = Math.log(flight.r1), lp = Math.log(flight.peak);
    st.r = Math.exp(l0 + (l1 - l0) * s + (lp - Math.max(l0, l1)) * 4 * s * (1 - s));
    if (u >= 1) flight = null;
  }
  function focusStar(L: Data, i: number) {
    focus = { kind: 'star', layer: L, i };
    const host = systems.find((s) => s.gaia && s.gaia[0] === L.name && s.gaia[1] === i);
    if (host) return focusSystem(host);
    flyTo([L.x[i], L.y[i], L.z[i]], Math.max(0.02, Math.hypot(L.x[i], L.y[i], L.z[i]) * 0.02));
    showStar(L, i);
  }
  function focusSystem(s: System) {
    focus = { kind: 'system', s };
    const amax = Math.max(...s.planets.map((p) => p.pl_orbsmax ?? 0), 0.05);
    flyTo([...s.xyz] as V3, amax * 3.2 * AU_PC / tanH());
    showSystem(s);
  }
  function focusObject(o: Obj) {
    focus = { kind: 'object', o };
    flyTo([...o.xyz] as V3, Math.max(2, o.d * 0.05));
    showObject(o);
  }
  function goHome() {
    focus = null; info.hidden = true;
    flyTo([0, 0, 0], 1.0);
  }

  // ---------------------------------------------------------------- picking
  function pick(x: number, y: number) {
    const b = basis(), cam = camPos();
    let best: [number, Data, number] | null = null;
    for (const L of layers) for (let i = 0; i < L.n; i++) {
      const p: V3 = [L.x[i] - cam[0], L.y[i] - cam[1], L.z[i] - cam[2]];
      const z = dot(p, b.f);
      if (z <= 0) continue;
      const q = project(p, b);
      if (!q) continue;
      const dd = Math.hypot(q[0] - x, q[1] - y);
      if (dd > 14) continue;
      const m = L.mg[i] + 5 * Math.log10(Math.max(Math.hypot(...p), 1e-9)) - 5;
      const score = dd / 14 + (st.map ? 0 : Math.max(0, m - 6) * 0.15);
      if (!best || score < best[0]) best = [score, L, i];
    }
    if (best) { focus = { kind: 'star', layer: best[1], i: best[2] }; showStar(best[1], best[2]); }
  }

  // ---------------------------------------------------------------- input
  let drag: { x: number; y: number; yaw: number; pitch: number; moved: boolean } | null = null;
  const pointers = new Map<number, { x: number; y: number }>();
  let pinch0 = 0, r0 = 0;
  canvas.addEventListener('pointerdown', (e) => {
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 2) { const [a, c] = [...pointers.values()]; pinch0 = Math.hypot(a.x - c.x, a.y - c.y); r0 = st.r; drag = null; return; }
    drag = { x: e.clientX, y: e.clientY, yaw: st.yaw, pitch: st.pitch, moved: false };
    flight = null;
  });
  canvas.addEventListener('pointermove', (e) => {
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 2) {
      const [a, c] = [...pointers.values()];
      st.r = Math.min(Math.max(r0 * pinch0 / Math.max(Math.hypot(a.x - c.x, a.y - c.y), 1), 1e-7), 5000); request(); return;
    }
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    const k = (st.fov * D2R) / canvas.clientHeight;
    st.yaw = drag.yaw - dx * k;
    st.pitch = Math.max(-1.55, Math.min(1.55, drag.pitch + dy * k));
    request();
  });
  const up = (e: PointerEvent) => {
    pointers.delete(e.pointerId);
    if (drag && !drag.moved && e.type === 'pointerup') {
      const r = canvas.getBoundingClientRect();
      pick(e.clientX - r.left, e.clientY - r.top);
    }
    drag = null;
  };
  canvas.addEventListener('pointerup', up);
  canvas.addEventListener('pointercancel', up);
  canvas.addEventListener('dblclick', () => {
    if (!focus) return;
    if (focus.kind === 'star') focusStar(focus.layer, focus.i);
    else if (focus.kind === 'system') focusSystem(focus.s);
    else focusObject(focus.o);
  });
  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    flight = null;
    st.r = Math.min(Math.max(st.r * Math.exp(e.deltaY * 0.0015), 1e-7), 5000);
    request();
  }, { passive: false });
  root.addEventListener('keydown', (e) => {
    const k = e.key;
    if ((e.target as HTMLElement).tagName === 'INPUT') return;
    if (k === 'h' || k === 'Home') goHome();
    else if (k === '+' || k === '=') st.r *= 0.8;
    else if (k === '-') st.r *= 1.25;
    else if (k === 'ArrowLeft') st.yaw += 0.05;
    else if (k === 'ArrowRight') st.yaw -= 0.05;
    else if (k === 'ArrowUp') st.pitch = Math.min(1.55, st.pitch + 0.05);
    else if (k === 'ArrowDown') st.pitch = Math.max(-1.55, st.pitch - 0.05);
    else if (k === 'Escape') { info.hidden = true; return; }
    else return;
    e.preventDefault(); request();
  });
  new ResizeObserver(request).observe(canvas);

  // ---------------------------------------------------------------- controls
  const form = $('.ex-ctl') as HTMLFormElement;
  const ctl = (n: string) => form.elements.namedItem(n) as HTMLInputElement;
  const bindBox = (n: string, key: 'map' | 'smear' | 'grid' | 'labels' | 'hosts' | 'hz') => {
    ctl(n).checked = st[key] as boolean;
    ctl(n).addEventListener('change', () => { (st[key] as boolean) = ctl(n).checked; request(); });
  };
  bindBox('map', 'map'); bindBox('smear', 'smear'); bindBox('grid', 'grid'); bindBox('labels', 'labels'); bindBox('hosts', 'hosts'); bindBox('hz', 'hz');
  ctl('expo').value = String(st.expo);
  ctl('expo').addEventListener('input', () => { st.expo = +ctl('expo').value; request(); });
  ctl('rate').addEventListener('change', () => { st.rate = +ctl('rate').value; lastFrame = performance.now(); request(); });
  ($('.ex-home') as HTMLButtonElement).onclick = () => goHome();
  ($('.ex-full') as HTMLButtonElement).onclick = () => (document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen());
  const go = ctl('goto'), list = $('.ex-targets');
  function buildSearch() {
    const opts: string[] = [];
    for (const n of man.names) opts.push(n.name);
    for (const o of man.objects) opts.push(o.name);
    for (const s of systems) opts.push(s.host);
    list.innerHTML = [...new Set(opts)].sort().map((o) => `<option value="${esc(o)}"></option>`).join('');
  }
  buildSearch();
  go.addEventListener('change', () => {
    const q = go.value.trim().toLowerCase();
    if (!q) return;
    const s = systems.find((x) => x.host.toLowerCase() === q);
    if (s) return focusSystem(s);
    const o = man.objects.find((x) => x.name.toLowerCase() === q);
    if (o) return focusObject(o);
    const n = man.names.find((x) => x.name.toLowerCase() === q);
    if (n) { const L = layers.find((l) => l.name === n.layer); if (L) return focusStar(L, n.i); }
    if (q === 'sun') return goHome();
    status.textContent = `"${go.value}" is not in the explorer's catalogues`;
    setTimeout(() => (status.textContent = ''), 2500);
  });

  // ---------------------------------------------------------------- URL state: the view is shareable
  let hashTimer = 0;
  function writeHash() {
    clearTimeout(hashTimer);
    hashTimer = window.setTimeout(() => {
      const f = focus?.kind === 'system' ? `&sys=${encodeURIComponent(focus.s.host)}` : '';
      history.replaceState(null, '', `#t=${st.T.map((v) => v.toPrecision(7)).join(',')}&r=${st.r.toPrecision(4)}&yaw=${(st.yaw / D2R).toFixed(1)}&pitch=${(st.pitch / D2R).toFixed(1)}${f}`);
    }, 400);
  }
  {
    const h = new URLSearchParams(location.hash.slice(1));
    const t = h.get('t')?.split(',').map(Number);
    if (t && t.length === 3 && t.every(Number.isFinite)) st.T = t as V3;
    const num = (k: string) => { const v = h.get(k); return v != null && Number.isFinite(+v) ? +v : null; };
    st.r = num('r') ?? st.r; st.yaw = (num('yaw') ?? st.yaw / D2R) * D2R; st.pitch = (num('pitch') ?? st.pitch / D2R) * D2R;
    const sys = h.get('sys');
    if (sys) {
      const wait = setInterval(() => { const s = systems.find((x) => x.host === sys); if (s) { clearInterval(wait); focus = { kind: 'system', s }; st.T = [...s.xyz] as V3; showSystem(s); request(); } }, 200);
      setTimeout(() => clearInterval(wait), 15000);
    }
  }
  status.textContent = '';
  request();
}
