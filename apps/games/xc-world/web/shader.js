// shader.js -- WebGL2 (GLSL ES 3.00) sphere-tracing program for xc-world shape trees.
//
// The operator tree arrives as two RGBA32F data textures instead of uniforms so the editor
// can edit any node live without recompiling:
//   u_progTex, width 4: row i*4+0 = (opcode, value, dep0, dep1)   [deps are -1 for leaves]
//                       row i*4+1 = (center.x, center.y, center.z, params[0])
//                       row i*4+2 = (params[1..4])
//                       row i*4+3 = (params[5..7], 0)
// Coordinates are pre-scaled by the JS uploader so sea level == 1.0 exactly; this keeps
// fp32 precision at O(1) magnitudes instead of ~6.4e6 metres (documented in README).
//
// Operator formulas mirror xcw_sdf.py / sdfops.h literally -- including mix(v1,v2,h) =
// h*v1+(1-h)*v2 and the SUBTRACT/DIFFERENCE asymmetry. FP32 here vs FP64 server truth:
// parity of evaluation is pinned in fp64 by tests; shader drift beyond ~1e-5 relative is
// acceptable for preview but games should march the .xcg tree on CPU/GPU-fp64 where it matters.
(function (global) {
  "use strict";

  const VERT = `#version 300 es
precision highp float;
// fullscreen triangle from gl_VertexID -- no attribute buffers needed
void main() {
  vec2 p = vec2((gl_VertexID == 2) ? 3.0 : -1.0,
                (gl_VertexID == 1) ? 3.0 : -1.0);
  gl_Position = vec4(p, 0.0, 1.0);
}
`;

  const FRAG = `#version 300 es
precision highp float;
precision highp sampler2D;
precision highp int;

uniform vec2  u_res;
uniform vec3  u_camPos;      // normalized units (sea radius == 1)
uniform mat3  u_camBasis;    // columns: right, up, forward
uniform float u_fovTan;
uniform sampler2D u_progTex;
uniform int   u_nodeCount;
uniform int   u_steps;
uniform vec3  u_sunDir;
uniform float u_relief;      // relief / sea radius (normalized)
uniform float u_showWater;   // 0/1

out vec4 fragColor;

const float PI = 3.14159265358979;
const float SMOOTH_FLOOR = 1e-2;

// common/sdfops.h mix -- reversed relative to GLSL's builtin!
float xcmix(float v1, float v2, float h) { return h * v1 + (1.0 - h) * v2; }

vec4 nodeRow(int i, int r) { return texelFetch(u_progTex, ivec2(r, i * 4), 0); }

float leafDist(int op, vec3 q, float val, vec4 p1, vec4 p2, vec4 p3) {
  if (op == 60) {            // SPHERE2: value = radius
    return length(q) - val;
  } else if (op == 70) {     // ELLIPSOID3: params[0..2] radii
    vec3 r = vec3(p1.x, p1.y, p1.z);
    float k0 = length(q / r);
    float k1 = length(q / (r * r));
    return k0 * (k0 - 1.0) / max(k1, 1e-9);
  } else if (op == 65) {     // CAPSULE4: a=origin(local), b=params[0..2], r=value
    vec3 b = p1.xyz;
    float h = clamp(dot(q, b) / max(dot(b, b), 1e-9), 0.0, 1.0);
    return length(q - b * h) - val;
  } else if (op == 95) {     // TORUS3: axis=params[0..2], major=params[3], minor=value
    vec3 ax = normalize(p1.xyz);
    vec3 helper = abs(ax.x) < 0.9 ? vec3(1,0,0) : vec3(0,1,0);
    vec3 u = normalize(cross(ax, helper));
    vec3 v = cross(ax, u);
    float qu = dot(q, u), qv = dot(q, v), qa = dot(q, ax);
    return length(vec2(length(vec2(qu, qv)) - p1.w, qa)) - val;
  } else if (op == 50) {     // CUBOID2: half extents params[0..2]
    vec3 b = abs(p1.xyz);
    vec3 qq = abs(q) - b;
    return length(max(qq, 0.0)) + min(max(qq.x, max(qq.y, qq.z)), 0.0);
  } else if (op == 28) {     // PLANE3: normal=params[0..2], h=value
    vec3 n = p1.xyz;
    float nn = length(n);
    if (nn > 0.0) n /= nn;
    return dot(q, n) + val;
  }
  return 1e9;                // unknown primitive: push to infinity (validator flags it)
}

float mapTree(vec3 p) {
  float d[512];
  for (int i = 0; i < u_nodeCount && i < 512; i++) {
    vec4 a = nodeRow(i, 0);
    int op = int(a.x + 0.5);
    float val = a.y;
    if (op < 128) {                       // primitive leaf
      vec3 c = nodeRow(i, 1).xyz;
      d[i] = leafDist(op, p - c, val, nodeRow(i, 1), nodeRow(i, 2), nodeRow(i, 3));
    } else if (a.w < -0.5) {              // unary / no-op (dep lives in .z; .w == -1)
      float s = d[int(a.z + 0.5)];
      if (op == 130) d[i] = -s;           // INVERT
      else if (op == 132) d[i] = abs(s) - val;
      else if (op == 135) d[i] = s + val;
      else if (op == 134) d[i] = s - val;
      else d[i] = s;                      // NO_OP / stubs pass through
    } else {                              // binary
      float x = d[int(a.z + 0.5)];
      float y = d[int(a.w + 0.5)];
      float k = val;
      if (op == 160) d[i] = min(x, y);
      else if (op == 161) {               // SMOOTH_UNION (stable logaddexp form)
        float kk = max(k, SMOOTH_FLOOR);
        float na = -x / kk, nb = -y / kk;
        float m = max(na, nb);
        d[i] = -(m + log(exp(na - m) + exp(nb - m))) * kk;
      } else if (op == 162) d[i] = max(-x, y);          // SUBTRACT: "y minus x"
      else if (op == 163) {               // SMOOTH_SUBTRACT (quirky; see README)
        float kk = max(k, SMOOTH_FLOOR);
        float h = clamp(0.5 - 0.5 * (y + x) * kk, 0.0, 1.0);
        d[i] = xcmix(y, -x, h) + h * (1.0 - h) / kk;
      } else if (op == 164) d[i] = max(x, -y);          // DIFFERENCE: "x minus y"
      else if (op == 165) {               // SMOOTH_DIFFERENCE
        float kk = max(k, SMOOTH_FLOOR);
        float h = clamp(0.5 - 0.5 * (y + x) * kk, 0.0, 1.0);
        d[i] = xcmix(-y, x, h) + h * (1.0 - h) / kk;
      } else if (op == 166) d[i] = max(x, y);
      else if (op == 167) {               // SMOOTH_INTERSECT
        float kk = max(k, SMOOTH_FLOOR);
        float h = clamp(0.5 - 0.5 * (y - x) * kk, 0.0, 1.0);
        d[i] = xcmix(y, x, h) + h * (1.0 - h) / kk;
      } else if (op == 170) d[i] = max(min(x, y), -max(x, y));
      else if (op == 172) d[i] = xcmix(x, y, k);
      else d[i] = x;
    }
  }
  return d[u_nodeCount - 1];
}

float hash01(vec3 v) {
  return fract(sin(dot(v, vec3(12.9898, 78.233, 43.758))) * 43758.5453);
}

void main() {
  vec2 uv = (2.0 * gl_FragCoord.xy - u_res) / u_res.y;
  vec3 rd = normalize(u_camBasis * vec3(uv.x, uv.y, 1.0 / u_fovTan));
  vec3 ro = u_camPos;

  // analytic water sphere at sea level (normalized radius 1)
  float b = dot(ro, rd);
  float cc = dot(ro, ro) - 1.0;
  float disc = b * b - cc;
  float tWater = (disc > 0.0) ? (-b - sqrt(disc)) : 1e30;

  float eps = 2e-4;
  float maxT = length(ro) + 8.0;
  vec3 pos = ro;
  float t = 0.0;
  bool hit = false;
  for (int s = 0; s < u_steps; s++) {
    float d = mapTree(pos);
    if (d < eps * (1.0 + t / maxT)) { hit = true; break; }
    t += d;
    pos = ro + rd * t;
    if (t > maxT || (u_showWater > 0.5 && t >= tWater)) break;
  }

  vec3 col = vec3(0.0);
  float star = hash01(rd * 91.7);
  col += step(0.9985, star) * ((star - 0.9985) / 0.0015) * vec3(0.9, 0.92, 1.0);

  bool isWater = false;
  if (hit) {
    float radHit = length(pos) - 1.0;
    isWater = (u_showWater > 0.5) && (radHit <= eps * 2.5);
  } else if (u_showWater > 0.5 && tWater < maxT) {
    hit = true; pos = ro + rd * tWater; isWater = true;
  }

  if (hit) {
    vec3 nrm;
    if (isWater) {
      nrm = normalize(pos);
    } else {
      // tetrahedron-offset gradient of the terrain tree
      vec2 e = vec2(1.0, -1.0) * eps * 4.0;
      nrm = normalize(e.xyy * mapTree(pos + e.xyy)
                    + e.yyx * mapTree(pos + e.yyx)
                    + e.yxy * mapTree(pos + e.yxy)
                    + e.xxx * mapTree(pos + e.xxx));
    }
    float elev = length(pos) - 1.0;          // normalized above sea level
    float latw = abs(normalize(pos).y);

    vec3 deep = vec3(0.02, 0.09, 0.24), shallow = vec3(0.10, 0.35, 0.55);
    vec3 grass = vec3(0.22, 0.45, 0.18), rock = vec3(0.42, 0.38, 0.35);
    vec3 ice = vec3(0.92, 0.94, 0.97);

    vec3 surf;
    if (isWater) {
      surf = mix(deep, shallow, clamp((elev + u_relief) / max(u_relief, 1e-6), 0.0, 1.0));
    } else {
      float ts = clamp((elev + u_relief) / max(u_relief, 1e-6), 0.0, 1.0);
      surf = mix(deep, shallow, ts);
      float vegT = clamp(1.0 - abs(elev - 0.25 * u_relief) / (0.9 * u_relief), 0.0, 1.0)
                 * (1.0 - clamp((latw - 0.6) / 0.3, 0.0, 1.0));
      surf = mix(surf, grass, vegT);
      float slope = 1.0 - abs(dot(nrm, normalize(pos)));
      float rockT = clamp(clamp((elev - 0.55 * u_relief) / (0.8 * u_relief), 0.0, 1.0)
                          + slope * 1.5, 0.0, 1.0);
      surf = mix(surf, rock, rockT);
      float iceT = clamp(clamp((latw - 0.72) / 0.2, 0.0, 1.0)
                         + clamp((elev - 0.9 * u_relief) / (0.6 * u_relief), 0.0, 1.0), 0.0, 1.0);
      surf = mix(surf, ice, iceT);
    }

    float ndl = clamp(dot(nrm, u_sunDir), 0.0, 1.0);
    float ao = 1.0;
    if (!isWater) {
      float occ = 0.0;
      for (int k = 1; k <= 4; k++) {
        float h = eps * 6.0 * float(k);
        float ds = mapTree(pos + nrm * h);
        occ += (h - clamp(ds, 0.0, 2.0 * h)) / (2.0 * h);
      }
      ao = clamp(1.0 - 0.25 * occ, 0.35, 1.0);
    }
    vec3 lit = surf * (0.12 + 0.88 * ndl) * ao;

    if (isWater) {
      vec3 hv = normalize(u_sunDir - rd);
      float spec = pow(clamp(dot(nrm, hv), 0.0, 1.0), 96.0);
      lit += (spec * 0.7 + 0.05) * vec3(1.0, 0.97, 0.85);
    }
    float cosCam = clamp(-dot(rd, nrm), 0.0, 1.0);
    lit += pow(1.0 - cosCam, 4.0) * 0.35 * vec3(0.35, 0.55, 0.95);

    col = clamp(lit, 0.0, 1.0);
  }

  fragColor = vec4(pow(col, vec3(1.0 / 2.2)), 1.0);
}
`;

  global.XCWSHADER = { VERT, FRAG };
})(typeof window !== "undefined" ? window : globalThis);
