// scene.glsl — minesweeper ray-marcher sketch (WebGL2 / GLSL ES 3.00)
// Reuses the garage implicit-render.html harness pattern: fullscreen triangle,
// camera uniforms mirroring meta.CameraControl{subject, offset, angle}.
// Single source of truth: the cell.id field (Element::Id int16 bands, grid_core.py) arrives
// as one R16UI 3D texture uploaded from XCO. The id carries BOTH region class and payload:
// revealed count k = id - 1 rides in the same texel — no separate count texture needed.
// Operators mirror common/sdfops.h (compiled CPU+GPU per its header note): UNION=160,
// SMOOTH_UNION=161, INTERSECT=166 for slice clipping; plane(p,n,h) = dot(p,n)+h convention.
// Units: lengths in board-local meters [m]; pitch h [m] from GridControl.spacing;
// board edge L = N*h [m]. Global SI; runtime local units live in length_units (display only).

#version 300 es
precision highp float;
precision highp usampler3D;          // integer state field — exact lookup, no filtering

uniform vec2  uResolution;            // px [-]
uniform vec3  uCamPos;                // [m] global board frame
uniform mat3  uCamBasis;              // camera right/up/forward columns (from CameraControl.angle)
uniform float uAOV;                   // angle of view [rad]
uniform usampler3D uState;            // N^3 R16UI texels: cell.id field (Element::Id bands, >= 0)
uniform int   uN;                     // cells per axis [-]
uniform float uH;                     // pitch h [m]
uniform vec4  uClip;                  // xyz = unit plane normal n [-], w = offset f0 [m]; keep {n·p ≥ f0}

out vec4 fragColor;

const int MAX_STEPS = 128;
// id bands mirror grid_core.py (Element::Id int16; Default=0, negatives reserved for utility):
const uint ID_REVEAL_BASE = 1u, ID_COUNT_BAND = 64u;               // revealed: k = id-1 in [0..63]
const uint S_HIDDEN = 0u, S_FLAGGED = 1000u, S_MINE = 1001u, S_EXPLODED = 1002u;

// ---- index algebra: identical to board_core.py / CPU DDA picking -------------
ivec3 cellOf(vec3 p)   { return ivec3(floor(p / uH)); }            // i = floor(p/h) [-]
vec3  centerOf(ivec3 c){ return (vec3(c) + 0.5) * uH; }            // cell center [m]
bool  inBounds(ivec3 c){ return all(greaterThanEqual(c, ivec3(0)))
                          && all(lessThan(c, ivec3(uN))); }         // [-]

// ---- analytic primitives (exact SDFs, iq conventions) ------------------------
float sdBox(vec3 p, vec3 b) {                                      // p,b [m] → [m]
    vec3 q = abs(p) - b;
    return length(max(q, 0.0)) + min(max(q.x, max(q.y, q.z)), 0.0);
}

// SMOOTH_UNION=161: source uses exp/log form -log(exp(-a/r)+exp(-b/r))*r with r >= 1e-2.
// GPU float32 hazard: exp underflows past ~88*r, collapsing far-field distance to +inf;
// polynomial smin below is the overflow-safe port (identical limit behavior near surfaces).
float smin(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / max(k, 1e-2), 0.0, 1.0); // [-], k in [m] clamped per source
    return mix(b, a, h) - k * h * (1.0 - h);                       // → [m]
}

// board envelope: bounding box of the lattice, used for out-of-bounds rays [m]
float sdBoard(vec3 p) {
    float L = float(uN) * uH;                                      // edge length [m]
    return sdBox(p - 0.5 * L * vec3(1.0), vec3(0.5 * L));          // centered at (L/2,L/2,L/2)
}

// ---- mine DAG evaluation: PLACE_AT_ELEMENT over SPHERE/UNION leaves ----------
// Mirrors the verified XCG tree in spike_xcg.py; a full DAG evaluator codegen is M4.
float sdMine(vec3 p, ivec3 c) {                                    // p [m], cell c [-] → [m]
    vec3 q = p - centerOf(c);                                      // local [m]
    float d = length(q) - 0.35 * uH;                               // core sphere leaf [m]
    for (int axis = 0; axis < 3; ++axis) {                         // 6 direction-coded spike leaves
        for (int sgn = 0; sgn < 2; ++sgn) {
            vec3 off = vec3(0.0);                                  // [m]
            float u = float(axis * 2 + sgn);                       // uint32-safe code ∈ [0,5]
            if      (u == 0.0) off.x =  uH; else if (u == 1.0) off.x = -uH;
            else if (u == 2.0) off.y =  uH; else if (u == 3.0) off.y = -uH;
            else if (u == 4.0) off.z =  uH; else                   off.z = -uH;
            d = smin(d, length(q - off) - 0.12 * uH, 0.25 * uH);   // blend [m]
        }
    }
    return d;
}

// ---- composite scene: state field drives clear vs opaque regions -------------
float map(vec3 p) {                                                // → [m]; O(1) per step
    ivec3 c = cellOf(p);                                           // structured lookup [-]
    if (!inBounds(c)) return sdBoard(p);                           // envelope outside lattice

    uint s = texelFetch(uState, c, 0).r;                           // exact id fetch (Element::Id band) [-]
    vec3 q = p - centerOf(c);                                      // cell-local [m]
    float dShell = sdBox(q, vec3(0.5 * uH));                       // analytic box of this cell

    if (s >= ID_REVEAL_BASE && s < ID_REVEAL_BASE + ID_COUNT_BAND) {   // CLEAR region: window frame only —
        return abs(dShell) - 0.06 * uH;                            // count k = s-1 in same texel [m]
    }
    if (s == S_MINE || s == S_EXPLODED) {                          // post-detonation: shell removed,
        return sdMine(p, c);                                       // mine DAG shape exposed [m]
    }
    float d = dShell;                                              // OPAQUE region: hidden (id 0) / flagged
    if (s == S_FLAGGED) {                                          // marker bump on top face
        float dFlag = length(q - vec3(0.0, 0.62 * uH, 0.0)) - 0.14 * uH;   // [m]
        d = min(d, dFlag);                                         // UNION=160: min(d1, d2)
    }
    return d;
}

// NOTE: per-step cost is O(1): one texelFetch + one box eval. The lattice makes
// neighborhood search unnecessary — structure buys exactness (see PLAN §1).

vec3 calcNormal(vec3 p) {                                          // central differences → [-]
    const float e = 1e-4;                                          // [m], ε ≪ wall thickness
    return normalize(vec3(
        map(p + vec3(e,0,0)) - map(p - vec3(e,0,0)),
        map(p + vec3(0,e,0)) - map(p - vec3(0,e,0)),
        map(p + vec3(0,0,e)) - map(p - vec3(0,0,e))));
}

// emissive digit decal slot (M2): count k = s - ID_REVEAL_BASE decoded from the SAME texel;
// project glyph atlas at hit UV on revealed-cell faces.
vec3 shade(vec3 p, vec3 n, uint s) {
    vec3 base = (s == S_FLAGGED)   ? vec3(0.85, 0.25, 0.15)        // signal red [-]
              : (s == S_EXPLODED)  ? vec3(0.10, 0.10, 0.12)        // charred crater [-]
              : (s == S_MINE)      ? vec3(0.30, 0.30, 0.34)        // exposed ordnance [-]
                                   : vec3(0.62, 0.66, 0.72);       // brushed metal shell [-]
    float key = max(dot(n, normalize(vec3(0.6, 0.9, 0.4))), 0.0);  // Lambert term [-]
    return base * (0.25 + 0.75 * key);                             // ambient + key [-]
}

void main() {
    vec2 uv = (2.0 * gl_FragCoord.xy - uResolution) / uResolution.y;   // [-] aspect-corrected
    vec3 rd = normalize(uCamBasis * vec3(uv, 1.0 / tan(0.5 * uAOV)));  // ray dir [-]
    vec3 ro = uCamPos;                                                   // [m]
    float tMax = 40.0 * float(uN) * uH;                                  // horizon ∝ board edge L [m]

    float t = 0.02;                                                  // start offset [m], avoids self-hit
    bool hit = false;
    for (int i = 0; i < MAX_STEPS; ++i) {
        vec3 p = ro + rd * t;                                        // [m]

        // slice clip (PLAN §5): INTERSECT=166 with plane(p,n,h)=dot(p,n)+h → h = -uClip.w.
        float fClip = dot(uClip.xyz, p) - uClip.w;                   // signed dist to plane [m], |n|=1
        if (fClip < 0.0) { t += max(0.02, 0.5 * t); continue; }      // cheap reject before map()

        float d = map(p);                                            // [m]
        float eps = max(1e-4, 2e-3 * t);                             // screen-consistent ε [m]
        if (d < eps) { hit = true; break; }
        t += d;                                                      // sphere trace: exact for boxes
        if (t > tMax) break;
    }

    vec3 col = vec3(0.04, 0.05, 0.07);                               // void background [-]
    if (hit) {
        vec3 p = ro + rd * t;                                        // [m] hit point
        uint s = inBounds(cellOf(p)) ? texelFetch(uState, cellOf(p), 0).r : S_HIDDEN;
        col = shade(p, calcNormal(p), s);
        float fog = exp(-0.15 * t / (float(uN) * uH));               // depth cue normalized by L [m] → [-]
        col *= fog;
    }
    fragColor = vec4(pow(col, vec3(1.0 / 2.2)), 1.0);                // gamma → sRGB [-]
}
