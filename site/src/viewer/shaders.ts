// GLSL for the sky viewer. The HDR buffer holds light as CIE XYZ in units of the display white luminance (uniform
// uWhite, cd m-2), so half floats keep their full range. In camera mode that is the physical light; in eye mode each
// source has already been through perceive() (rods or cones), the only non-physical step besides the tone curve.
// The projection is stereographic (conformal: stars stay round at any field of view); camera space is
// x right (west), y up (north of the frame), z forward.

export const COMMON = `#version 300 es
precision highp float;
precision highp sampler2D;
uniform mat3 uView;      // world (ICRS) -> camera
uniform vec2 uScale;     // stereographic s -> NDC
uniform sampler2D uLut;  // colour table: r = x, g = y, b = log10(E_lux) + 0.4 G, a = log10(scotopic / photopic)
uniform vec3 uLutRange;  // BP-RP of first and last entries, entry count
vec4 lut(float c) {
  float t = clamp((c - uLutRange.x) / (uLutRange.y - uLutRange.x), 0.0, 1.0);
  return texture(uLut, vec2((0.5 + t * (uLutRange.z - 1.0)) / uLutRange.z, 0.5));
}
// light of luminance-like quantity e with chromaticity (x, y) and scotopic ratio 10^sc
vec4 light(vec4 L, float e) { return e * vec4(L.r / L.g, 1.0, (1.0 - L.r - L.g) / L.g, pow(10.0, L.a)); }
// Eye mode, decided per light source: cones respond above ~1e-2 cd m-2 and own vision above ~3 cd m-2; below,
// rods see a colourless, slightly blue world. A star you look at lands on the cone-only fovea, so stars use their
// peak luminance; the diffuse Milky Way uses its own. lumAbs in cd m-2; rodNorm makes rods and cones agree on white.
uniform float uEye, uRodNorm;
vec3 perceive(vec4 l, float lumAbs) {
  if (uEye < 0.5) return l.rgb;
  float w = smoothstep(-2.0, 0.5, log(max(lumAbs, 1e-12)) / 2.302585);
  return mix(vec3(0.94, 1.0, 1.24) * l.a / uRodNorm, l.rgb, w);
}
`;

export const STAR_VS = COMMON + `
in vec3 aDir;            // ICRS unit vector at the display date (proper motion applied on the CPU)
in vec2 aPhot;           // G, BP-RP
in float aPlx;           // parallax, radians
uniform vec3 uEarth;     // Earth - Sun, au (annual parallax)
uniform vec3 uBeta;      // observer velocity / c (annual aberration)
uniform float uPx0;      // radians per pixel at the view centre
uniform float uSigma;    // instrument PSF sigma, radians
uniform float uWhite;    // display white, cd m-2
uniform float uFloor;    // faintest luminance worth a fragment, in white units
uniform float uGlare;    // 1 = eye mode: Gaussian core + CIE disability glare, and a detection limit
uniform float uMoffat;   // camera mode: Moffat beta (the standard empirical stellar PSF; its wings make bright stars big)
uniform float uMlim;     // eye mode: faintest V seen (Gaussian roll-off over +-0.3 mag)
uniform float uMaxPt;
out vec4 vLight;         // perceived XYZ times illuminance in lux / uWhite (a unused)
out float vSig, vPx, vSize;

vec3 aberrate(vec3 d) {
  float b = length(uBeta);
  if (b < 1e-12) return d;
  vec3 n = uBeta / b;
  float g = 1.0 / sqrt(1.0 - b * b), dn = dot(d, n);
  return normalize((d + ((g - 1.0) * dn + g * b) * n) / (g * (1.0 + b * dn)));
}

void main() {
  vec3 d = aberrate(normalize(aDir - aPlx * uEarth));
  vec3 v = uView * d;
  vSize = 0.0;
  if (v.z < -0.3) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; return; }
  gl_Position = vec4(2.0 * v.xy / (1.0 + v.z) * uScale, 0.0, 1.0);
  float px = uPx0 * 0.5 * (1.0 + v.z);                 // stereographic scale off-axis
  vec4 L = lut(aPhot.y);
  float lux = pow(10.0, L.b - 0.4 * aPhot.x);
  if (uGlare > 0.5) lux *= clamp((uMlim + 0.3 + 2.5 * log(lux / 2.54e-6) / 2.302585) / 0.6, 0.0, 1.0);  // V = 0 is 2.54e-6 lux
  float E = lux / uWhite;                              // illuminance in white units
  float sig = sqrt(uSigma * uSigma + 0.36 * px * px);  // PSF convolved with the pixel
  float r;
  if (uGlare > 0.5) {
    float peak = E / (6.2831853 * sig * sig);
    r = peak > uFloor ? sig * sqrt(2.0 * log(peak / uFloor)) : 0.0;
    if (E > 0.0) r = max(r, radians(min(sqrt(10.0 * E / uFloor), 12.0)));
  } else {
    // Moffat: I(t) = (b - 1) / (pi a^2) (1 + t^2 / a^2)^-b, with the same FWHM as the Gaussian
    float a = 2.3548 * sig / (2.0 * sqrt(pow(2.0, 1.0 / uMoffat) - 1.0));
    float peak = E * (uMoffat - 1.0) / (3.1415927 * a * a);
    r = peak > uFloor ? a * sqrt(pow(peak / uFloor, 1.0 / uMoffat) - 1.0) : 0.0;
    sig = a;                                           // the fragment shader gets alpha in camera mode
  }
  if (r == 0.0) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; return; }
  vSize = clamp(2.0 * r / px + 1.0, 1.0, uMaxPt);
  gl_PointSize = vSize;
  vec4 l = light(L, E);
  vLight = vec4(perceive(l, uWhite * E / (6.2831853 * sig * sig)), 0.0);
  vSig = sig; vPx = px;
}`;

export const STAR_FS = `#version 300 es
precision highp float;
in vec4 vLight;
in float vSig, vPx, vSize;
uniform float uGlare, uMoffat;
out vec4 o;
void main() {
  vec2 q = (gl_PointCoord - 0.5) * vSize;
  float rr = length(q) / (0.5 * vSize);
  if (rr > 1.0) discard;
  float th = length(q) * vPx;                                          // radians from the star
  float psf = uGlare > 0.5 ? exp(-0.5 * th * th / (vSig * vSig)) / (6.2831853 * vSig * vSig)        // per steradian
                            : (uMoffat - 1.0) / (3.1415927 * vSig * vSig) * pow(1.0 + th * th / (vSig * vSig), -uMoffat);
  // Stiles-Holladay / CIE disability glare: L_veil = 10 E / theta_deg^2 (cd m-2 per lux), softened inside 2'
  float td = degrees(th);
  float glare = uGlare * 10.0 / (td * td + 0.0011);
  o = min(vLight * (psf + glare) * smoothstep(1.0, 0.75, rr), vec4(6.0e4));
}`;

export const QUAD_VS = `#version 300 es
out vec2 vNdc;
void main() {
  vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2) * 2.0 - 1.0;   // full-screen triangle
  vNdc = p;
  gl_Position = vec4(p, 0.0, 1.0);
}`;

export const GLOW_FS = COMMON + `
in vec2 vNdc;
uniform sampler2D uGlow;   // RG32F equirectangular: r = log10 L (cd m-2), g = BP-RP
uniform float uWhite;
out vec4 o;
vec2 fetch(ivec2 p, ivec2 n) { return texelFetch(uGlow, ivec2((p.x % n.x + n.x) % n.x, clamp(p.y, 0, n.y - 1)), 0).rg; }
void main() {
  vec2 s = vNdc / uScale;
  float r2 = dot(s, s);
  vec3 v = vec3(4.0 * s, 4.0 - r2) / (4.0 + r2);      // inverse stereographic
  vec3 d = transpose(uView) * v;
  ivec2 n = textureSize(uGlow, 0);
  float ra = atan(d.y, d.x) / 6.2831853;
  vec2 uv = vec2(fract(ra) * float(n.x) - 0.5, (0.5 - asin(clamp(d.z, -1.0, 1.0)) / 3.1415927) * float(n.y) - 0.5);
  ivec2 i = ivec2(floor(uv));
  vec2 f = uv - vec2(i);
  vec2 g = mix(mix(fetch(i, n), fetch(i + ivec2(1, 0), n), f.x), mix(fetch(i + ivec2(0, 1), n), fetch(i + ivec2(1, 1), n), f.x), f.y);
  vec4 l = light(lut(g.y), pow(10.0, g.x) / uWhite);
  o = vec4(perceive(l, l.y * uWhite), 0.0);
}`;

export const TONE_FS = `#version 300 es
precision highp float;
in vec2 vNdc;
uniform sampler2D uHdr;
uniform mat3 uToRgb;     // XYZ -> linear sRGB, with the chromatic adaptation to the chosen white
out vec4 o;
float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
void main() {
  vec4 h = texture(uHdr, vNdc * 0.5 + 0.5);
  vec3 xyz = max(h.rgb, 0.0);
  vec3 c = uToRgb * xyz;
  float l = max(dot(c, vec3(0.2126, 0.7152, 0.0722)), 1e-9);
  float m = l * (1.0 + l / 64.0) / (1.0 + l);          // extended Reinhard on luminance, white point 8
  c *= m / l;
  float mx = max(c.r, max(c.g, c.b));
  if (mx > 1.0) c = mix(c / mx, vec3(1.0), 0.25 * clamp(mx - 1.0, 0.0, 1.0));   // over-range: keep the hue, a little bleach
  c = clamp(c, 0.0, 1.0);
  c = mix(12.92 * c, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
  o = vec4(c + (hash(gl_FragCoord.xy) - 0.5) / 255.0, 1.0);
}`;

export const LINE_VS = `#version 300 es
precision highp float;
in vec3 aDir;
uniform mat3 uView;
uniform vec2 uScale;
out float vZ;
void main() {
  vec3 v = uView * aDir;
  vZ = v.z;
  gl_Position = vec4(2.0 * v.xy / (1.0 + max(v.z, -0.95)) * uScale, 0.0, 1.0);
}`;

export const LINE_FS = `#version 300 es
precision highp float;
in float vZ;
uniform vec4 uColor;
out vec4 o;
void main() { if (vZ < -0.4) discard; o = uColor; }`;
