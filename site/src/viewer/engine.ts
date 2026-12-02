// The sky engine (/sky/): one place for the sky from Earth and the neighbourhood in 3D, drawn only from measurements.
//
//   stars      the Gaia Catalogue of Nearby Stars (100 pc) and the bright stars beyond, at their measured distances,
//              moving with their measured space velocities (straight lines; radial part zero where unmeasured)
//   background the bright stars with no usable distance, as directions: right from the Solar System, faded out
//              as you leave it (a star of unknown distance cannot be placed anywhere else)
//   Milky Way  Gaia's summed starlight as seen from the Solar System, faded out beyond ~30-300 pc for the same reason
//   planets    JPL's approximate orbital elements; sunlight at measured albedos; true sizes
//   systems    every known planetary system, orbits drawn by stated conventions where unmeasured
//   aids       names, grids, constellation figures, map mode: labelled as aids, never as light
//
// Light is the /sky/ calibration throughout (Gaia XP colours, inverse-square from the camera, the same PSFs and tone
// curve), and the projection is stereographic everywhere, so the view from Earth here is the /sky/ view.
// Data: /explorer/ (scripts/infra/export_explorer.py) and /viewer/ (scripts/infra/export_viewer.py).
import { STAR_VS, STAR_FS, QUAD_VS, GLOW_FS, TONE_FS } from './shaders';
import { STAR3D_VS, SMEAR_FS, LINE3D_VS, LINE3D_FS, DOT3D_FS, BODY_VS, BODY_FS } from './gl3d';
import { GAL, IDENT, D2R, MAS, dir, lonlat, mul, mulT, cross, dot, norm, sexa, type V3 } from './ephem';
import { PLANETS, planetPos, elements, posAt, earthBeta, lambert, eclToGal, AU_KM, R_SUN_KM, YEAR_VALID } from './solar';
import { hz, orbitGeom, orbitPos, meanAnomaly, type System, type OrbitGeom } from './orbits';

type SkyObj = { name: string; ra: number; dec: number; link: string; note: string };
type Dirn = { name: string; l: number; b: number; note: string };
type LayerMan = { file: string; ids: string; vel: string; n: number; scale_pc: number };
type PlacedObj = { name: string; link: string; note: string; d: number; rel: number; plx: number; plx_err: number; xyz: V3 };
type Manifest = {
  near: LayerMan; far: LayerMan; bg: { file: string; n: number; epoch: number };
  motion: { epoch: number; vel_step_kms: number; n_rv: { near: number; far: number } };
  flags: Record<string, number>; names: { name: string; layer: 'near' | 'far' | 'bg'; i: number }[];
  constellations: { layers: string[]; figures: { id: string; name: string; segs: number[][] }[] };
  systems: { file: string }; objects: PlacedObj[]; unplaced: { name: string; link: string; why: string }[];
};
type ViewerMan = { colour: { bp_rp: number[]; x: number[]; y: number[]; a: number[]; s: number[]; white_bp_rp: number };
  glow?: { file: string; width: number; height: number; log_range: number[]; bp_rp_range: number[] } };
type Data = { name: 'near' | 'far'; n: number; step: number; x: Float64Array; y: Float64Array; z: Float64Array;
  vx: Float32Array; vy: Float32Array; vz: Float32Array; mg: Float32Array; c: Float32Array; rel: Float32Array; flags: Uint8Array;
  vao: WebGLVertexArrayObject; smear: WebGLVertexArrayObject; ids?: BigInt64Array };
type Bg = { n: number; ra: Float32Array; dec: Float32Array; pmra: Float32Array; pmdec: Float32Array; g: Float32Array; c: Float32Array;
  plx: Float32Array; eplx: Float32Array; id: BigInt64Array; dirs: Float32Array; dirsGal: Float32Array; vao: WebGLVertexArrayObject; dirBuf: WebGLBuffer; year: number };
type Frame = 'gal' | 'equ' | 'ecl';
type Anchor = { kind: 'sun' } | { kind: 'planet'; i: number } | { kind: 'star'; L: Data; i: number } | { kind: 'system'; s: System }
  | { kind: 'object'; o: PlacedObj } | { kind: 'bg'; i: number };

const AU_PC = 1 / 206264.806;
const KMS_PCYR = 1.0227121650537077e-6;
const SUN_MG = 4.67, SUN_BPRP = 0.82;           // the Sun in Gaia G (Casagrande & VandenBerg 2018) and BP-RP
const R_SUN_PC = (R_SUN_KM / AU_KM) * AU_PC;
const MAX_DT = 1e6;                              // years either side of today
const esc = (s: string) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!);
const prefersReduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const yearOf = (ms: number) => 2000 + (ms / 864e5 + 2440587.5 - 2451545) / 365.25;
const jdOf = (y: number) => 2451545 + (y - 2000) * 365.25;
const NOW = () => yearOf(Date.now());
const smooth = (a: number, b: number, x: number) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const scl = (a: V3, k: number): V3 => [a[0] * k, a[1] * k, a[2] * k];
const len = (a: V3) => Math.hypot(a[0], a[1], a[2]);

export async function startEngine(root: HTMLElement, skyObjects: SkyObj[], directions: Dirn[]) {
  const canvas = root.querySelector('canvas') as HTMLCanvasElement;
  const $ = <T extends HTMLElement = HTMLElement>(s: string) => root.querySelector(s) as T;
  const status = $('.sx-status');
  const gl = canvas.getContext('webgl2', { antialias: true, alpha: false });
  if (!gl) { status.textContent = 'This page needs WebGL2, which this browser does not provide.'; return; }
  const floatRT = !!(gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'));

  // ------------------------------------------------------------------ programs (fixed attribute slots, shared VAOs)
  const prog = (vs: string, fs: string, attrs: string[]) => {
    const p = gl.createProgram()!;
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]] as const) {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) || 'shader');
      gl.attachShader(p, s);
    }
    attrs.forEach((a, i) => gl.bindAttribLocation(p, i, a));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) || 'link');
    const u: Record<string, WebGLUniformLocation | null> = {};
    return { p, u: (n: string) => (n in u ? u[n] : (u[n] = gl.getUniformLocation(p, n))) };
  };
  const A3 = ['aPos', 'aVel', 'aPhot', 'aRel'];
  const P = {
    star: prog(STAR3D_VS, STAR_FS, A3), smear: prog(STAR3D_VS, SMEAR_FS, A3),
    bg: prog(STAR_VS, STAR_FS, ['aDir', 'aPhot', 'aPlx']), glow: prog(QUAD_VS, GLOW_FS, []), tone: prog(QUAD_VS, TONE_FS, []),
    line: prog(LINE3D_VS, LINE3D_FS, ['aRel']), dot: prog(LINE3D_VS, DOT3D_FS, ['aRel']), body: prog(BODY_VS, BODY_FS, []),
  };
  type Prog = typeof P.star;

  // ------------------------------------------------------------------ manifests and the colour calibration
  status.textContent = 'Loading the catalogues…';
  const [man, vman]: [Manifest, ViewerMan] = await Promise.all([
    fetch('/explorer/manifest.json').then((r) => r.json()), fetch('/viewer/manifest.json').then((r) => r.json())]);
  const C = vman.colour;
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
  const xyzOf = (c: number): V3 => { const x = lutAt(C.x, c), y = lutAt(C.y, c); return [x / y, 1, (1 - x - y) / y]; };
  const luxOf = (G: number, c: number) => 10 ** (lutAt(C.a, c) - 0.4 * G);   // illuminance (lux) of a star of apparent G
  const gOfLux = (lux: number, c: number) => (lutAt(C.a, c) - Math.log10(lux)) / 0.4;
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
  const rodNorm = 10 ** lutAt(C.s, C.white_bp_rp);
  const SUN_LUX_1AU = luxOf(SUN_MG + 5 * Math.log10(AU_PC) - 5, SUN_BPRP);

  // ------------------------------------------------------------------ star layers (int16 positions and velocities)
  const velStep = man.motion.vel_step_kms * KMS_PCYR;     // pc/yr per velocity step
  async function loadLayer(name: 'near' | 'far', L: LayerMan, sun: boolean): Promise<Data> {
    const [buf, vbuf] = await Promise.all([fetch('/explorer/' + L.file).then((r) => r.arrayBuffer()), fetch('/explorer/' + L.vel).then((r) => r.arrayBuffer())]);
    const n0 = L.n, n = n0 + (sun ? 1 : 0);
    let o = 0;
    const i16 = (k: number) => { const a = new Int16Array(buf, o, k); o += 2 * k; return a; };
    const qx = i16(n0), qy = i16(n0), qz = i16(n0), qm = i16(n0), qc = i16(n0);
    const qr = new Uint8Array(buf, o, n0); o += n0;
    const qf = new Uint8Array(buf, o, n0);
    const vv = new Int16Array(vbuf);
    const pos = new Int16Array(3 * n), vel = new Int16Array(3 * n), phot = new Float32Array(2 * n), rel = new Float32Array(n);
    const d: Data = { name, n, step: L.scale_pc, x: new Float64Array(n), y: new Float64Array(n), z: new Float64Array(n),
      vx: new Float32Array(n), vy: new Float32Array(n), vz: new Float32Array(n), mg: new Float32Array(n), c: new Float32Array(n), rel,
      flags: new Uint8Array(n), vao: gl.createVertexArray()!, smear: gl.createVertexArray()! };
    for (let i = 0; i < n0; i++) {
      pos[3 * i] = qx[i]; pos[3 * i + 1] = qy[i]; pos[3 * i + 2] = qz[i];
      vel[3 * i] = vv[i]; vel[3 * i + 1] = vv[n0 + i]; vel[3 * i + 2] = vv[2 * n0 + i];
      d.x[i] = qx[i] * L.scale_pc; d.y[i] = qy[i] * L.scale_pc; d.z[i] = qz[i] * L.scale_pc;
      d.vx[i] = vv[i] * velStep; d.vy[i] = vv[n0 + i] * velStep; d.vz[i] = vv[2 * n0 + i] * velStep;
      d.mg[i] = qm[i] / 1000; d.c[i] = qc[i] / 1000; rel[i] = qr[i] / 1000; d.flags[i] = qf[i];
      phot[2 * i] = d.mg[i]; phot[2 * i + 1] = d.c[i];
    }
    if (sun) { d.mg[n0] = SUN_MG; d.c[n0] = SUN_BPRP; phot[2 * n0] = SUN_MG; phot[2 * n0 + 1] = SUN_BPRP; d.flags[n0] = man.flags.rv; }
    const attr = (vao: WebGLVertexArrayObject, div: number) => {
      gl.bindVertexArray(vao);
      const put = (loc: number, data: ArrayBufferView, size: number, type: number) => {
        const b = gl.createBuffer()!; gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
        gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, size, type, false, 0, 0); gl.vertexAttribDivisor(loc, div);
      };
      put(0, pos, 3, gl.SHORT); put(1, vel, 3, gl.SHORT); put(2, phot, 2, gl.FLOAT); put(3, rel, 1, gl.FLOAT);
      gl.bindVertexArray(null);
    };
    attr(d.vao, 0);
    attr(d.smear, 1);                                    // instanced: two vertices (gl_VertexID 0/1) per star
    return d;
  }
  const layers: Data[] = [];
  const SUN_I = man.near.n;
  const starPos = (L: Data, i: number, y: number): V3 => {
    const dt = y - man.motion.epoch;
    return [L.x[i] + L.vx[i] * dt, L.y[i] + L.vy[i] * dt, L.z[i] + L.vz[i] * dt];
  };

  // background: stars with no usable distance, as directions (proper motion on the sphere)
  let bg: Bg | null = null;
  async function loadBg() {
    const buf = await (await fetch('/explorer/' + man.bg.file)).arrayBuffer();
    const n = man.bg.n;
    const f = (k: number) => new Float32Array(buf, 4 * n * k, n);
    const b: Bg = { n, ra: f(0), dec: f(1), pmra: f(2), pmdec: f(3), g: f(4), c: f(5), plx: f(6), eplx: f(7),
      id: new BigInt64Array(buf.slice(32 * n)), dirs: new Float32Array(3 * n), dirsGal: new Float32Array(3 * n),
      vao: gl.createVertexArray()!, dirBuf: gl.createBuffer()!, year: NaN };
    gl.bindVertexArray(b.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, b.dirBuf); gl.bufferData(gl.ARRAY_BUFFER, b.dirs, gl.DYNAMIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    const phot = new Float32Array(2 * n);
    for (let i = 0; i < n; i++) { phot[2 * i] = b.g[i]; phot[2 * i + 1] = b.c[i]; }
    const pb = gl.createBuffer()!; gl.bindBuffer(gl.ARRAY_BUFFER, pb); gl.bufferData(gl.ARRAY_BUFFER, phot, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 0, 0);
    gl.disableVertexAttribArray(2);                      // aPlx: unknown distance, no annual parallax
    gl.bindVertexArray(null);
    bg = b;
  }
  function moveBg(y: number) {
    if (!bg || Math.abs(bg.year - y) < 0.05) return;
    const dt = y - man.bg.epoch;
    for (let i = 0; i < bg.n; i++) {
      const a = bg.ra[i] * D2R, d = bg.dec[i] * D2R;
      const ca = Math.cos(a), sa = Math.sin(a), cd = Math.cos(d), sd = Math.sin(d);
      const ma = bg.pmra[i] * MAS * dt, md = bg.pmdec[i] * MAS * dt;
      const x = cd * ca - ma * sa - md * sd * ca, yy = cd * sa + ma * ca - md * sd * sa, z = sd + md * cd;
      const r = Math.hypot(x, yy, z);
      bg.dirs[3 * i] = x / r; bg.dirs[3 * i + 1] = yy / r; bg.dirs[3 * i + 2] = z / r;
      const g = mul(GAL, [x / r, yy / r, z / r]);
      bg.dirsGal[3 * i] = g[0]; bg.dirsGal[3 * i + 1] = g[1]; bg.dirsGal[3 * i + 2] = g[2];
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, bg.dirBuf); gl.bufferData(gl.ARRAY_BUFFER, bg.dirs, gl.DYNAMIC_DRAW);
    bg.year = y;
  }
  const bgDir = (i: number): V3 => [bg!.dirsGal[3 * i], bg!.dirsGal[3 * i + 1], bg!.dirsGal[3 * i + 2]];

  // the Milky Way: Gaia's summed light as seen from the Solar System
  let glowTex: WebGLTexture | null = null;
  async function loadGlow() {
    const G = vman.glow;
    if (!G) return;
    const buf = await (await fetch('/viewer/' + G.file)).arrayBuffer();
    const n = G.width * G.height, raw = new Uint16Array(buf);
    const [l0, l1] = G.log_range, [c0, c1] = G.bp_rp_range;
    const d = new Float32Array(2 * n);
    for (let i = 0; i < n; i++) { d[2 * i] = l0 + (l1 - l0) * raw[i] / 65535; d[2 * i + 1] = c0 + (c1 - c0) * raw[n + i] / 65535; }
    glowTex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, glowTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG32F, G.width, G.height, 0, gl.RG, gl.FLOAT, d);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
  }

  // dynamic point sources (planets too small to resolve): camera-relative positions, written each frame
  const dynVao = gl.createVertexArray()!, dynPos = gl.createBuffer()!, dynPhot = gl.createBuffer()!;
  gl.bindVertexArray(dynVao);
  gl.bindBuffer(gl.ARRAY_BUFFER, dynPos); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ARRAY_BUFFER, dynPhot); gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 0, 0);
  gl.bindVertexArray(null);

  // overlay lines
  const lineVao = gl.createVertexArray()!, lineBuf = gl.createBuffer()!;
  gl.bindVertexArray(lineVao);
  gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
  gl.bindVertexArray(null);
  // celestial grids: directions at infinity (valid from anywhere: a direction is a direction)
  const gridDirs: Record<string, Float32Array> = {};
  const gridFor = (k: Frame) => {
    if (gridDirs[k]) return gridDirs[k];
    const pts: number[] = [];
    const M = FR[k];
    const g = (lon: number, lat: number) => mul(M, dir(lon, lat));
    for (let lat = -75; lat <= 75; lat += 15) for (let lon = 0; lon < 360; lon += 2) pts.push(...g(lon, lat), ...g(lon + 2, lat));
    for (let lon = 0; lon < 360; lon += 15) for (let lat = -90; lat < 90; lat += 2) pts.push(...g(lon, lat), ...g(lon, lat + 2));
    return (gridDirs[k] = new Float32Array(pts));
  };

  // ------------------------------------------------------------------ state
  const st = {
    mode: 'look' as 'look' | 'orbit',
    T: [0, 0, 0] as V3, anchor: { kind: 'planet', i: 2 } as Anchor | null,
    r: 1e-12, lon: 0, lat: 0, fov: 100, frame: 'gal' as Frame,
    expo: -2.5, auto: true, eye: false, map: false, smear: false,
    grid: false, rings: true, labels: true, hosts: true, hz: true, cons: false, planets: true, glow: true, objs: true,
    year: NOW(), rate: 0,
  };
  let logWhite = st.expo;
  let focus: Anchor | null = null;
  let systems: System[] = [];
  const RMIN = 1e-12;

  const posOf = (a: Anchor | null, y = st.year): V3 => {
    if (!a) return st.T;
    switch (a.kind) {
      case 'sun': return [0, 0, 0];
      case 'planet': return scl(planetPos(PLANETS[a.i], y), AU_PC);
      case 'star': return starPos(a.L, a.i, y);
      case 'system': { const L = a.s.gaia && layers.find((l) => l.name === a.s.gaia![0]); return L ? starPos(L, a.s.gaia![1], y) : a.s.xyz; }
      case 'object': return a.o.xyz;
      case 'bg': return scl(bgDir(a.i), 1e5);
    }
  };
  // frame -> galactic rotation (columns = the frame's axes in galactic coordinates); "up" is the frame's pole
  const ECL = (() => { const c = [eclToGal([1, 0, 0]), eclToGal([0, 1, 0]), eclToGal([0, 0, 1])]; return [0, 1, 2].map((r) => [c[0][r], c[1][r], c[2][r]]); })();
  const FR: Record<Frame, number[][]> = { gal: IDENT, equ: GAL, ecl: ECL };
  const frameM = () => FR[st.frame];
  function setFrame(f: Frame) {
    if (f === st.frame) return;
    const v = basis().f; st.frame = f; [st.lon, st.lat] = viewToward(v);
    for (const r of form.querySelectorAll<HTMLInputElement>('[name="frame"]')) r.checked = r.value === f;
  }
  function basis() {
    const M = frameM();
    const lat = Math.max(-89.999, Math.min(89.999, st.lat));
    const f = dir(st.lon, lat);
    const r = norm(cross(f, [0, 0, 1]));
    const u = cross(r, f);
    return { f: mul(M, f), r: mul(M, r), u: mul(M, u) };
  }
  type Basis = ReturnType<typeof basis>;
  const target = () => posOf(st.anchor);
  const camPos = (b: Basis): V3 => sub(target(), scl(b.f, st.r));
  const atEarth = () => st.mode === 'look' && st.anchor?.kind === 'planet' && st.anchor.i === 2 && st.r < 1e-9;

  // ------------------------------------------------------------------ render targets and projection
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
  const sHalf = () => 2 * Math.tan((st.fov * D2R) / 4);  // stereographic: s = 2 tan(theta / 2); the field spans the width
  const scale = (): [number, number] => [1 / sHalf(), W / H / sHalf()];
  const camV = (b: Basis, v: V3): V3 => [dot(b.r, v), dot(b.u, v), dot(b.f, v)];
  // screen position (CSS px) of a camera-relative point, plus its distance
  function project(rel: V3, b: Basis, margin = 1.3): [number, number, number] | null {
    const d = len(rel);
    if (!(d > 0)) return null;
    const v = camV(b, rel), z = v[2] / d;
    if (z < -0.2) return null;
    const [sx, sy] = scale(), k = 2 / (1 + z);
    const x = (v[0] / d) * k * sx, y = (v[1] / d) * k * sy;
    if (Math.abs(x) > margin || Math.abs(y) > margin) return null;
    return [(x * 0.5 + 0.5) * canvas.clientWidth, (0.5 - y * 0.5) * canvas.clientHeight, d];
  }

  // ------------------------------------------------------------------ the frame
  let pending = false;
  const request = () => { if (!pending) { pending = true; requestAnimationFrame(draw); } };
  const maxPt = (gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE) as Float32Array)[1];
  let lastFrame = performance.now(), adapting = false;
  type Body = { name: string; kind: 0 | 1; rel: V3; R: number; lum: V3; light: V3; key: number };

  function draw() {
    pending = false;
    resize();
    const t0 = performance.now(), dts = Math.min((t0 - lastFrame) / 1000, 0.25);
    lastFrame = t0;
    if (st.rate) { st.year = Math.min(NOW() + MAX_DT, Math.max(NOW() - MAX_DT, st.year + st.rate * dts)); syncTime(); }
    anim(t0);
    tour.tick(t0);
    const b = basis(), cam = camPos(b), sc = scale();
    const V = new Float32Array([b.r[0], b.u[0], b.f[0], b.r[1], b.u[1], b.f[1], b.r[2], b.u[2], b.f[2]]);
    const ri = mulT(GAL, b.r), ui = mulT(GAL, b.u), fi = mulT(GAL, b.f);    // the same basis in ICRS, for the /sky/ layers
    const Vi = new Float32Array([ri[0], ui[0], fi[0], ri[1], ui[1], fi[1], ri[2], ui[2], fi[2]]);
    const sunDist = len(cam);
    const beta: V3 = atEarth() ? earthBeta(st.year) : [0, 0, 0];
    const fBg = 1 - smooth(Math.log10(5), Math.log10(50), Math.log10(Math.max(sunDist, 1e-9)));
    const fGlow = 1 - smooth(Math.log10(30), Math.log10(300), Math.log10(Math.max(sunDist, 1e-9)));
    const px0 = (2 * sHalf()) / W;
    const fovArea = (st.fov * D2R) ** 2 * (H / W);
    const planetsValid = st.year > YEAR_VALID[0] && st.year < YEAR_VALID[1];

    // resolved bodies and the point-like planets
    const bodies: Body[] = [];
    const dynP: number[] = [], dynF: number[] = [];
    let ptKey = 0;                                       // the brightest point source in view (lux), for the exposure
    const meterPoint = (rel: V3, lux: number) => { if (project(rel, b, 1.05)) ptKey = Math.max(ptKey, lux); };
    {
      const rel = scl(cam, -1), d = len(rel);
      if (d > R_SUN_PC * 1.001) {
        const th = Math.asin(Math.min(R_SUN_PC / d, 1));
        const E = luxOf(SUN_MG + 5 * Math.log10(d) - 5, SUN_BPRP), Om = Math.PI * Math.sin(th) ** 2;
        if (th / px0 >= 1.5) bodies.push({ name: 'Sun', kind: 0, rel, R: R_SUN_PC, lum: scl(xyzOf(SUN_BPRP), E / Om), light: [0, 0, 1], key: (E / Om) * Math.min(1, 20 * Om / fovArea) });
        else meterPoint(rel, E);
      }
    }
    if (st.planets && planetsValid && sunDist < 0.5) {
      PLANETS.forEach((pl, i) => {
        const pAu = planetPos(pl, st.year), pos = scl(pAu, AU_PC), rel = sub(pos, cam), d = len(rel);
        const R = (pl.R_km / AU_KM) * AU_PC;
        if (d < R * 1.02) return;                       // the camera is inside it (standing on Earth)
        const rs = len(pAu), Es = SUN_LUX_1AU / (rs * rs);
        const toSun = norm(scl(pos, -1)), toCam = norm(scl(rel, -1));
        const alpha = Math.acos(Math.max(-1, Math.min(1, dot(toSun, toCam))));
        const th = Math.asin(Math.min(R / d, 1));
        if (th / px0 >= 1.5) {
          const Ls = (1.5 * pl.p / Math.PI) * Es, Om = Math.PI * Math.sin(th) ** 2;
          bodies.push({ name: pl.name, kind: 1, rel, R, lum: scl(xyzOf(pl.bp_rp), Ls), light: camV(b, toSun),
            key: Ls * 0.5 * (1 + Math.cos(alpha)) * 0.67 * Math.min(1, 20 * Om / fovArea) });
        } else {
          const lux = Es * pl.p * lambert(alpha) * (R / d) ** 2;
          if (lux <= 0) return;
          const G = gOfLux(lux, pl.bp_rp);
          dynP.push(...rel); dynF.push(G - 5 * Math.log10(d) + 5, pl.bp_rp);
          meterPoint(rel, lux);
        }
      });
    }
    // the focused host star, as a disc, where its radius is catalogued and it is resolved
    if (focus?.kind === 'system' && focus.s.star.st_rad && focus.s.gaia) {
      const s = focus.s, L = layers.find((l) => l.name === s.gaia![0]);
      if (L) {
        const rel = sub(starPos(L, s.gaia[1], st.year), cam), d = len(rel), R = s.star.st_rad! * R_SUN_PC;
        const th = Math.asin(Math.min(R / d, 1));
        if (d > R * 1.001 && th / px0 >= 1.5) {
          const c = L.c[s.gaia[1]], E = luxOf(L.mg[s.gaia[1]] + 5 * Math.log10(d) - 5, c), Om = Math.PI * Math.sin(th) ** 2;
          bodies.push({ name: s.host, kind: 0, rel, R, lum: scl(xyzOf(c), E / Om), light: [0, 0, 1], key: (E / Om) * Math.min(1, 20 * Om / fovArea) });
        }
      }
    }
    // the star being visited, when it is close enough to dominate
    if (focus && (focus.kind === 'star' || focus.kind === 'system')) {
      const f = focus, L = f.kind === 'star' ? f.L : f.s.gaia && layers.find((l) => l.name === f.s.gaia![0]), i = f.kind === 'star' ? f.i : f.s.gaia?.[1];
      if (L && i != null) { const rel = sub(starPos(L, i, st.year), cam), d = len(rel); meterPoint(rel, luxOf(L.mg[i] + 5 * Math.log10(Math.max(d, 1e-12)) - 5, L.c[i])); }
    }
    // exposure: manual, or a camera's auto-exposure following the brightest thing that fills the view (a resolved
    // disc) or, less strongly, the brightest point of light in it (its glare would otherwise cover everything)
    const keyMax = bodies.reduce((m, x) => (project(x.rel, b, 1.1) ? Math.max(m, x.key) : m), 0);   // only what is in view
    const goal = st.auto ? Math.max(st.expo, Math.log10(Math.max(0.5 * keyMax, 0.01 * ptKey, 1e-30))) : st.expo;
    const k = st.auto && !prefersReduced ? 1 - Math.exp(-dts / 0.35) : 1;
    logWhite += (goal - logWhite) * k;
    adapting = Math.abs(goal - logWhite) > 0.01;
    const white = 10 ** logWhite;

    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.viewport(0, 0, W, H);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, lutTex);
    const common = (p: Prog, view: Float32Array, w: number) => {
      gl.useProgram(p.p);
      gl.uniformMatrix3fv(p.u('uView'), false, view);
      gl.uniform2f(p.u('uScale'), sc[0], sc[1]);
      gl.uniform1i(p.u('uLut'), 1);
      gl.uniform3f(p.u('uLutRange'), C.bp_rp[0], C.bp_rp[C.bp_rp.length - 1], C.bp_rp.length);
      gl.uniform1f(p.u('uWhite'), w);
      gl.uniform1f(p.u('uEye'), st.eye ? 1 : 0);
      gl.uniform1f(p.u('uRodNorm'), rodNorm);
    };
    const psf = (p: Prog) => {
      gl.uniform1f(p.u('uPx0'), px0);
      gl.uniform1f(p.u('uSigma'), (2.0 / 2.3548) * (st.eye ? 60 : 1) * (D2R / 3600));   // FWHM 2" (camera) or 2' (eye)
      gl.uniform1f(p.u('uFloor'), 2e-4);
      gl.uniform1f(p.u('uGlare'), st.eye ? 1 : 0);
      gl.uniform1f(p.u('uMaxPt'), maxPt);
      gl.uniform1f(p.u('uMoffat'), 2.5);
      gl.uniform1f(p.u('uMlim'), Math.min(6.5 + 5 * Math.log10(Math.max(1, 60 / st.fov)), 9.5));
      gl.uniform3f(p.u('uBeta'), beta[0], beta[1], beta[2]);
    };
    if (st.glow && glowTex && fGlow > 0.003) {
      common(P.glow, Vi, white / fGlow);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, glowTex);
      gl.uniform1i(P.glow.u('uGlow'), 0);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    if (bg && fBg > 0.003) {
      moveBg(st.year);
      common(P.bg, Vi, white / fBg); psf(P.bg);
      gl.uniform3f(P.bg.u('uEarth'), 0, 0, 0);
      gl.vertexAttrib1f(2, 0);
      gl.bindVertexArray(bg.vao); gl.drawArrays(gl.POINTS, 0, bg.n);
    }
    const vel = velStep * (st.year - man.motion.epoch);
    for (const [p, smear] of [[P.star, false], ...(st.smear ? [[P.smear, true]] : [])] as [Prog, boolean][]) {
      common(p, V, white); psf(p);
      gl.uniform1f(p.u('uMap'), st.map ? 1 : 0);
      gl.uniform1f(p.u('uSmear'), smear ? 1 : 0);
      gl.uniform1f(p.u('uVel'), vel);
      gl.uniform1i(p.u('uSkip'), -1);
      for (const L of layers) {
        const cs = [cam[0] / L.step, cam[1] / L.step, cam[2] / L.step];
        const h = new Float32Array(cs);
        gl.uniform3f(p.u('uCamHi'), h[0], h[1], h[2]);
        gl.uniform3f(p.u('uCamLo'), cs[0] - h[0], cs[1] - h[1], cs[2] - h[2]);
        gl.uniform1f(p.u('uStep'), L.step);
        if (smear) { gl.bindVertexArray(L.smear); gl.drawArraysInstanced(gl.LINES, 0, 2, L.n); }
        else { gl.bindVertexArray(L.vao); gl.drawArrays(gl.POINTS, 0, L.n); }
      }
    }
    if (dynP.length) {
      common(P.star, V, white); psf(P.star);
      gl.uniform1f(P.star.u('uMap'), 0); gl.uniform1f(P.star.u('uSmear'), 0); gl.uniform1f(P.star.u('uVel'), 0);
      gl.uniform1i(P.star.u('uSkip'), -1);
      gl.uniform3f(P.star.u('uCamHi'), 0, 0, 0); gl.uniform3f(P.star.u('uCamLo'), 0, 0, 0); gl.uniform1f(P.star.u('uStep'), 1);
      gl.bindVertexArray(dynVao);
      gl.bindBuffer(gl.ARRAY_BUFFER, dynPos); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(dynP), gl.STREAM_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, dynPhot); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(dynF), gl.STREAM_DRAW);
      gl.vertexAttrib3f(1, 0, 0, 0); gl.vertexAttrib1f(3, 0);
      gl.drawArrays(gl.POINTS, 0, dynP.length / 3);
    }
    gl.bindVertexArray(null);
    if (bodies.length) {
      // discs are opaque: they hide the starlight behind them (drawn far to near)
      bodies.sort((x, y) => len(y.rel) - len(x.rel));
      gl.blendFuncSeparate(gl.ONE, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.useProgram(P.body.p);
      gl.uniformMatrix3fv(P.body.u('uView'), false, V);
      gl.uniform2f(P.body.u('uScale'), sc[0], sc[1]);
      for (const bd of bodies) {
        gl.uniform3f(P.body.u('uCen'), bd.rel[0], bd.rel[1], bd.rel[2]);
        gl.uniform1f(P.body.u('uRad'), bd.R);
        gl.uniform3f(P.body.u('uLum'), bd.lum[0] / white, bd.lum[1] / white, bd.lum[2] / white);
        gl.uniform3f(P.body.u('uLight'), bd.light[0], bd.light[1], bd.light[2]);
        gl.uniform1f(P.body.u('uKind'), bd.kind);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      }
    }
    gl.disable(gl.BLEND);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, W, H);
    gl.useProgram(P.tone.p);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, hdr);
    gl.uniform1i(P.tone.u('uHdr'), 0);
    gl.uniformMatrix3fv(P.tone.u('uToRgb'), false, toRgb);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    overlays(b, cam, V, sc, sunDist, fBg, planetsValid);
    labels(b, cam, sunDist, fBg, planetsValid, bodies);
    readout(b, cam, sunDist, planetsValid);
    writeHash();
    if (st.rate || flight || adapting || tour.active) request();
  }

  // ------------------------------------------------------------------ overlays (LDR, over the tone-mapped image)
  type Batch = { mode: number; data: number[] | Float32Array; color: [number, number, number, number]; dot?: number };
  function overlays(b: Basis, cam: V3, V: Float32Array, sc: [number, number], sunDist: number, fBg: number, planetsValid: boolean) {
    const batches: Batch[] = [];
    const rel = (p: V3): V3 => [p[0] - cam[0], p[1] - cam[1], p[2] - cam[2]];
    if (st.grid) batches.push({ mode: gl.LINES, data: gridFor(st.frame), color: [0.45, 0.6, 1.0, 0.2] });
    // Galactic-plane rings around the Sun, when there is something to measure
    if (st.rings && sunDist > 0.3 || (st.rings && st.mode === 'orbit' && st.r > 0.3)) {
      const ring: number[] = [], spokes: number[] = [];
      for (const R of [10, 30, 100, 300, 1000]) {
        if (R > sunDist * 60 + st.r * 60) continue;
        for (let k = 0; k < 160; k++) {
          const a0 = (k / 160) * 2 * Math.PI, a1 = ((k + 1) / 160) * 2 * Math.PI;
          ring.push(...rel([R * Math.cos(a0), R * Math.sin(a0), 0]), ...rel([R * Math.cos(a1), R * Math.sin(a1), 0]));
        }
      }
      for (let k = 0; k < 12; k++) {
        const a = (k / 12) * 2 * Math.PI;
        for (let s = 0; s < 24; s++) {
          const r0 = 10 * 100 ** (s / 24), r1 = 10 * 100 ** ((s + 1) / 24);
          spokes.push(...rel([r0 * Math.cos(a), r0 * Math.sin(a), 0]), ...rel([r1 * Math.cos(a), r1 * Math.sin(a), 0]));
        }
      }
      batches.push({ mode: gl.LINES, data: ring, color: [0.45, 0.6, 1.0, 0.15] }, { mode: gl.LINES, data: spokes, color: [0.45, 0.6, 1.0, 0.06] });
    }
    // constellation figures, each vertex at its star's measured place (directions for the background stars)
    if (st.cons && layers.length === 2) {
      const segs: number[] = [];
      const vtx = (l: number, i: number): V3 => (l === 2 ? (bg ? scl(bgDir(i), 1e6) : [0, 0, 1e6]) : rel(starPos(layers[l], i, st.year)));
      const near = layers[0].name === 'near' ? 0 : 1;
      const Lidx = (l: number) => (l === 2 ? 2 : l === 0 ? near : 1 - near);
      for (const f of man.constellations.figures) for (const s of f.segs) {
        if ((s[0] === 2 || s[2] === 2) && fBg < 0.05) continue;
        const a = vtx(Lidx(s[0]), s[1]), c = vtx(Lidx(s[2]), s[3]);
        for (let k = 0; k < 8; k++) {
          const u0 = k / 8, u1 = (k + 1) / 8;
          segs.push(a[0] + (c[0] - a[0]) * u0, a[1] + (c[1] - a[1]) * u0, a[2] + (c[2] - a[2]) * u0,
                    a[0] + (c[0] - a[0]) * u1, a[1] + (c[1] - a[1]) * u1, a[2] + (c[2] - a[2]) * u1);
        }
      }
      batches.push({ mode: gl.LINES, data: segs, color: [0.55, 0.7, 1.0, 0.28] });
    }
    // the planets' orbits (measured), while the Solar System is in reach
    if (st.planets && planetsValid && sunDist < 0.05 && !atEarth()) {
      const orb: number[] = [];
      for (const pl of PLANETS) {
        const g = elements(pl, st.year);
        let prev: V3 | null = null;
        for (let k = 0; k <= 180; k++) {
          const p = rel(scl(posAt(g, (k / 180) * 2 * Math.PI), AU_PC));
          if (prev) orb.push(...prev, ...p);
          prev = p;
        }
      }
      const near = st.anchor?.kind === 'planet' ? smooth(2e-8, 3e-7, st.r) : 1;            // not across the planet you are visiting
      batches.push({ mode: gl.LINES, data: orb, color: [0.8, 0.82, 0.9, 0.22 * near * (1 - smooth(0.002, 0.05, sunDist))] });
    }
    sysOverlay = null;
    if (focus?.kind === 'system' && st.r < 0.05 && st.anchor?.kind === 'system') {
      const s = focus.s, base = rel(posOf(focus));
      const ez = norm(scl(s.xyz, -1)), ex = norm(cross([0, 0, 1], ez)), ey = cross(ez, ex);
      const fade = Math.min(1, Math.max(0, Math.log10(0.05 / st.r)));
      const toW = (q: V3): V3 => [base[0] + (q[0] * ex[0] + q[1] * ey[0] + q[2] * ez[0]) * AU_PC,
        base[1] + (q[0] * ex[1] + q[1] * ey[1] + q[2] * ez[1]) * AU_PC, base[2] + (q[0] * ex[2] + q[1] * ey[2] + q[2] * ez[2]) * AU_PC];
      const known: number[] = [], guessed: number[] = [], dots: number[] = [], hzl: number[] = [];
      const jd = jdOf(st.year), mstar = s.star.st_mass;
      const ps = s.planets.map((p) => {
        const g = orbitGeom(p, p.pl_orbper && mstar ? Math.cbrt(mstar * (p.pl_orbper / 365.25) ** 2) : null);
        return { p, g, M: g ? meanAnomaly(p, g, jd) : 0 };
      });
      for (const { g, M } of ps) {
        if (!g) continue;
        const tgt = g.incKnown ? known : guessed;
        for (let k = 0; k < 160; k++) tgt.push(...toW(orbitPos(g, (k / 160) * 2 * Math.PI)), ...toW(orbitPos(g, ((k + 1) / 160) * 2 * Math.PI)));
        dots.push(...toW(orbitPos(g, M)));
      }
      const z = st.hz ? hz(s.star.st_teff, s.star.st_lum) : null;
      if (z) {
        const inc = ps.find((x) => x.g?.incKnown)?.g?.inc ?? 0;
        for (const R of z) for (let k = 0; k < 160; k++) {
          if (k % 4 > 1) continue;                        // dashed: a model, not a measurement
          const a0 = (k / 160) * 2 * Math.PI, a1 = ((k + 1) / 160) * 2 * Math.PI;
          hzl.push(...toW([R * Math.cos(a0), R * Math.sin(a0) * Math.cos(inc), R * Math.sin(a0) * Math.sin(inc)]),
                   ...toW([R * Math.cos(a1), R * Math.sin(a1) * Math.cos(inc), R * Math.sin(a1) * Math.sin(inc)]));
        }
      }
      batches.push({ mode: gl.LINES, data: hzl, color: [0.4, 0.85, 0.55, 0.35 * fade] },
                   { mode: gl.LINES, data: known, color: [0.85, 0.85, 0.9, 0.55 * fade] },
                   { mode: gl.LINES, data: guessed, color: [0.85, 0.75, 0.5, 0.3 * fade] },
                   { mode: gl.POINTS, data: dots, color: [1, 1, 1, 0.95 * fade], dot: 6 });
      sysOverlay = { s, ps, toW, fade };
    }
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(lineVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf);
    for (const bt of batches) {
      if (!bt.data.length) continue;
      const p = bt.dot ? P.dot : P.line;
      gl.useProgram(p.p);
      gl.uniformMatrix3fv(p.u('uView'), false, V);
      gl.uniform2f(p.u('uScale'), sc[0], sc[1]);
      gl.uniform4f(p.u('uColor'), ...bt.color);
      gl.uniform1f(p.u('uPt'), bt.dot ?? 1);
      gl.bufferData(gl.ARRAY_BUFFER, bt.data instanceof Float32Array ? bt.data : new Float32Array(bt.data), gl.STREAM_DRAW);
      gl.drawArrays(bt.mode, 0, bt.data.length / 3);
    }
    gl.bindVertexArray(null);
    gl.disable(gl.BLEND);
  }
  let sysOverlay: { s: System; ps: { p: System['planets'][number]; g: OrbitGeom | null; M: number }[]; toW: (q: V3) => V3; fade: number } | null = null;

  // ------------------------------------------------------------------ labels (HTML, pooled)
  const layerEl = $('.sx-labels');
  const pool: HTMLButtonElement[] = [];
  const skyByName = new Map(skyObjects.map((o) => [o.name, o]));
  function labels(b: Basis, cam: V3, sunDist: number, fBg: number, planetsValid: boolean, bodies: Body[]) {
    let used = 0;
    const cw = canvas.clientWidth;
    const nNames = Math.round(Math.min(40, Math.max(10, cw / 35))), nRings = Math.round(Math.min(60, Math.max(20, cw / 25))),
          nHostNames = Math.round(Math.min(14, Math.max(4, cw / 100)));
    const put = (p: [number, number, number] | null, html: string, cls: string, act?: () => void, title = '') => {
      if (!p || hidden(p)) return;
      let el = pool[used];
      if (!el) { el = document.createElement('button'); el.type = 'button'; layerEl.appendChild(el); pool.push(el); }
      el.className = 'sx-mark ' + cls;
      if (el.innerHTML !== html) el.innerHTML = html;
      el.title = title;
      el.style.transform = `translate(${p[0].toFixed(1)}px, ${p[1].toFixed(1)}px)`;
      el.style.display = '';
      el.onclick = act ? (e) => { e.stopPropagation(); act(); } : null;
      used++;
    };
    const rel = (p: V3): V3 => sub(p, cam);
    const pxPerRad = canvas.clientWidth / (2 * sHalf());
    const discs = bodies.map((bd) => { const c = project(bd.rel, b, 3); return c ? [c[0], c[1], Math.asin(Math.min(bd.R / len(bd.rel), 1)) * pxPerRad * 0.98, len(bd.rel)] : null; })
      .filter(Boolean) as number[][];
    const hidden = (p: [number, number, number]) => discs.some(([x, y, r, d]) => p[2] > d && Math.hypot(p[0] - x, p[1] - y) < r);
    if (st.labels) {
      const cands: [number, [number, number, number], string, () => void][] = [];
      for (const nm of man.names) {
        let p: [number, number, number] | null, m: number;
        if (nm.layer === 'bg') {
          if (!bg || fBg < 0.3) continue;
          m = bg.g[nm.i];
          p = project(bgDir(nm.i), b);
          if (p) cands.push([m, p, nm.name, () => focusBg(nm.i)]);
          continue;
        }
        const L = layers.find((l) => l.name === nm.layer);
        if (!L) continue;
        const q = rel(starPos(L, nm.i, st.year)), d = len(q);
        m = L.mg[nm.i] + 5 * Math.log10(Math.max(d, 1e-9)) - 5;
        if (m > 4.5 + Math.max(0, 5 * Math.log10(60 / st.fov)) && !st.map) continue;
        p = project(q, b);
        if (p) cands.push([m, p, nm.name, () => focusStar(L, nm.i)]);
      }
      cands.sort((a, c) => a[0] - c[0]);
      for (const [, p, name, act] of cands.slice(0, nNames)) put(p, esc(name), 'star', act);
      if (sunDist > 1e-4 && !bodies.some((x) => x.name === 'Sun' && x.R / len(x.rel) > 0.02)) put(project(scl(cam, -1), b), 'Sun', 'sun', () => focusSun());
      if (st.planets && planetsValid && sunDist < 0.5) PLANETS.forEach((pl, i) => {
        if (atEarth() && i === 2) return;
        put(project(rel(scl(planetPos(pl, st.year), AU_PC)), b), esc(pl.name), 'planet', () => focusPlanet(i));
      });
      if (st.cons && sunDist < 150 && layers.length === 2) {
        for (const f of man.constellations.figures) {
          let acc: V3 = [0, 0, 0], n = 0;
          for (const s of f.segs) for (const [l, i] of [[s[0], s[1]], [s[2], s[3]]]) {
            const v = l === 2 ? (bg ? bgDir(i) : null) : norm(rel(starPos(layers.find((x) => x.name === (l === 0 ? 'near' : 'far'))!, i, st.year)));
            if (v) { acc = add(acc, v); n++; }
          }
          if (n) put(project(norm(acc), b), esc(f.name), 'cons');
        }
      }
    }
    if (st.objs) {
      for (const o of man.objects) put(project(rel(o.xyz), b), `<i></i>${esc(o.name)}`, 'obj', () => focusObject(o));
      if (fBg > 0.3) for (const u of man.unplaced) {
        const o = skyByName.get(u.name);
        if (o) put(project(mul(GAL, dir(o.ra, o.dec)), b), `<i></i>${esc(o.name)}`, 'obj dir', () => showUnplaced(u.name), 'direction only: ' + u.why);
      }
      for (const d of directions) put(project(dir(d.l, d.b), b), `<i></i>${esc(d.name)}`, 'dirn', () => showDirection(d));
    }
    if (st.hosts && systems.length && !atEarth() && sunDist > 0.01) {
      const near: [number, [number, number, number], System][] = [];
      for (const s of systems) {
        const q = rel(posOf({ kind: 'system', s }));
        const p = project(q, b);
        if (p) near.push([p[2], p, s]);
      }
      near.sort((a, c) => a[0] - c[0]);
      near.slice(0, nRings).forEach(([, p, s], k) => put(p, `<i></i>${k < nHostNames ? esc(s.host) : ''}`, 'host', () => focusSystem(s)));
    }
    if (sysOverlay && sysOverlay.fade > 0.3) {
      for (const { p, g, M } of sysOverlay.ps) {
        if (!g) continue;
        put(project(sysOverlay.toW(orbitPos(g, M)), b), esc(p.pl_name.replace(sysOverlay.s.host, '').trim() || p.pl_name), 'xplanet');
      }
    }
    for (let i = used; i < pool.length; i++) pool[i].style.display = 'none';
  }

  // ------------------------------------------------------------------ readout, scale bar, info panels
  const fmtD = (pc: number) => pc >= 0.5 ? `${pc < 10 ? pc.toFixed(2) : pc < 100 ? pc.toFixed(1) : Math.round(pc).toLocaleString('en-GB')} pc (${(pc * 3.26156).toPrecision(3)} ly)`
    : pc * 206265 >= 0.01 ? `${(pc * 206265).toPrecision(3)} au` : `${Math.round(pc * 206265 * AU_KM).toLocaleString('en-GB')} km`;
  const fmtYear = (y: number) => {
    const dy = y - NOW();
    if (Math.abs(dy) < 2000 && y > 1 && y < 9999) {
      const ms = (jdOf(y) - 2440587.5) * 864e5;
      return new Date(ms).toISOString().slice(0, 16).replace('T', ' ') + ' UTC';
    }
    const a = Math.round(Math.abs(dy)).toLocaleString('en-GB');
    return dy < 0 ? `${a} years ago` : `${a} years from now`;
  };
  const fmtAngle = (deg: number) => deg >= 10 ? `${Math.round(deg)}°` : deg >= 1 ? `${deg.toPrecision(2)}°` : deg * 60 >= 1 ? `${(deg * 60).toPrecision(2)}′` : `${(deg * 3600).toPrecision(2)}″`;
  function readout(b: Basis, cam: V3, sunDist: number, planetsValid: boolean) {
    const where = atEarth() ? 'From Earth' : st.mode === 'look' && st.anchor?.kind === 'sun' ? 'From the Sun' : sunDist < 1e-6 ? 'At the Sun' : `${fmtD(sunDist)} from the Sun`;
    const [l, bb] = lonlat(b.f), [ra, dec] = lonlat(mulT(GAL, b.f));
    const look = st.mode === 'look' ? ` · looking at RA ${sexa(ra, true, 0)} Dec ${sexa(dec, false, 0)} (l ${l.toFixed(1)}°, b ${bb.toFixed(1)}°) · field ${fmtAngle(st.fov)}` : '';
    const sunG = sunDist > 0.05 ? ` · the Sun here: G ${(SUN_MG + 5 * Math.log10(sunDist) - 5).toFixed(1)}` : '';
    $('.sx-readout').textContent = `${where}${look}${sunG}`;
    $('.sx-when').textContent = fmtYear(st.year) + (Math.abs(st.year - NOW()) > 1e4 ? ' · straight-line motion' : '') + (!planetsValid ? ' · planets not computed this far out' : '');
    // scale bar: a round length at the target's distance, or a round angle when standing still
    const bar = $('.sx-scale'), span = (st.fov * D2R) * (120 / canvas.clientWidth);
    let txt = '', frac = 1;
    if (st.mode === 'orbit') {
      const pc = span * Math.max(st.r, 1e-12);
      const au = pc * 206265;
      const [u, name]: [number, string] = au < 0.05 ? [1 / 206265 / AU_KM, 'km'] : au < 2000 ? [1 / 206265, 'au'] : [1, 'pc'];
      const v = pc / u, p10 = 10 ** Math.floor(Math.log10(v)), nice = [1, 2, 5, 10].map((m) => m * p10).filter((m) => m <= v).pop() || p10;
      frac = nice / v; txt = `${nice.toLocaleString('en-GB')} ${name}`;
    } else {
      const deg = span / D2R, p10 = 10 ** Math.floor(Math.log10(deg)), nice = [1, 2, 5, 10].map((m) => m * p10).filter((m) => m <= deg).pop() || p10;
      frac = nice / deg; txt = fmtAngle(nice);
    }
    (bar.firstElementChild as HTMLElement).style.width = `${(120 * frac).toFixed(1)}px`;
    bar.lastElementChild!.textContent = txt;
  }
  const info = $('.sx-info');
  const row = (k: string, v: string) => `<tr><td>${k}</td><td>${v}</td></tr>`;
  const pmv = (v: number | null, e1?: number | null, e2?: number | null, dp = 3) => v == null ? '—'
    : e1 != null && e2 != null ? `${v.toPrecision(dp)} <span class="small">+${Math.abs(e1).toPrecision(2)} −${Math.abs(e2).toPrecision(2)}</span>` : v.toPrecision(dp);
  const lightLeft = (pc: number, relErr: number) => {
    const ly = pc * 3.26156, y = st.year - ly, e = ly * relErr;
    const yr = (v: number) => (v >= 1 ? `${Math.round(v)}` : `${Math.round(1 - v)} BC`);
    return `${ly.toPrecision(3)} years: the light you see left it around ${yr(y)}${e >= 1 ? ` (± ${e.toPrecision(2)} yr)` : ''}`;
  };
  async function ids(L: Data) {
    if (!L.ids) L.ids = new BigInt64Array(await (await fetch('/explorer/' + (L.name === 'near' ? man.near.ids : man.far.ids))).arrayBuffer());
    return L.ids;
  }
  const flyBtn = (label = 'fly there') => `<button type="button" class="sx-link" data-fly>${label}</button>`;
  function wire(fn: () => void, sel = '[data-fly]') { const el = info.querySelector(sel) as HTMLElement | null; if (el) el.onclick = fn; }
  function showInfo(html: string) { info.innerHTML = `<button type="button" class="sx-x" aria-label="Close">×</button>${html}`; info.hidden = false; (info.querySelector('.sx-x') as HTMLElement).onclick = () => (info.hidden = true); }
  async function showStar(L: Data, i: number) {
    if (L.name === 'near' && i === SUN_I) return showSun();
    const p = starPos(L, i, st.year), d = len(p);
    const nm = man.names.find((n) => n.layer === L.name && n.i === i)?.name;
    const id = (await ids(L))[i];
    const isHip = id < 0n;
    const [l, b] = lonlat(norm(p)), [ra, dec] = lonlat(mulT(GAL, norm(p)));
    const label = isHip ? `HIP ${-id}` : `Gaia DR3 ${id}`;
    const v = Math.hypot(L.vx[i], L.vy[i], L.vz[i]) / KMS_PCYR, hasRv = L.flags[i] & man.flags.rv;
    const host = systems.find((s) => s.gaia && s.gaia[0] === L.name && s.gaia[1] === i);
    showInfo(`<b>${esc(nm || label)}</b>${nm ? `<div class="small mono">${esc(label)}</div>` : ''}
      <table>${row('distance', `${d.toFixed(d < 10 ? 2 : 1)} pc ± ${(L.rel[i] * d).toPrecision(2)} <span class="small">(16–84 %)</span>`)}
      ${row('light travel', lightLeft(d, L.rel[i]))}
      ${row('M<sub>G</sub>', `${L.mg[i].toFixed(2)}${L.name === 'far' ? ' <span class="small">(no dust correction)</span>' : ''}`)}
      ${row('BP−RP', L.flags[i] & man.flags.no_colour ? '— (not measured; drawn white)' : L.c[i].toFixed(2))}
      ${row('motion', `${v.toFixed(1)} km/s relative to the Sun${hasRv ? '' : ' <span class="small">(across the sky only: no radial velocity measured)</span>'}`)}
      ${row('RA, Dec', `<span class="mono">${sexa(ra, true, 1)} ${sexa(dec, false, 0)}</span>`)}${row('l, b', `${l.toFixed(3)}°, ${b.toFixed(3)}°`)}
      ${L.flags[i] & man.flags.wd ? row('class', 'white dwarf (GCNS probability > 0.5)') : ''}</table>
      ${host ? `<button type="button" class="sx-link" data-sys>${host.planets.length} known planet${host.planets.length > 1 ? 's' : ''}: open the system</button>` : flyBtn()}
      <p class="small">${L.flags[i] & man.flags.hip_parallax ? 'Distance from the Hipparcos parallax (van Leeuwen 2007): Gaia’s parallax fails for stars this bright.'
        : L.name === 'near' ? (isHip ? 'Hipparcos (Gaia lacks this bright star); distance 1/parallax.' : 'Gaia Catalogue of Nearby Stars; distance from its posterior.')
        : 'Gaia DR3 / Hipparcos; distance 1/parallax.'} No catalogued radius here, so close up it stays a point of light.
        <a href="https://simbad.cds.unistra.fr/simbad/sim-id?Ident=${encodeURIComponent(label)}" target="_blank" rel="noopener">SIMBAD</a></p>`);
    if (host) wire(() => focusSystem(host), '[data-sys]'); else wire(() => flyToStar(L, i));
  }
  function showBg(i: number) {
    if (!bg) return;
    const nm = man.names.find((n) => n.layer === 'bg' && n.i === i)?.name, id = bg.id[i];
    const label = id < 0n ? `HIP ${-id}` : `Gaia DR3 ${id}`;
    const [ra, dec] = lonlat(mulT(GAL, bgDir(i)));
    showInfo(`<b>${esc(nm || label)}</b>${nm ? `<div class="small mono">${esc(label)}</div>` : ''}
      <table>${row('G, BP−RP', `${bg.g[i].toFixed(2)}, ${bg.c[i].toFixed(2)}`)}${row('parallax', `${bg.plx[i].toFixed(2)} ± ${bg.eplx[i].toFixed(2)} mas`)}
      ${row('RA, Dec', `<span class="mono">${sexa(ra, true, 1)} ${sexa(dec, false, 0)}</span>`)}</table>
      <p class="small">Its parallax is too uncertain for a distance (signal-to-noise ${(bg.plx[i] / bg.eplx[i]).toFixed(1)} &lt; 5), so it is drawn only as seen from the
      Solar System and fades out as you leave. Gaia DR4 (December 2026) should place many of these.
      <a href="https://simbad.cds.unistra.fr/simbad/sim-id?Ident=${encodeURIComponent(label)}" target="_blank" rel="noopener">SIMBAD</a></p>`);
  }
  function showSun() {
    const d = len(camPos(basis()));
    showInfo(`<b>The Sun</b><table>${row('M<sub>G</sub>', `${SUN_MG.toFixed(2)} <span class="small">(Casagrande &amp; VandenBerg 2018)</span>`)}${row('BP−RP', SUN_BPRP.toFixed(2))}
      ${row('radius', '695,700 km')}${d > 0.01 ? row('from here', `G ${(SUN_MG + 5 * Math.log10(d) - 5).toFixed(2)} at ${fmtD(d)}`) : ''}</table>
      <p class="small">Drawn with the same colour calibration as every other star; its colour defines white on this page.</p>${flyBtn('the Solar System')}`);
    wire(() => focusSun());
  }
  function showPlanet(i: number) {
    const pl = PLANETS[i], p = planetPos(pl, st.year);
    showInfo(`<b>${pl.name}</b><table>${row('from the Sun', `${len(p).toFixed(3)} au`)}${row('from Earth', `${len(sub(p, planetPos(PLANETS[2], st.year))).toFixed(3)} au`)}
      ${row('radius', `${pl.R_km.toLocaleString('en-GB')} km`)}${row('geometric albedo', pl.p.toFixed(3))}${row('B−V', `${pl.bv.toFixed(2)} <span class="small">(drawn as BP−RP ${pl.bp_rp.toFixed(2)}: approximate)</span>`)}</table>
      <p class="small">Position: JPL approximate orbital elements (Standish), good to about an arcminute 1800–2050. Brightness: sunlight at the measured albedo with a
      Lambert phase law. ${i === 2 ? 'Earth here is the Earth–Moon barycentre. ' : ''}Moons and rings are not drawn.</p>${flyBtn()}`);
    wire(() => focusPlanet(i));
  }
  function showSystem(s: System) {
    const st_ = s.star;
    const pl = s.planets.map((p) => `<tr><td>${esc(p.pl_name.replace(s.host, '').trim() || p.pl_name)}${p.pl_controv_flag ? ' <span class="small" title="flagged controversial by the archive">(disputed)</span>' : ''}</td>
      <td>${pmv(p.pl_orbsmax, p.pl_orbsmaxerr1, p.pl_orbsmaxerr2)}</td><td>${p.pl_orbper != null ? p.pl_orbper.toPrecision(4) : '—'}</td>
      <td>${p.pl_rade != null ? p.pl_rade.toPrecision(3) : '—'}</td><td>${p.pl_bmasse != null ? `${p.pl_bmasse.toPrecision(3)}${p.pl_bmassprov && /sin/i.test(p.pl_bmassprov) ? ' <span class="small">min</span>' : ''}` : '—'}</td>
      <td class="small">${esc(p.discoverymethod)} ${p.disc_year}</td></tr>`).join('');
    const z = hz(st_.st_teff, st_.st_lum);
    const anyGuess = s.planets.some((p) => p.pl_orbincl == null), anyPhase = s.planets.some((p) => p.pl_tranmid == null);
    showInfo(`<b>${esc(s.host)}</b> <span class="small">${s.planets.length} planet${s.planets.length > 1 ? 's' : ''}${st_.sy_snum > 1 ? ` · ${st_.sy_snum} stars` : ''}</span>
      <table>${row('distance', `${s.d.toPrecision(4)} pc${s.d_err[1] != null ? ` <span class="small">+${Math.abs(s.d_err[1]!).toPrecision(2)} −${Math.abs(s.d_err[0] ?? 0).toPrecision(2)}</span>` : ''}`)}
      ${row('light travel', lightLeft(s.d, s.d_err[1] != null ? Math.abs(s.d_err[1]!) / s.d : 0))}
      ${row('star', `${st_.st_spectype ? esc(st_.st_spectype) + ' · ' : ''}${st_.st_teff ? st_.st_teff.toFixed(0) + ' K' : ''}${st_.st_rad ? ' · ' + st_.st_rad.toPrecision(3) + ' R☉' : ''}${st_.st_mass ? ' · ' + st_.st_mass.toPrecision(3) + ' M☉' : ''}`)}
      ${z ? row('habitable zone', `${z[0].toPrecision(3)}–${z[1].toPrecision(3)} au <span class="small">(model: Kopparapu+ 2013)</span>`) : ''}</table>
      <div class="sx-scroll"><table class="sx-pl"><tr><th></th><th>a (au)</th><th>P (d)</th><th>R (R⊕)</th><th>M (M⊕)</th><th>found</th></tr>${pl}</table></div>
      <p class="small">${anyGuess ? 'Solid orbits: inclination measured. Gold: not measured, drawn face-on as seen from the Sun. ' : 'Every inclination here is measured. '}
      ${anyPhase ? 'Positions along the orbits are measured only where a transit time exists; the others are placed at an arbitrary phase. ' : 'Every planet transits, so their positions are measured (propagated from the transit times). '}
      The orientation of each orbit on the sky (its node) is not measured and is drawn the same for all. ${st_.st_rad && s.gaia ? 'The star is drawn at its catalogued radius. ' : ''}Planets are markers, not light: their brightness is not measured.
      Values: NASA Exoplanet Archive composite table. <a href="https://exoplanetarchive.ipac.caltech.edu/overview/${encodeURIComponent(s.host)}" target="_blank" rel="noopener">archive page</a></p>${flyBtn()}`);
    wire(() => focusSystem(s));
  }
  function showObject(o: PlacedObj) {
    showInfo(`<b>${esc(o.name)}</b><table>${row('distance', `${o.d.toFixed(0)} pc ± ${(o.rel * o.d).toFixed(0)} <span class="small">(1/parallax; ${o.plx.toFixed(3)} ± ${o.plx_err.toFixed(3)} mas)</span>`)}
      ${row('light travel', lightLeft(o.d, o.rel))}</table><p>${esc(o.note)}</p><p><a href="${o.link}">programme page</a></p>${flyBtn()}`);
    wire(() => focusObject(o));
  }
  function showUnplaced(name: string) {
    const u = man.unplaced.find((x) => x.name === name), o = skyByName.get(name);
    if (!u || !o) return;
    showInfo(`<b>${esc(name)}</b><p>${esc(o.note)}</p><p class="small">Shown as a direction only: ${esc(u.why)}. It fades out as you leave the Solar System.</p><p><a href="${u.link}">programme page</a></p>`);
  }
  function showDirection(d: Dirn) { showInfo(`<b>${esc(d.name)}</b><p class="small">${esc(d.note)}</p><p class="small">A direction on the sky (l ${d.l.toFixed(1)}°, b ${d.b.toFixed(1)}°), the same from anywhere in the Galaxy.</p>`); }

  // ------------------------------------------------------------------ flights (smooth hops in log distance)
  let flight: { t0: number; dur: number; T0: V3; to: Anchor | null; T1: V3; r0: number; r1: number; peak: number;
    lon0: number; lat0: number; lon1: number | null; lat1: number | null; fov0: number; fov1: number } | null = null;
  function flyTo(to: Anchor | null, r: number, opts: { mode?: 'look' | 'orbit'; lon?: number; lat?: number; fov?: number; T?: V3 } = {}) {
    const T0 = target();
    const T1 = to ? posOf(to) : (opts.T ?? T0);
    const gap = len(sub(T1, T0));
    const r0 = Math.max(st.r, RMIN), r1 = Math.max(r, RMIN);
    const peak = Math.max(r0, r1, gap * 0.9);
    st.anchor = null; st.T = T0;
    if (opts.mode) st.mode = opts.mode;
    flight = { t0: performance.now(), dur: prefersReduced ? 1 : 1100 + 650 * Math.log10(1 + peak / Math.min(r0, r1)) / 4,
      T0, to, T1, r0, r1, peak, lon0: st.lon, lat0: st.lat, lon1: opts.lon ?? null, lat1: opts.lat ?? null, fov0: st.fov, fov1: opts.fov ?? st.fov };
    request();
  }
  function anim(t: number) {
    if (!flight) return;
    const f = flight, u = Math.min(1, (t - f.t0) / f.dur), s = u * u * (3 - 2 * u);
    const T1 = f.to ? posOf(f.to) : f.T1;                // follow a moving target
    st.T = add(f.T0, scl(sub(T1, f.T0), s));
    const l0 = Math.log(f.r0), l1 = Math.log(f.r1), lp = Math.log(f.peak);
    st.r = Math.exp(l0 + (l1 - l0) * s + (lp - Math.max(l0, l1)) * 4 * s * (1 - s));
    if (f.lon1 != null) st.lon = (f.lon0 + ((((f.lon1 - f.lon0) % 360) + 540) % 360 - 180) * s + 360) % 360;
    if (f.lat1 != null) st.lat = f.lat0 + (f.lat1 - f.lat0) * s;
    st.fov = Math.exp(Math.log(f.fov0) + (Math.log(f.fov1) - Math.log(f.fov0)) * s);
    if (u >= 1) { st.anchor = f.to; if (!f.to) st.T = f.T1; st.r = f.r1 <= RMIN ? RMIN : f.r1; flight = null; }
  }
  const viewToward = (v: V3): [number, number] => lonlat(mulT(frameM(), norm(v)));     // galactic vector -> frame lon/lat
  function focusStar(L: Data, i: number) {
    focus = { kind: 'star', L, i };
    const host = systems.find((s) => s.gaia && s.gaia[0] === L.name && s.gaia[1] === i);
    if (host) return focusSystem(host);
    showStar(L, i);
    if (st.mode === 'look') { const [lon, lat] = viewToward(sub(starPos(L, i, st.year), camPos(basis()))); flyTo(st.anchor, st.r, { lon, lat }); }
  }
  function flyToStar(L: Data, i: number) {
    focus = { kind: 'star', L, i };
    const d = len(sub(starPos(L, i, st.year), camPos(basis())));
    flyTo({ kind: 'star', L, i }, Math.max(0.02, d * 0.02), { mode: 'orbit', fov: Math.max(st.fov, 50) });
  }
  function focusBg(i: number) { focus = { kind: 'bg', i }; showBg(i); if (st.mode === 'look') { const [lon, lat] = viewToward(bgDir(i)); flyTo(st.anchor, st.r, { lon, lat }); } }
  function focusSystem(s: System) {
    focus = { kind: 'system', s };
    const amax = Math.max(...s.planets.map((p) => p.pl_orbsmax ?? 0), 0.05);
    setFrame('gal');
    flyTo({ kind: 'system', s }, (amax * 3.2 * AU_PC) / Math.tan((Math.min(st.fov, 70) * D2R) / 2), { mode: 'orbit', fov: Math.min(Math.max(st.fov, 50), 70) });
    showSystem(s);
  }
  function focusObject(o: PlacedObj) { focus = { kind: 'object', o }; setFrame('gal'); flyTo({ kind: 'object', o }, Math.max(2, o.d * 0.05), { mode: 'orbit', fov: 60 }); showObject(o); }
  function focusPlanet(i: number) {
    focus = { kind: 'planet', i };
    setFrame('ecl');
    const R = (PLANETS[i].R_km / AU_KM) * AU_PC;
    const [lonP] = lonlat(mulT(ECL, planetPos(PLANETS[i], st.year)));   // arrive from the sunward side, 35 deg off: a gibbous phase
    flyTo({ kind: 'planet', i }, R * 8, { mode: 'orbit', fov: 50, lon: (lonP + 35) % 360, lat: -12 });
    showPlanet(i);
  }
  function focusSun() {
    focus = { kind: 'sun' }; setFrame('ecl');
    const e = planetPos(PLANETS[2], st.year), [lonE] = lonlat(mulT(ECL, e));   // look across the Sun toward Earth's side, from 30 deg above the ecliptic
    flyTo({ kind: 'sun' }, 45 * AU_PC, { mode: 'orbit', fov: 60, lon: (lonE + 200) % 360, lat: -30 }); showSun();
  }
  function earthSky(lon?: number, lat?: number, fov = 100) {
    focus = null; info.hidden = true;
    if (lon == null) {                                   // tonight: the midnight sky, away from the Sun
      const e = planetPos(PLANETS[2], st.year);
      [lon, lat] = viewToward(e);
      lat = Math.max(-60, Math.min(60, lat!));
    }
    flyTo({ kind: 'planet', i: 2 }, RMIN, { mode: 'look', lon, lat, fov });
  }
  function neighbourhood() { focus = null; info.hidden = true; setFrame('gal'); flyTo({ kind: 'sun' }, 18, { mode: 'orbit', fov: 60, lat: -20 }); }
  function lookHere() { const b = basis(); st.T = camPos(b); st.anchor = null; st.r = RMIN; st.mode = 'look'; request(); }

  // ------------------------------------------------------------------ picking
  function pick(x: number, y: number) {
    const b = basis(), cam = camPos(b);
    let best: [number, () => void] | null = null;
    const consider = (p: [number, number, number] | null, m: number, act: () => void) => {
      if (!p) return;
      const dd = Math.hypot(p[0] - x, p[1] - y);
      if (dd > 14) return;
      const score = dd / 14 + (st.map ? 0 : Math.max(0, m - 6) * 0.15);
      if (!best || score < best[0]) best = [score, act];
    };
    for (const L of layers) for (let i = 0; i < L.n; i++) {
      const q = sub(starPos(L, i, st.year), cam);
      if (dot(q, b.f) <= 0) continue;
      const p = project(q, b);
      if (p) consider(p, L.mg[i] + 5 * Math.log10(Math.max(p[2], 1e-12)) - 5, () => { focus = { kind: 'star', L, i }; showStar(L, i); });
    }
    if (bg && len(cam) < 50) for (let i = 0; i < bg.n; i++) consider(project(bgDir(i), b), bg.g[i], () => { focus = { kind: 'bg', i }; showBg(i); });
    if (st.planets && len(cam) < 0.5) PLANETS.forEach((pl, i) => consider(project(sub(scl(planetPos(pl, st.year), AU_PC), cam), b), -5, () => { focus = { kind: 'planet', i }; showPlanet(i); }));
    if (best) (best as [number, () => void])[1]();
  }

  // ------------------------------------------------------------------ input
  let drag: { x: number; y: number; lon: number; lat: number; moved: boolean } | null = null;
  const pointers = new Map<number, { x: number; y: number }>();
  let pinch0 = 0, r0 = 0, fov0 = 0;
  const clampFov = (f: number) => Math.max(st.mode === 'look' ? 0.02 : 15, Math.min(st.mode === 'look' ? 200 : 120, f));
  canvas.addEventListener('pointerdown', (e) => {
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 2) { const [a, c] = [...pointers.values()]; pinch0 = Math.hypot(a.x - c.x, a.y - c.y); r0 = st.r; fov0 = st.fov; drag = null; return; }
    drag = { x: e.clientX, y: e.clientY, lon: st.lon, lat: st.lat, moved: false };
    if (flight && !tour.active) { st.anchor = flight.to; flight = null; }
  });
  canvas.addEventListener('pointermove', (e) => {
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 2) {
      const [a, c] = [...pointers.values()], k = pinch0 / Math.max(Math.hypot(a.x - c.x, a.y - c.y), 1);
      if (st.mode === 'look') st.fov = clampFov(fov0 * k); else st.r = Math.min(Math.max(r0 * k, 1e-9), 8000);
      request(); return;
    }
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    const k = st.fov / canvas.clientWidth;
    if (st.mode === 'look') st.lon = (drag.lon + (dx * k) / Math.max(Math.cos(st.lat * D2R), 0.05) + 360) % 360;   // grab the sky
    else st.lon = (drag.lon - dx * k * 1.3 + 360) % 360;                                                         // turn the world
    st.lat = Math.max(-89.9, Math.min(89.9, drag.lat + dy * k * (st.mode === 'look' ? 1 : 1.3)));
    request();
  });
  const up = (e: PointerEvent) => {
    pointers.delete(e.pointerId);
    if (drag && !drag.moved && e.type === 'pointerup') { const r = canvas.getBoundingClientRect(); pick(e.clientX - r.left, e.clientY - r.top); }
    drag = null;
  };
  canvas.addEventListener('pointerup', up);
  canvas.addEventListener('pointercancel', up);
  canvas.addEventListener('dblclick', () => {
    if (!focus) return;
    const f = focus;
    if (f.kind === 'star') flyToStar(f.L, f.i); else if (f.kind === 'system') focusSystem(f.s); else if (f.kind === 'object') focusObject(f.o);
    else if (f.kind === 'planet') focusPlanet(f.i); else if (f.kind === 'sun') focusSun();
  });
  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    if (flight && !tour.active) { st.anchor = flight.to; flight = null; }
    const k = Math.exp(e.deltaY * 0.0015);
    if (st.mode === 'look' || e.shiftKey) st.fov = clampFov(st.fov * k);
    else st.r = Math.min(Math.max(st.r * k, 1e-9), 8000);
    request();
  }, { passive: false });
  root.addEventListener('keydown', (e) => {
    const t = e.target as HTMLElement;
    if (t.tagName === 'INPUT' || t.tagName === 'SELECT') return;
    const k = e.key, step = st.fov / 30;
    const acts: Record<string, () => void> = {
      ArrowLeft: () => (st.lon = (st.lon + step + 360) % 360), ArrowRight: () => (st.lon = (st.lon - step + 360) % 360),
      ArrowUp: () => (st.lat = Math.min(89.9, st.lat + step)), ArrowDown: () => (st.lat = Math.max(-89.9, st.lat - step)),
      '+': () => (st.mode === 'look' ? (st.fov = clampFov(st.fov / 1.25)) : (st.r *= 0.8)), '=': () => acts['+'](),
      '-': () => (st.mode === 'look' ? (st.fov = clampFov(st.fov * 1.25)) : (st.r *= 1.25)),
      e: () => earthSky(), s: () => focusSun(), n: () => neighbourhood(), t: () => tour.start(),
      c: () => toggle('cons'), m: () => toggle('map'), l: () => toggle('labels'), g: () => toggle('grid'),
      ' ': () => { rateEl.value = st.rate ? '0' : '1'; rateEl.dispatchEvent(new Event('change')); },
      Escape: () => { info.hidden = true; tour.stop(); },
    };
    if (acts[k]) { e.preventDefault(); acts[k](); request(); }
  });
  new ResizeObserver(request).observe(canvas);

  // ------------------------------------------------------------------ controls
  const form = $<HTMLFormElement>('.sx-bar');
  const ctl = (n: string) => form.querySelector(`[name="${n}"]`) as HTMLInputElement;
  type Flag = 'map' | 'smear' | 'grid' | 'rings' | 'labels' | 'hosts' | 'hz' | 'cons' | 'planets' | 'glow' | 'objs' | 'auto';
  const toggle = (key: Flag) => { st[key] = !st[key]; const el = ctl(key); if (el) el.checked = st[key]; request(); };
  for (const key of ['map', 'smear', 'grid', 'rings', 'labels', 'hosts', 'hz', 'cons', 'planets', 'glow', 'objs', 'auto'] as Flag[]) {
    const el = ctl(key);
    if (!el) continue;
    el.checked = st[key];
    el.addEventListener('change', () => { st[key] = el.checked; request(); });
  }
  const expoEl = ctl('expo');
  expoEl.value = String(st.expo);
  expoEl.addEventListener('input', () => { st.expo = +expoEl.value; request(); });
  for (const r of form.querySelectorAll<HTMLInputElement>('[name="light"]')) {
    r.checked = (r.value === 'eye') === st.eye;
    r.addEventListener('change', () => { st.eye = r.value === 'eye'; st.expo = st.eye ? -2.2 : -2.5; expoEl.value = String(st.expo); request(); });
  }
  for (const r of form.querySelectorAll<HTMLInputElement>('[name="frame"]')) {
    r.checked = r.value === st.frame;
    r.addEventListener('change', () => { const f = basis().f; st.frame = r.value as Frame; [st.lon, st.lat] = viewToward(f); request(); });
  }
  const rateEl = form.querySelector('[name="rate"]') as HTMLSelectElement;
  rateEl.addEventListener('change', () => { st.rate = +rateEl.value; lastFrame = performance.now(); request(); });
  const deepEl = ctl('deep'), dateEl = ctl('date');
  const deepOf = (dy: number) => Math.sign(dy) * Math.log10(1 + Math.abs(dy)) / 6 * 1000;
  function syncTime() {
    const dy = st.year - NOW();
    if (document.activeElement !== deepEl) deepEl.value = String(Math.round(deepOf(dy)));
    if (document.activeElement !== dateEl && st.year > 1 && st.year < 9999) dateEl.value = new Date((jdOf(st.year) - 2440587.5) * 864e5).toISOString().slice(0, 10);
  }
  deepEl.addEventListener('input', () => {
    const s = +deepEl.value / 1000;
    st.year = NOW() + Math.sign(s) * (10 ** (6 * Math.abs(s)) - 1);
    syncTime(); request();
  });
  dateEl.addEventListener('change', () => { if (!isNaN(Date.parse(dateEl.value))) { st.year = yearOf(Date.parse(dateEl.value + 'T00:00:00Z')); syncTime(); request(); } });
  syncTime();
  root.querySelectorAll<HTMLButtonElement>('[data-act]').forEach((bt) => bt.addEventListener('click', () => {
    const a = bt.dataset.act;
    if (a === 'earth') earthSky(); else if (a === 'sun') focusSun(); else if (a === 'out') neighbourhood(); else if (a === 'tour') tour.start();
    else if (a === 'look') lookHere();
    else if (a === 'now') { st.year = NOW(); st.rate = 0; rateEl.value = '0'; syncTime(); request(); }
    else if (a === 'full') { if (document.fullscreenElement) document.exitFullscreen(); else root.requestFullscreen?.(); }
  }));

  // search
  const go = ctl('goto'), list = $('.sx-targets');
  function buildSearch() {
    const opts = new Set<string>(['Sun', 'Earth', ...PLANETS.map((p) => p.name)]);
    for (const n of man.names) opts.add(n.name);
    for (const o of man.objects) opts.add(o.name);
    for (const s of systems) opts.add(s.host);
    for (const f of man.constellations.figures) opts.add(f.name);
    list.innerHTML = [...opts].sort().map((o) => `<option value="${esc(o)}"></option>`).join('');
  }
  go.addEventListener('change', () => {
    const q = go.value.trim().toLowerCase();
    if (!q) return;
    go.blur();
    if (q === 'sun') return focusSun();
    if (q === 'earth') return earthSky();
    const pi = PLANETS.findIndex((p) => p.name.toLowerCase() === q);
    if (pi >= 0) return focusPlanet(pi);
    const s = systems.find((x) => x.host.toLowerCase() === q);
    if (s) return focusSystem(s);
    const o = man.objects.find((x) => x.name.toLowerCase() === q);
    if (o) return focusObject(o);
    const n = man.names.find((x) => x.name.toLowerCase() === q);
    if (n) { if (n.layer === 'bg') return focusBg(n.i); const L = layers.find((l) => l.name === n.layer); if (L) return focusStar(L, n.i); }
    const f = man.constellations.figures.find((x) => x.name.toLowerCase() === q || x.id.toLowerCase() === q);
    if (f) { st.cons = true; ctl('cons').checked = true; return lookAtFigure(f); }
    status.textContent = `"${go.value}" is not in these catalogues`;
    setTimeout(() => (status.textContent = ''), 2500);
  });
  const figureVerts = (f: Manifest['constellations']['figures'][number]): V3[] => {
    const out: V3[] = [];
    for (const s of f.segs) for (const [l, i] of [[s[0], s[1]], [s[2], s[3]]]) {
      if (l === 2) { if (bg) out.push(scl(bgDir(i), 1e4)); }
      else out.push(starPos(layers.find((x) => x.name === (l === 0 ? 'near' : 'far'))!, i, st.year));
    }
    return out;
  };
  function lookAtFigure(f: Manifest['constellations']['figures'][number]) {
    const v = figureVerts(f).map(norm).reduce((a, c) => add(a, c), [0, 0, 0] as V3);
    const [lon, lat] = viewToward(v);
    if (atEarth()) flyTo(st.anchor, st.r, { lon, lat, fov: 70 }); else earthSky(lon, lat, 70);
  }

  // ------------------------------------------------------------------ the tour
  const cap = $('.sx-caption');
  const tour = (() => {
    type Step = { text: string; go: () => void; hold?: () => void };
    const fig = (id: string) => man.constellations.figures.find((f) => f.id === id);
    const sysNamed = (n: string) => systems.find((s) => s.host === n);
    const steps: Step[] = [
      { text: 'This is tonight’s midnight sky from Earth, above the atmosphere: every star is a catalogue entry, coloured by its own measured spectrum, and the glow is the summed light of the 1.8 billion fainter stars Gaia catalogued. Nothing is painted in.',
        go: () => { set({ cons: false, map: false }); earthSky(); } },
      { text: 'The constellations are only patterns seen from here. Each line joins two real stars at their measured distances, so watch what happens when we leave.',
        go: () => { set({ cons: true }); const f = fig('Ori'); if (f) lookAtFigure(f); } },
      { text: 'Orion from 300 parsecs off to the side. Its stars are between 75 and 600 pc away; the figure only exists from near the Sun.',
        go: () => { const f = fig('Ori'); if (!f) return; const v = figureVerts(f).filter((p) => len(p) < 3000); const c = scl(v.reduce((a, p) => add(a, p), [0, 0, 0] as V3), 1 / v.length);
          const [lon, lat] = viewToward(add(norm(cross([0, 0, 1], c)), [0, 0, -0.18])); focus = null; info.hidden = true;
          flyTo(null, 650, { mode: 'orbit', T: c, lon, lat, fov: 60 }); } },
      { text: 'Back home: the Solar System, with each planet where JPL’s orbital elements put it today. Sizes are true; the brightness is sunlight reflected at each planet’s measured albedo.',
        go: () => { set({ cons: false }); focusSun(); } },
      { text: 'One parsec out (3.26 light years). From here the Sun is a magnitude −0.3 star, among the brightest in this sky.',
        go: () => { focus = null; info.hidden = true; flyTo({ kind: 'sun' }, 1, { mode: 'orbit', fov: 60, lat: -10 }); } },
      { text: 'The nearest stars. Map mode is on: most of them are red dwarfs far too faint to see with the naked eye, so they are drawn as dots, not as light.',
        go: () => { set({ map: true }); neighbourhood(); } },
      { text: 'Proxima Centauri b, 1.3 pc away, inside its star’s habitable zone (dashed: a model, not a measurement). Its orbit’s inclination is not measured, so it is drawn gold, face-on.',
        go: () => { set({ map: false }); const s = sysNamed('Proxima Cen'); if (s) focusSystem(s); } },
      { text: 'TRAPPIST-1: seven planets that all transit, so the inclinations are measured and each planet is where its transit times put it, right now.',
        go: () => { const s = sysNamed('TRAPPIST-1'); if (s) focusSystem(s); } },
      { text: 'T Coronae Borealis, about 900 pc away: the recurrent nova we are waiting on. Its last eruption, in 1946, is light that left it around 1,000 years earlier.',
        go: () => { const o = man.objects.find((x) => x.name === 'T CrB'); if (o) focusObject(o); } },
      { text: 'Every star Gaia places within 100 pc. The sharp edge is the catalogue’s limit, not the Galaxy’s; the brighter stars beyond are drawn out to a few kiloparsecs.',
        go: () => { set({ map: true }); focus = null; info.hidden = true; flyTo({ kind: 'sun' }, 420, { mode: 'orbit', fov: 60, lat: -28 }); } },
      { text: 'Deep time: the Plough (the Big Dipper) from Earth, running from 100,000 years ago to 100,000 years ahead. Stars move along their measured velocities in straight lines.',
        go: () => { set({ map: false, cons: true }); st.year = NOW() - 1e5; syncTime(); const f = fig('UMa'); if (f) lookAtFigure(f); st.rate = 0; },
        hold: () => { if (!flight) { st.rate = 10000; rateEl.value = '10000'; if (st.year > NOW() + 1e5) { st.year = NOW() - 1e5; } } } },
      { text: 'That is the tour. Everything here is a catalogue entry or a stated model; the table under the view says which. Search for any star, planet or system, or drag and scroll to wander.',
        go: () => { st.rate = 0; st.year = NOW(); syncTime(); set({ cons: false, map: false }); earthSky(); } },
    ];
    let k = -1, active = false;
    const set = (o: Partial<Record<Flag, boolean>>) => { for (const [key, v] of Object.entries(o)) { (st as Record<string, unknown>)[key] = v; const el = ctl(key); if (el) el.checked = !!v; } };
    const show = () => {
      cap.hidden = false;
      cap.querySelector('p')!.textContent = steps[k].text;
      cap.querySelector('.sx-step')!.textContent = `${k + 1} / ${steps.length}`;
      (cap.querySelector('[data-prev]') as HTMLButtonElement).disabled = k === 0;
      (cap.querySelector('[data-next]') as HTMLButtonElement).textContent = k === steps.length - 1 ? 'finish' : 'next ›';
      steps[k].go(); request();
    };
    cap.querySelector('[data-prev]')!.addEventListener('click', () => { if (k > 0) { st.rate = 0; k--; show(); } });
    cap.querySelector('[data-next]')!.addEventListener('click', () => { st.rate = 0; if (k < steps.length - 1) { k++; show(); } else api.stop(); });
    cap.querySelector('[data-close]')!.addEventListener('click', () => api.stop());
    const api = {
      get active() { return active; },
      start() { active = true; k = 0; show(); },
      stop() { if (!active) return; active = false; cap.hidden = true; st.rate = 0; rateEl.value = '0'; request(); },
      tick(_t: number) { if (active && steps[k]?.hold) steps[k].hold!(); },
    };
    return api;
  })();

  // ------------------------------------------------------------------ URL state: every view is a link
  let hashTimer = 0, lastHash = '';
  const anchorKey = (a: Anchor | null): string => {
    if (!a) return '';
    switch (a.kind) {
      case 'sun': return 'sun';
      case 'planet': return 'planet:' + PLANETS[a.i].name;
      case 'star': return `star:${a.L.name}:${a.i}`;
      case 'system': return 'sys:' + a.s.host;
      case 'object': return 'obj:' + a.o.name;
      case 'bg': return 'bg:' + a.i;
    }
  };
  function writeHash() {
    if (flight || tour.active) return;
    clearTimeout(hashTimer);
    hashTimer = window.setTimeout(() => {
      const a = anchorKey(st.anchor);
      const parts = [`m=${st.mode}`, a ? `a=${encodeURIComponent(a)}` : `t=${st.T.map((v) => v.toPrecision(8)).join(',')}`,
        st.r > 1e-11 ? `r=${st.r.toPrecision(4)}` : '', `lon=${st.lon.toFixed(2)}`, `lat=${st.lat.toFixed(2)}`, `fov=${st.fov.toPrecision(3)}`,
        st.frame !== 'gal' ? `frame=${st.frame}` : '', Math.abs(st.year - NOW()) > 1 / 365.25 ? `y=${st.year.toFixed(4)}` : '', st.eye ? 'eye=1' : '',
        focus?.kind === 'system' ? `f=${encodeURIComponent('sys:' + focus.s.host)}` : ''].filter(Boolean);
      lastHash = '#' + parts.join('&');
      if (location.hash !== lastHash) history.replaceState(null, '', lastHash);
    }, 400);
  }
  function readHash(h: URLSearchParams) {
    const num = (k: string) => { const v = h.get(k); return v != null && v !== '' && Number.isFinite(+v) ? +v : null; };
    // legacy links: /sky/#frame=&lon=&lat=&fov=&date= (from Earth) and /explore/#t=&r=&yaw=&pitch=&sys= (3D)
    if (h.has('yaw') || (h.has('t') && !h.has('m'))) {
      st.mode = 'orbit'; st.anchor = null;
      const t = h.get('t')?.split(',').map(Number);
      if (t && t.length === 3 && t.every(Number.isFinite)) st.T = t as V3;
      st.r = num('r') ?? 1; st.lon = num('yaw') ?? 0; st.lat = num('pitch') ?? -8; st.fov = 60;
      const sys = h.get('sys');
      if (sys) pendingFocus = 'sys:' + sys;
      return;
    }
    if (['equ', 'gal', 'ecl'].includes(h.get('frame') || '')) st.frame = h.get('frame') as Frame;
    if (h.get('m') === 'look' || h.get('m') === 'orbit') st.mode = h.get('m') as 'look' | 'orbit';
    st.lon = num('lon') ?? st.lon; st.lat = num('lat') ?? st.lat; st.fov = num('fov') ?? st.fov; st.r = num('r') ?? (st.mode === 'look' ? RMIN : st.r);
    if (h.get('date') && !isNaN(Date.parse(h.get('date')!))) st.year = yearOf(Date.parse(h.get('date')!));
    const y = num('y'); if (y != null && Math.abs(y - NOW()) <= MAX_DT) st.year = y;
    if (h.get('mode') === 'eye' || h.get('eye') === '1') st.eye = true;
    const t = h.get('t')?.split(',').map(Number);
    if (t && t.length === 3 && t.every(Number.isFinite)) { st.T = t as V3; st.anchor = null; }
    const a = h.get('a');
    if (a) {
      if (a === 'sun') st.anchor = { kind: 'sun' };
      else if (a.startsWith('planet:')) { const i = PLANETS.findIndex((p) => p.name === a.slice(7)); if (i >= 0) st.anchor = { kind: 'planet', i }; }
      else { pendingAnchor = a; st.anchor = null; }
    }
    const f = h.get('f'); if (f) pendingFocus = f;
  }
  let pendingAnchor = '', pendingFocus = '';
  function resolvePending() {
    const resolve = (key: string): Anchor | null => {
      if (key.startsWith('sys:')) { const s = systems.find((x) => x.host === key.slice(4)); return s ? { kind: 'system', s } : null; }
      if (key.startsWith('obj:')) { const o = man.objects.find((x) => x.name === key.slice(4)); return o ? { kind: 'object', o } : null; }
      if (key.startsWith('star:')) { const [, ln, i] = key.split(':'); const L = layers.find((l) => l.name === ln); return L && +i < L.n ? { kind: 'star', L, i: +i } : null; }
      if (key.startsWith('bg:') && bg) return { kind: 'bg', i: +key.slice(3) };
      return null;
    };
    if (pendingAnchor) { const a = resolve(pendingAnchor); if (a) { st.anchor = a; pendingAnchor = ''; } }
    if (pendingFocus) {
      const a = resolve(pendingFocus);
      if (a) {
        pendingFocus = ''; focus = a;
        if (a.kind === 'system') { if (!st.anchor && !h0.has('a')) st.anchor = a; showSystem(a.s); }
      }
    }
  }
  const h0 = new URLSearchParams(location.hash.slice(1));
  const fresh = ![...h0.keys()].length;
  readHash(h0);
  addEventListener('hashchange', () => { if (location.hash !== lastHash) { readHash(new URLSearchParams(location.hash.slice(1))); resolvePending(); syncTime(); request(); } });
  if (fresh) {                                           // tonight's midnight sky from Earth
    const e = planetPos(PLANETS[2], st.year);
    [st.lon, st.lat] = viewToward(e);
    st.lat = Math.max(-60, Math.min(60, st.lat));
  }

  // ------------------------------------------------------------------ load, in order of what the first view needs
  try {
    await Promise.all([loadLayer('near', man.near, true).then((d) => layers.push(d)), loadGlow(), loadBg()]);
    status.textContent = '';
    resolvePending();
    request();
    loadLayer('far', man.far, false).then((d) => { layers.push(d); layers.sort((a, c) => (a.name === c.name ? 0 : a.name === 'near' ? -1 : 1)); resolvePending(); request(); });
    fetch('/explorer/' + man.systems.file).then((r) => r.json()).then((j: { planet_keys: string[]; systems: (Omit<System, 'planets'> & { planets: unknown[][] })[] }) => {
      systems = j.systems.map((s) => ({ ...s, star: s.star || {}, d_err: (s as System).d_err || [null, null],
        planets: s.planets.map((row) => Object.fromEntries(j.planet_keys.map((k, i) => [k, row[i]]))) })) as unknown as System[];
      buildSearch(); resolvePending(); request();
    });
    buildSearch();
    const hint = $('.sx-hint');
    if (hint && fresh) { hint.hidden = false; setTimeout(() => (hint.hidden = true), 9000); }
  } catch (e) {
    status.textContent = 'Could not load the catalogues: ' + (e as Error).message;
    throw e;
  }
}
