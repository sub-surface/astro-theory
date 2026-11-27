// The sky viewer (layer 1: the sky from Earth, above the atmosphere). Data and provenance: /viewer/manifest.json,
// written by scripts/infra/export_viewer.py. Rendering: shaders.ts. Physical units throughout: stars carry their
// illuminance in lux, the Milky Way its luminance in cd m-2, and the tone mapper is the only non-physical step.
import { STAR_VS, STAR_FS, QUAD_VS, GLOW_FS, TONE_FS, LINE_VS, LINE_FS } from './shaders';
import { GAL, IDENT, D2R, MAS, dir, lonlat, mul, mulT, cross, dot, norm, jyear, earthState, sexa, type V3 } from './ephem';

type Manifest = {
  colour: { bp_rp: number[]; x: number[]; y: number[]; a: number[]; s: number[]; white_bp_rp: number; n_spectra: number; source: string };
  stars: { files: { file: string; n: number; g_range: number[] }[]; epoch: number; release: string; names: Record<string, string> };
  glow?: { file: string; width: number; height: number; log_range: number[]; bp_rp_range: number[] };
  generated: string;
};
type Obj = { name: string; ra: number; dec: number; link: string; note: string };
type Dirn = { name: string; l: number; b: number; note: string };
type Stars = { n: number; id: BigInt64Array; ra: Float32Array; dec: Float32Array; pmra: Float32Array; pmdec: Float32Array;
  plx: Float32Array; g: Float32Array; c: Float32Array; eplx: Float32Array; flags: Uint8Array; dirs: Float32Array; vao: WebGLVertexArrayObject; dirBuf: WebGLBuffer };

const BASE = '/viewer/';
const prefersReduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!);

export async function startSky(root: HTMLElement, objects: Obj[], directions: Dirn[]) {
  const canvas = root.querySelector('canvas') as HTMLCanvasElement;
  const $ = (s: string) => root.querySelector(s) as HTMLElement;
  const status = $('.sv-status');
  const gl = canvas.getContext('webgl2', { antialias: false, alpha: false, preserveDrawingBuffer: false });
  if (!gl) { status.textContent = 'This viewer needs WebGL2, which this browser does not provide.'; return; }
  const floatRT = !!(gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'));

  // ------------------------------------------------------------------ GL helpers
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
  const P = { star: prog(STAR_VS, STAR_FS), glow: prog(QUAD_VS, GLOW_FS), tone: prog(QUAD_VS, TONE_FS), line: prog(LINE_VS, LINE_FS) };

  // ------------------------------------------------------------------ data
  status.textContent = 'Loading the catalogue…';
  const man: Manifest = await (await fetch(BASE + 'manifest.json')).json();
  const C = man.colour;
  const lutTex = gl.createTexture()!;
  {
    const n = C.bp_rp.length, d = new Float32Array(4 * n);
    for (let i = 0; i < n; i++) d.set([C.x[i], C.y[i], C.a[i], C.s[i]], 4 * i);
    gl.bindTexture(gl.TEXTURE_2D, lutTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, n, 1, 0, gl.RGBA, gl.FLOAT, d);   // half floats: filterable everywhere
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  }
  const lutAt = (arr: number[], c: number) => {
    const t = Math.min(Math.max((c - C.bp_rp[0]) / (C.bp_rp[C.bp_rp.length - 1] - C.bp_rp[0]), 0), 1) * (arr.length - 1);
    const i = Math.min(Math.floor(t), arr.length - 2);
    return arr[i] + (arr[i + 1] - arr[i]) * (t - i);
  };

  // white point: the Sun's colour on the same calibration (Bradford chromatic adaptation to D65, then XYZ -> sRGB)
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

  let glowTex: WebGLTexture | null = null;
  async function loadGlow() {
    const G = man.glow;
    if (!G) return;
    const buf = await (await fetch(BASE + G.file)).arrayBuffer();
    const n = G.width * G.height, raw = new Uint16Array(buf);
    const [l0, l1] = G.log_range, [c0, c1] = G.bp_rp_range;
    const d = new Float32Array(2 * n);
    for (let i = 0; i < n; i++) { d[2 * i] = l0 + (l1 - l0) * raw[i] / 65535; d[2 * i + 1] = c0 + (c1 - c0) * raw[n + i] / 65535; }
    glowTex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, glowTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG32F, G.width, G.height, 0, gl.RG, gl.FLOAT, d);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
  }

  const tiers: Stars[] = [];
  async function loadTier(f: { file: string; n: number }) {
    const buf = await (await fetch(BASE + f.file)).arrayBuffer();
    const n = f.n;
    let o = 0;
    const take = <T>(C: new (b: ArrayBuffer, o: number, n: number) => T, bytes: number): T => { const a = new C(buf, o, n); o += bytes * n; return a; };
    const id = take(BigInt64Array, 8), ra = take(Float32Array, 4), dec = take(Float32Array, 4), pmra = take(Float32Array, 4), pmdec = take(Float32Array, 4);
    const plx = take(Float32Array, 4), gq = take(Uint16Array, 2), cq = take(Int16Array, 2), eq = take(Uint16Array, 2), flags = take(Uint8Array, 1);
    const g = new Float32Array(n), c = new Float32Array(n), eplx = new Float32Array(n);
    for (let i = 0; i < n; i++) { g[i] = (gq[i] - 2000) / 1000; c[i] = cq[i] / 1000; eplx[i] = eq[i] / 100; }
    const vao = gl.createVertexArray()!;
    gl.bindVertexArray(vao);
    const attr = (name: string, data: Float32Array, size: number) => {
      const b = gl.createBuffer()!;
      gl.bindBuffer(gl.ARRAY_BUFFER, b);
      gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
      const loc = gl.getAttribLocation(P.star.p, name);
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
      return b;
    };
    const phot = new Float32Array(2 * n);
    for (let i = 0; i < n; i++) { phot[2 * i] = g[i]; phot[2 * i + 1] = c[i]; }
    const pr = new Float32Array(n);
    for (let i = 0; i < n; i++) pr[i] = Math.max(plx[i], 0) * MAS;
    const dirs = new Float32Array(3 * n);
    const dirBuf = attr('aDir', dirs, 3);
    attr('aPhot', phot, 2);
    attr('aPlx', pr, 1);
    gl.bindVertexArray(null);
    const s: Stars = { n, id, ra, dec, pmra, pmdec, plx, g, c, eplx, flags, dirs, vao, dirBuf };
    moveStars(s);
    tiers.push(s);
  }

  // positions at the display date: linear proper motion on the sphere from the catalogue epoch
  let when = new Date();
  function moveStars(s: Stars) {
    const dt = jyear(when) - man.stars.epoch;
    for (let i = 0; i < s.n; i++) {
      const a = s.ra[i] * D2R, d = s.dec[i] * D2R;
      const ca = Math.cos(a), sa = Math.sin(a), cd = Math.cos(d), sd = Math.sin(d);
      const ma = s.pmra[i] * MAS * dt, md = s.pmdec[i] * MAS * dt;
      // p + mu_alpha* e_alpha + mu_delta e_delta, renormalised
      let x = cd * ca - ma * sa - md * sd * ca, y = cd * sa + ma * ca - md * sd * sa, z = sd + md * cd;
      const r = Math.hypot(x, y, z);
      s.dirs[3 * i] = x / r; s.dirs[3 * i + 1] = y / r; s.dirs[3 * i + 2] = z / r;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, s.dirBuf);
    gl.bufferData(gl.ARRAY_BUFFER, s.dirs, gl.STATIC_DRAW);
  }

  // ------------------------------------------------------------------ view state
  const st = { frame: 'gal' as 'gal' | 'equ', lon: 0, lat: 0, fov: 110, expo: -2.5, mode: 'camera' as 'camera' | 'eye',
    grid: true, glow: true, objs: true, labels: true, seeing: 2.0 };
  const frameM = () => (st.frame === 'gal' ? GAL : IDENT);
  function readHash() {
    const h = new URLSearchParams(location.hash.slice(1));
    const num = (k: string) => (h.has(k) && isFinite(+h.get(k)!) ? +h.get(k)! : null);
    if (h.get('frame') === 'equ' || h.get('frame') === 'gal') st.frame = h.get('frame') as 'gal' | 'equ';
    st.lon = num('lon') ?? st.lon; st.lat = num('lat') ?? st.lat; st.fov = num('fov') ?? st.fov; st.expo = num('expo') ?? st.expo;
    if (h.get('mode') === 'eye' || h.get('mode') === 'camera') st.mode = h.get('mode') as 'camera' | 'eye';
    if (h.get('date') && !isNaN(Date.parse(h.get('date')!))) when = new Date(h.get('date')!);
  }
  readHash();
  let hashTimer = 0;
  const writeHash = () => {
    clearTimeout(hashTimer);
    hashTimer = window.setTimeout(() => {
      const h = `frame=${st.frame}&lon=${st.lon.toFixed(3)}&lat=${st.lat.toFixed(3)}&fov=${st.fov.toPrecision(4)}&expo=${st.expo.toFixed(2)}&mode=${st.mode}` + (Math.abs(when.getTime() - Date.now()) > 864e5 ? `&date=${when.toISOString().slice(0, 10)}` : '');
      lastHash = '#' + h;
      history.replaceState(null, '', lastHash);
    }, 300);
  };
  let lastHash = '';
  addEventListener('hashchange', () => {
    if (location.hash === lastHash) return;
    readHash();
    for (const t of tiers) moveStars(t);
    syncControls();
    request();
  });

  // camera basis in ICRS: forward, right (west), up (frame north)
  function basis() {
    const M = frameM();
    const lat = Math.max(-89.999, Math.min(89.999, st.lat));
    const f = dir(st.lon, lat);
    const r = norm(cross(f, [0, 0, 1]));
    const u = cross(r, f);
    return { f: mulT(M, f), r: mulT(M, r), u: mulT(M, u) };
  }
  const viewMat = (b: ReturnType<typeof basis>) => new Float32Array([b.r[0], b.u[0], b.f[0], b.r[1], b.u[1], b.f[1], b.r[2], b.u[2], b.f[2]]);

  // ------------------------------------------------------------------ grids and overlay geometry
  const gridBufs: Record<string, { buf: WebGLBuffer; n: number; vao: WebGLVertexArrayObject }> = {};
  function circles(M: number[][]) {
    const pts: number[] = [];
    const seg = (a: V3, b: V3) => pts.push(...mulT(M, a), ...mulT(M, b));
    for (let lat = -75; lat <= 75; lat += 15) for (let lon = 0; lon < 360; lon += 1) seg(dir(lon, lat), dir(lon + 1, lat));
    for (let lon = 0; lon < 360; lon += 15) for (let lat = -90; lat < 90; lat += 1) seg(dir(lon, lat), dir(lon, lat + 1));
    return new Float32Array(pts);
  }
  for (const [k, M] of [['gal', GAL], ['equ', IDENT]] as const) {
    const data = circles(M);
    const vao = gl.createVertexArray()!;
    gl.bindVertexArray(vao);
    const buf = gl.createBuffer()!;
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(P.line.p, 'aDir');
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    gridBufs[k] = { buf, n: data.length / 3, vao };
  }

  // ------------------------------------------------------------------ render targets
  let W = 0, H = 0, fbo: WebGLFramebuffer | null = null, hdr: WebGLTexture | null = null;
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

  // stereographic: s = 2 tan(theta / 2); the horizontal field of view spans the canvas width
  const sHalf = () => 2 * Math.tan((st.fov * D2R) / 4);
  const scale = (): [number, number] => [1 / sHalf(), W / H / sHalf()];
  const project = (v: V3): [number, number] | null => {
    if (v[2] < -0.3) return null;
    const [sx, sy] = scale(), k = 2 / (1 + v[2]);
    return [(v[0] * k * sx * 0.5 + 0.5) * canvas.clientWidth, (0.5 - v[1] * k * sy * 0.5) * canvas.clientHeight];
  };
  const camV = (b: ReturnType<typeof basis>, d: V3): V3 => [dot(b.r, d), dot(b.u, d), dot(b.f, d)];

  // ------------------------------------------------------------------ draw
  let pending = false;
  const request = () => { if (!pending) { pending = true; requestAnimationFrame(draw); } };
  const maxPt = (gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE) as Float32Array)[1];

  function draw() {
    pending = false;
    resize();
    const b = basis(), V = viewMat(b), sc = scale();
    const white = 10 ** st.expo;
    const eye = st.mode === 'eye';
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.viewport(0, 0, W, H);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    const common = (p: typeof P.star) => {
      gl.useProgram(p.p);
      gl.uniformMatrix3fv(p.u('uView'), false, V);
      gl.uniform2f(p.u('uScale'), sc[0], sc[1]);
      gl.uniform1i(p.u('uLut'), 1);
      gl.uniform3f(p.u('uLutRange'), C.bp_rp[0], C.bp_rp[C.bp_rp.length - 1], C.bp_rp.length);
      gl.uniform1f(p.u('uWhite'), white);
      gl.uniform1f(p.u('uEye'), eye ? 1 : 0);
      gl.uniform1f(p.u('uRodNorm'), rodNorm);
    };
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, lutTex);
    if (st.glow && glowTex) {
      common(P.glow);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, glowTex);
      gl.uniform1i(P.glow.u('uGlow'), 0);
      gl.disable(gl.BLEND);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE);
    common(P.star);
    const es = earthState(when);
    gl.uniform3f(P.star.u('uEarth'), ...es.pos);
    gl.uniform3f(P.star.u('uBeta'), ...es.beta);
    gl.uniform1f(P.star.u('uPx0'), (2 * sHalf()) / W);
    gl.uniform1f(P.star.u('uSigma'), (st.seeing / 2.3548) * (eye ? 60 : 1) * (D2R / 3600));   // FWHM: arcsec (camera) or arcmin (eye)
    gl.uniform1f(P.star.u('uFloor'), 2e-4);
    gl.uniform1f(P.star.u('uGlare'), eye ? 1 : 0);
    gl.uniform1f(P.star.u('uMaxPt'), maxPt);
    gl.uniform1f(P.star.u('uMoffat'), 2.5);
    // naked eye under a dark sky ~6.5; zoomed in, as if through optics of that magnification (to our G = 9 catalogue limit)
    gl.uniform1f(P.star.u('uMlim'), Math.min(6.5 + 5 * Math.log10(Math.max(1, 60 / st.fov)), 9.5));
    for (const t of tiers) { gl.bindVertexArray(t.vao); gl.drawArrays(gl.POINTS, 0, t.n); }
    gl.bindVertexArray(null);
    gl.disable(gl.BLEND);

    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, W, H);
    gl.useProgram(P.tone.p);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, hdr);
    gl.uniform1i(P.tone.u('uHdr'), 0);
    gl.uniformMatrix3fv(P.tone.u('uToRgb'), false, toRgb);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    if (st.grid) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.useProgram(P.line.p);
      gl.uniformMatrix3fv(P.line.u('uView'), false, V);
      gl.uniform2f(P.line.u('uScale'), sc[0], sc[1]);
      gl.uniform4f(P.line.u('uColor'), 0.45, 0.6, 1.0, 0.22);
      const g = gridBufs[st.frame];
      gl.bindVertexArray(g.vao);
      gl.drawArrays(gl.LINES, 0, g.n);
      gl.bindVertexArray(null);
      gl.disable(gl.BLEND);
    }
    overlay(b);
    readout(b);
    writeHash();
  }

  // ------------------------------------------------------------------ HTML overlay: our objects, named stars, directions
  const layer = $('.sv-labels');
  type Mark = { el: HTMLElement; d: V3; min: number; src?: [Stars, number] };
  const marks: Mark[] = [];
  const addMark = (d: V3, html: string, cls: string, min = 0, href = '') => {
    const el = document.createElement(href ? 'a' : 'span');
    el.className = 'sv-mark ' + cls;
    el.innerHTML = html;
    if (href) (el as HTMLAnchorElement).href = href;
    layer.appendChild(el);
    marks.push({ el, d, min });
  };
  for (const o of objects) addMark(dir(o.ra, o.dec), `<i></i>${esc(o.name)}`, 'obj', 0, o.link);
  for (const d of directions) addMark(mulT(GAL, dir(d.l, d.b)), `<i></i>${esc(d.name)}`, 'dirn', 0);
  function nameMarks() {
    // named stars come from the IAU WGSN list; label the brighter ones, more as you zoom
    for (const t of tiers) for (let i = 0; i < t.n; i++) {
      const key = t.flags[i] & 1 ? `HIP ${t.id[i]}` : String(t.id[i]);
      const nm = man.stars.names[key];
      if (nm && !marks.some((m) => m.el.dataset.k === key)) {
        const d: V3 = [t.dirs[3 * i], t.dirs[3 * i + 1], t.dirs[3 * i + 2]];
        addMark(d, esc(nm), 'star', t.g[i]);
        marks[marks.length - 1].el.dataset.k = key;
        marks[marks.length - 1].src = [t, i];
      }
    }
  }
  function overlay(b: ReturnType<typeof basis>) {
    const gmax = 1.5 + 4 * Math.log10(120 / Math.max(st.fov, 0.5));   // the limit for star names deepens with zoom
    for (const m of marks) {
      if (m.src) { const [t, i] = m.src; m.d = [t.dirs[3 * i], t.dirs[3 * i + 1], t.dirs[3 * i + 2]]; }
      const p = st.labels && (m.el.classList.contains('star') ? m.min < gmax : st.objs) ? project(camV(b, m.d)) : null;
      if (!p || p[0] < -50 || p[1] < -20 || p[0] > canvas.clientWidth + 50 || p[1] > canvas.clientHeight + 20) { m.el.style.display = 'none'; continue; }
      m.el.style.display = '';
      m.el.style.transform = `translate(${p[0].toFixed(1)}px, ${p[1].toFixed(1)}px)`;
    }
  }

  // ------------------------------------------------------------------ readout and picking
  const rd = $('.sv-readout');
  function readout(b: ReturnType<typeof basis>) {
    const [ra, dec] = lonlat(b.f);
    const [l, bb] = lonlat(mul(GAL, b.f));
    rd.textContent = `RA ${sexa(ra, true)}  Dec ${sexa(dec, false, 0)}  ·  l ${l.toFixed(2)}°  b ${bb >= 0 ? '+' : ''}${bb.toFixed(2)}°  ·  field ${st.fov < 2 ? (st.fov * 60).toFixed(1) + '′' : st.fov.toFixed(1) + '°'}`;
  }
  const info = $('.sv-info');
  function pick(x: number, y: number) {
    const b = basis();
    let best = -1, bt: Stars | null = null, bs = Infinity;
    for (const t of tiers) for (let i = 0; i < t.n; i++) {
      const v = camV(b, [t.dirs[3 * i], t.dirs[3 * i + 1], t.dirs[3 * i + 2]]);
      if (v[2] < 0.2) continue;
      const p = project(v);
      if (!p) continue;
      const d2 = (p[0] - x) ** 2 + (p[1] - y) ** 2;
      const score = d2 / 100 + 0.5 * t.g[i];                       // nearest, favouring the brighter
      if (d2 < 400 && score < bs) { bs = score; best = i; bt = t; }
    }
    if (!bt) { info.hidden = true; return; }
    showStar(bt, best);
  }
  function showStar(t: Stars, i: number) {
    const hipOnly = t.flags[i] & 1;
    const key = hipOnly ? `HIP ${t.id[i]}` : String(t.id[i]);
    const name = man.stars.names[key];
    const ident = hipOnly ? `HIP ${t.id[i]}` : `Gaia ${man.stars.release.replace('gaiadr', 'DR')} ${t.id[i]}`;
    const simbad = 'https://simbad.cds.unistra.fr/simbad/sim-id?Ident=' + encodeURIComponent(hipOnly ? `HIP ${t.id[i]}` : `Gaia DR3 ${t.id[i]}`);
    const plx = t.plx[i], ep = t.eplx[i];
    const dist = plx > 0 && plx / ep > 5 ? `${(1000 / plx).toPrecision(3)} pc (${((1000 / plx) * 3.2616).toPrecision(3)} ly)` : 'parallax too uncertain for a distance';
    const E = 10 ** (lutAt(C.a, t.c[i]) - 0.4 * t.g[i]);
    const notes = [t.flags[i] & 1 && 'astrometry from Hipparcos', t.flags[i] & 4 && 'G converted from Hipparcos V', t.flags[i] & 2 && 'colour from Hipparcos B−V', t.flags[i] & 8 && 'no colour measured'].filter(Boolean);
    const [ra, dec] = lonlat([t.dirs[3 * i], t.dirs[3 * i + 1], t.dirs[3 * i + 2]]);
    info.innerHTML = `<b>${esc(name ?? ident)}</b>${name ? `<br><span class="mono">${ident}</span>` : ''}
      <table><tr><td>position (date)</td><td class="mono">${sexa(ra, true, 2)} ${sexa(dec, false, 1)}</td></tr>
      <tr><td>G, BP−RP</td><td>${t.g[i].toFixed(2)}, ${t.c[i].toFixed(2)}</td></tr>
      <tr><td>parallax</td><td>${plx ? `${plx.toFixed(2)} ± ${ep.toFixed(2)} mas` : '—'}</td></tr>
      <tr><td>distance</td><td>${dist}</td></tr>
      <tr><td>proper motion</td><td>${t.pmra[i].toFixed(1)}, ${t.pmdec[i].toFixed(1)} mas/yr</td></tr>
      <tr><td>light at Earth</td><td>${E.toExponential(2)} lux</td></tr></table>
      ${notes.length ? `<div class="small">${notes.join('; ')}</div>` : ''}
      <a href="${simbad}" target="_blank" rel="noopener">SIMBAD</a>`;
    info.hidden = false;
  }

  // ------------------------------------------------------------------ interaction
  const pointers = new Map<number, { x: number; y: number }>();
  let moved = 0, pinch0 = 0, fov0 = 0;
  const degPerPx = () => (st.fov / canvas.clientWidth);
  canvas.addEventListener('pointerdown', (e) => { canvas.setPointerCapture(e.pointerId); pointers.set(e.pointerId, { x: e.clientX, y: e.clientY }); moved = 0;
    if (pointers.size === 2) { const [a, b] = [...pointers.values()]; pinch0 = Math.hypot(a.x - b.x, a.y - b.y); fov0 = st.fov; } });
  canvas.addEventListener('pointermove', (e) => {
    const p = pointers.get(e.pointerId);
    if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      st.fov = clampFov((fov0 * pinch0) / Math.max(Math.hypot(a.x - b.x, a.y - b.y), 1));
    } else {
      moved += Math.abs(dx) + Math.abs(dy);
      const k = degPerPx();
      st.lon = (st.lon + (dx * k) / Math.max(Math.cos(st.lat * D2R), 0.05) + 360) % 360;   // grab-and-drag: east is left
      st.lat = Math.max(-90, Math.min(90, st.lat + dy * k));
    }
    request();
  });
  const up = (e: PointerEvent) => {
    if (pointers.size === 1 && moved < 5) { const r = canvas.getBoundingClientRect(); pick(e.clientX - r.left, e.clientY - r.top); }
    pointers.delete(e.pointerId);
  };
  canvas.addEventListener('pointerup', up);
  canvas.addEventListener('pointercancel', (e) => pointers.delete(e.pointerId));
  const clampFov = (f: number) => Math.max(0.05, Math.min(200, f));
  canvas.addEventListener('wheel', (e) => { e.preventDefault(); st.fov = clampFov(st.fov * Math.exp(e.deltaY * 0.0012)); request(); }, { passive: false });
  root.addEventListener('keydown', (e) => {
    const k = degPerPx() * 40;
    const acts: Record<string, () => void> = {
      ArrowLeft: () => (st.lon = (st.lon + k + 360) % 360), ArrowRight: () => (st.lon = (st.lon - k + 360) % 360),
      ArrowUp: () => (st.lat = Math.min(90, st.lat + k)), ArrowDown: () => (st.lat = Math.max(-90, st.lat - k)),
      '+': () => (st.fov = clampFov(st.fov / 1.25)), '=': () => (st.fov = clampFov(st.fov / 1.25)), '-': () => (st.fov = clampFov(st.fov * 1.25)),
    };
    if (acts[e.key]) { e.preventDefault(); acts[e.key](); request(); }
  });
  new ResizeObserver(request).observe(canvas);

  // fly to a direction (ICRS unit vector), zooming out and in on the way
  function flyTo(d: V3, fov: number) {
    const M = frameM();
    const [lon1, lat1] = lonlat(mul(M, d));
    if (prefersReduced) { st.lon = lon1; st.lat = lat1; st.fov = fov; request(); return; }
    const lon0 = st.lon, lat0 = st.lat, f0 = st.fov;
    const dl = ((lon1 - lon0 + 540) % 360) - 180;
    const sep = Math.acos(Math.max(-1, Math.min(1, dot(dir(lon0, lat0), dir(lon1, lat1))))) / D2R;
    const peak = Math.max(f0, fov, Math.min(sep * 1.5, 120));
    const t0 = performance.now(), T = 900 + 600 * Math.min(sep / 90, 1);
    const step = (now: number) => {
      const u = Math.min((now - t0) / T, 1), e = u < 0.5 ? 2 * u * u : 1 - (-2 * u + 2) ** 2 / 2;
      st.lon = (lon0 + dl * e + 360) % 360; st.lat = lat0 + (lat1 - lat0) * e;
      const z = Math.sin(Math.PI * u);
      st.fov = Math.exp(Math.log(f0) * (1 - u) + Math.log(fov) * u + z * (Math.log(peak) - Math.max(Math.log(f0), Math.log(fov))));
      draw();
      if (u < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  // ------------------------------------------------------------------ controls
  const ctl = (name: string) => root.querySelector(`[name="${name}"]`) as HTMLInputElement;
  const bind = (name: string, fn: (el: HTMLInputElement) => void) => { const el = ctl(name); el.addEventListener('input', () => { fn(el); request(); }); return el; };
  const syncControls = () => {
    ctl('expo').value = String(st.expo);
    for (const r of root.querySelectorAll<HTMLInputElement>('[name="mode"]')) r.checked = r.value === st.mode;
    for (const r of root.querySelectorAll<HTMLInputElement>('[name="frame"]')) r.checked = r.value === st.frame;
    ctl('date').value = when.toISOString().slice(0, 10);
  };
  ctl('expo').value = String(st.expo);
  bind('expo', (el) => (st.expo = +el.value));
  for (const r of root.querySelectorAll<HTMLInputElement>('[name="mode"]')) {
    r.checked = r.value === st.mode;
    r.addEventListener('change', () => { st.mode = r.value as 'camera' | 'eye'; st.expo = st.mode === 'eye' ? -2.2 : -2.5; ctl('expo').value = String(st.expo); request(); });
  }
  for (const r of root.querySelectorAll<HTMLInputElement>('[name="frame"]')) {
    r.checked = r.value === st.frame;
    r.addEventListener('change', () => {
      const f = basis().f;
      st.frame = r.value as 'gal' | 'equ';
      [st.lon, st.lat] = lonlat(mul(frameM(), f));
      request();
    });
  }
  for (const k of ['grid', 'glow', 'objs', 'labels'] as const) { ctl(k).checked = st[k]; bind(k, (el) => (st[k] = el.checked)); }
  const dateEl = ctl('date');
  dateEl.value = when.toISOString().slice(0, 10);
  dateEl.addEventListener('change', () => {
    if (isNaN(Date.parse(dateEl.value))) return;
    when = new Date(dateEl.value + 'T00:00:00Z');
    for (const t of tiers) moveStars(t);
    request();
  });
  const goto = ctl('goto');
  const targets = new Map<string, () => void>();
  for (const o of objects) targets.set(o.name, () => flyTo(dir(o.ra, o.dec), 8));
  for (const d of directions) targets.set(d.name, () => flyTo(mulT(GAL, dir(d.l, d.b)), 30));
  targets.set('Galactic centre', () => flyTo(mulT(GAL, dir(0, 0)), 60));
  const dl = $('.sv-targets');
  const refreshTargets = () => { dl.innerHTML = [...targets.keys()].map((k) => `<option value="${k.replace(/"/g, '&quot;')}">`).join(''); };
  goto.addEventListener('change', () => { const f = targets.get(goto.value); if (f) { f(); goto.blur(); } });
  $('.sv-full').addEventListener('click', () => { if (document.fullscreenElement) document.exitFullscreen(); else root.requestFullscreen?.(); });

  // ------------------------------------------------------------------ go
  try {
    await Promise.all([loadGlow(), loadTier(man.stars.files[0])]);
    status.textContent = '';
    request();
    for (const f of man.stars.files.slice(1)) { await loadTier(f); request(); }
    nameMarks();
    for (const t of tiers) for (let i = 0; i < t.n; i++) {
      const key = t.flags[i] & 1 ? `HIP ${t.id[i]}` : String(t.id[i]);
      const nm = man.stars.names[key];
      if (nm) { const tt = t, ii = i; targets.set(nm, () => { flyTo([tt.dirs[3 * ii], tt.dirs[3 * ii + 1], tt.dirs[3 * ii + 2]], 6); showStar(tt, ii); }); }
    }
    refreshTargets();
    request();
  } catch (e) {
    status.textContent = 'Could not load the sky data: ' + (e as Error).message;
  }
}
