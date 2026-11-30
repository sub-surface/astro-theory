// GLSL for the sky engine's 3D layers. Same light model as shaders.ts (the /sky/ calibration: HDR buffer holds CIE
// XYZ in display-white units; camera mode = Moffat PSF, eye mode = Gaussian core + disability glare + rods), and the
// same stereographic projection, which depends only on direction, so near and far, points and lines all agree.
// Camera space: x right, y up, z forward. Galactic Cartesian parsecs in the world.
import { COMMON } from './shaders';

const ABERRATE = `
uniform vec3 uBeta;      // observer velocity / c: annual aberration when standing on Earth, zero elsewhere
vec3 aberrate(vec3 d) {
  float b = length(uBeta);
  if (b < 1e-12) return d;
  vec3 n = uBeta / b;
  float g = 1.0 / sqrt(1.0 - b * b), dn = dot(d, n);
  return normalize((d + ((g - 1.0) * dn + g * b) * n) / (g * (1.0 + b * dn)));
}`;

export const STAR3D_VS = COMMON + ABERRATE + `
in vec3 aPos;            // int16 steps (catalogue epoch); or camera-relative pc for the dynamic layer (uStep = 1, uCam = 0)
in vec3 aVel;            // int16 velocity steps
in vec2 aPhot;           // M_G, BP-RP
in float aRel;           // relative distance error (16-84 %), for the smear
uniform float uStep;     // pc per position step
uniform vec3 uCamHi, uCamLo;   // camera position in step units, split so the subtraction is exact
uniform float uVel;      // pc per velocity step times the years since the catalogue epoch
uniform float uPx0, uSigma, uWhite, uFloor, uMoffat, uMaxPt, uMap, uSmear, uGlare, uMlim;
uniform int uSkip;       // a star drawn as a disc instead (index), or -1
out vec4 vLight;
out float vSig, vPx, vSize;
void cull() { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; vSize = 0.0; }
void main() {
  vec3 q = aPos;
  if (uSmear > 0.5) q *= 1.0 + (float(gl_VertexID % 2) * 2.0 - 1.0) * aRel;   // line-of-sight 16-84 % ends
  vec3 rel = ((q - uCamHi) - uCamLo) * uStep + aVel * uVel;
  float d = length(rel);
  if (d < 1e-13 || (uSmear < 0.5 && gl_VertexID == uSkip)) { cull(); return; }
  vec3 v = uView * aberrate(rel / d);
  if (v.z < -0.3) { cull(); return; }
  gl_Position = vec4(2.0 * v.xy / (1.0 + v.z) * uScale, 0.0, 1.0);
  float px = uPx0 * 0.5 * (1.0 + v.z);                 // stereographic scale off-axis
  vec4 L = lut(aPhot.y);
  float m = aPhot.x + 5.0 * log(d) / 2.302585 - 5.0;  // apparent G from here (no dust)
  float lux = pow(10.0, L.b - 0.4 * m);
  if (uGlare > 0.5) lux *= clamp((uMlim + 0.3 + 2.5 * log(lux / 2.54e-6) / 2.302585) / 0.6, 0.0, 1.0);
  float E = lux / uWhite;
  if (uSmear > 0.5) {                                  // the smear: faint coloured lines, no PSF
    vLight = vec4(L.r / L.g, 1.0, (1.0 - L.r - L.g) / L.g, 0.0) * 0.06;
    vSig = 1.0; vPx = 1.0; vSize = 1.0; gl_PointSize = 1.0; return;
  }
  float sig = sqrt(uSigma * uSigma + 0.36 * px * px);
  float r;
  if (uGlare > 0.5) {
    if (uMap > 0.5) E = max(E, uFloor * 40.0 * 6.2831853 * sig * sig);
    float peak = E / (6.2831853 * sig * sig);
    r = peak > uFloor ? sig * sqrt(2.0 * log(peak / uFloor)) : 0.0;
    if (E > 0.0) r = max(r, radians(min(sqrt(10.0 * E / uFloor), 12.0)));
  } else {
    float a = 2.3548 * sig / (2.0 * sqrt(pow(2.0, 1.0 / uMoffat) - 1.0));
    float k = (uMoffat - 1.0) / (3.1415927 * a * a);
    if (uMap > 0.5) E = max(E, uFloor * 6.0 / k);     // map mode: every catalogued star at least a faint dot
    float peak = E * k;
    r = peak > uFloor ? a * sqrt(pow(peak / uFloor, 1.0 / uMoffat) - 1.0) : 0.0;
    sig = a;
  }
  if (r == 0.0) { cull(); return; }
  vSize = clamp(2.0 * r / px + 1.0, 1.0, uMaxPt);
  gl_PointSize = vSize;
  vLight = vec4(perceive(light(L, E), uWhite * E / (6.2831853 * sig * sig)), 0.0);
  vSig = sig; vPx = px;
}`;

export const SMEAR_FS = `#version 300 es
precision highp float;
in vec4 vLight;
out vec4 o;
void main() { o = vLight; }`;

// overlay lines and dots: camera-relative positions computed on the CPU in double precision (or unit directions
// for things at infinity: the projection only needs the direction)
export const LINE3D_VS = `#version 300 es
precision highp float;
in vec3 aRel;
uniform mat3 uView;
uniform vec2 uScale;
uniform float uPt;
out float vZ;
void main() {
  vec3 v = uView * aRel;
  float l = length(v);
  vec3 n = l > 0.0 ? v / l : vec3(0.0, 0.0, -1.0);
  vZ = n.z;
  gl_Position = vec4(2.0 * n.xy / (1.0 + max(n.z, -0.95)) * uScale, 0.0, 1.0);
  gl_PointSize = uPt;
}`;
export const LINE3D_FS = `#version 300 es
precision highp float;
in float vZ;
uniform vec4 uColor;
out vec4 o;
void main() { if (vZ < -0.4) discard; o = uColor; }`;
export const DOT3D_FS = `#version 300 es
precision highp float;
in float vZ;
uniform vec4 uColor;
out vec4 o;
void main() { vec2 q = gl_PointCoord - 0.5; if (vZ < -0.2 || dot(q, q) > 0.25) discard; o = uColor * smoothstep(0.25, 0.12, dot(q, q)); }`;

// Resolved bodies (the Sun, planets, star discs with a catalogued radius) as screen-space quads. Stereographic
// projection maps circles on the sky to circles, so the disc stays round at any field of view.
export const BODY_VS = `#version 300 es
precision highp float;
uniform mat3 uView;
uniform vec2 uScale;
uniform vec3 uCen;       // body centre, camera-relative pc
uniform float uRad;      // pc
out vec2 vQ;
out vec3 vN0, vEx, vEy;
void main() {
  vec2 c = vec2((gl_VertexID & 1) * 2 - 1, (gl_VertexID >> 1) * 2 - 1) * 1.08;
  vec3 v = uView * uCen;
  float d = length(v);
  vec3 n0 = v / d;
  float th = asin(clamp(uRad / d, 0.0, 1.0));
  // the disc's edge, projected: centre and radius of the image circle along the radial direction
  vec3 ex = normalize(abs(n0.y) < 0.99 ? cross(vec3(0.0, 1.0, 0.0), n0) : cross(n0, vec3(1.0, 0.0, 0.0)));
  vec3 ey = cross(n0, ex);
  vec3 a = n0 * cos(th) + ex * sin(th), b = n0 * cos(th) - ex * sin(th);
  vec3 a2 = n0 * cos(th) + ey * sin(th), b2 = n0 * cos(th) - ey * sin(th);
  vec2 pa = 2.0 * a.xy / (1.0 + a.z), pb = 2.0 * b.xy / (1.0 + b.z), pa2 = 2.0 * a2.xy / (1.0 + a2.z), pb2 = 2.0 * b2.xy / (1.0 + b2.z);
  vec2 cen = 0.25 * (pa + pb + pa2 + pb2);
  vec2 ax = 0.5 * (pa - pb), ay = 0.5 * (pa2 - pb2);
  if (n0.z < -0.2) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
  gl_Position = vec4((cen + c.x * ax + c.y * ay) * uScale, 0.0, 1.0);
  vQ = c; vN0 = n0; vEx = ex; vEy = ey;
}`;
export const BODY_FS = `#version 300 es
precision highp float;
in vec2 vQ;
in vec3 vN0, vEx, vEy;
uniform vec3 uLum;       // XYZ surface luminance, display-white units (full illumination / disc centre)
uniform vec3 uLight;     // camera-space direction from the body to the light source (planets)
uniform float uKind;     // 0 star (limb-darkened, u = 0.6), 1 planet (Lambert)
out vec4 o;
void main() {
  float r2 = dot(vQ, vQ);
  if (r2 > 1.0) discard;
  float mu = sqrt(1.0 - r2);
  float edge = smoothstep(1.0, 0.97, sqrt(r2));
  float s;
  if (uKind < 0.5) s = (1.0 - 0.6 * (1.0 - mu)) / (1.0 - 0.2);
  else {
    vec3 n = vQ.x * vEx + vQ.y * vEy - mu * vN0;      // outward normal of the visible hemisphere
    s = max(dot(n, uLight), 0.0);
  }
  o = vec4(min(uLum * s * edge, vec3(6.0e4)), edge);   // alpha: the disc hides what is behind it; half-float headroom
}`;
