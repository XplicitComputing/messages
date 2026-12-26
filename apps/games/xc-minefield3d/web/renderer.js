// renderer.js — WebGL2 ray-marcher for the id-field board (M3).
// Technique per PLAN §4: boundary-clamped hybrid marching over an R16UI state texture.
//   * fold lookup is O(1)  -> frame cost decouples from cell count (scales past 100k cells)
//   * revealed band = void -> exact slab stepping; opaque shells/mine spheres = SDF refinement
//   * operators mirror common/sdfops.h: cuboid primitive, UNION=160 semantics for flag tint,
//     INTERSECT-style half-space clip (uClipZ), SPHERE2 leaf placeholder for mines until M5.
// Plain browser script; exposes window.MSRender = { createRenderer, orbitCamera }.
(function () {
"use strict";

const VERT = `#version 300 es
void main() {                       // attributeless fullscreen triangle (WebGL2 gl_VertexID)
    vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}`;

const FRAG = `#version 300 es
precision highp float;
precision highp int;

uniform vec2  uRes;                 // px [-]
uniform vec3  uCamPos;              // [m] board frame (min at origin)
uniform vec3  uCamRight, uCamUp, uCamFwd;   // orthonormal basis [-]
uniform float uTanHalf;             // tan(aov/2) [-]
uniform int   uN;                   // cells per axis [-]
uniform float uH;                   // pitch h [m]
uniform float uInvH;                // 1/h [1/m] — cellOf without division
uniform float uL;                   // board edge L = N*h [m]
uniform highp usampler3D uState;    // R16UI: Element::Id bands (grid_core.py)
uniform sampler2D uAtlas;           // digit strip, 32 slots x 64px, flip-Y uploaded
uniform int   uClipOn;              // slice active [-]
uniform float uClipZ;               // keep { p.z <= uClipZ } [m] — INTERSECT=166 half-space
uniform ivec3 uHover;               // hovered cell loc [-], or (-1,-1,-1) when off
uniform int   uHoverOn;             // [-]

out vec4 fragColor;

const int   MAX_STEPS = 256;
const uint  REVEAL_BASE_U = 1u, COUNT_BAND_U = 64u;      // id bands (mirror game.js)
const uint  FLAGGED_U = 1000u, MINE_U = 1001u, EXPLODED_U = 1002u;
const uint  OUTSIDE_U = 999u;                            // sentinel: no geometry, no digits
const float ATLAS_SLOTS = 32.0;

ivec3 cellOf(vec3 p) { return ivec3(floor(p * uInvH)); } // O(1) structured lookup [-]
bool inBounds(ivec3 c) {
    ivec3 n = ivec3(uN);
    return all(greaterThanEqual(c, ivec3(0))) && all(lessThan(c, n));
}

// sdfops.h cuboid (exact box SDF) [m]
float sdCuboid(vec3 p, vec3 b) {
    vec3 q = abs(p) - b;
    return length(max(q, 0.0)) + min(max(q.x, max(q.y, q.z)), 0.0);
}

// exact distance to the next cell face ahead of p within slab c [m] (void stepping)
float distToExit(vec3 p, vec3 rd, ivec3 c) {
    float tb = 1e9;
    for (int a = 0; a < 3; ++a) {
        float rda = (a == 0) ? rd.x : ((a == 1) ? rd.y : rd.z);
        if (abs(rda) < 1e-9) continue;                   // ray parallel to slab pair: skip axis
        float pa    = (a == 0) ? p.x   : ((a == 1) ? p.y   : p.z);
        float plane = ((rda > 0.0) ? float(c[a] + 1) : float(c[a])) * uH;
        tb = min(tb, max((plane - pa) / rda, 0.0));
    }
    return tb;
}

// ray-AABB clip against [0,L]^3 -> (tEnter, tExit); miss flagged by tEnter > tExit [m]
vec2 clipBoard(vec3 ro, vec3 rd) {
    float tn = 0.0, tf = 1e9;
    for (int a = 0; a < 3; ++a) {
        float rda = (a == 0) ? rd.x : ((a == 1) ? rd.y : rd.z);
        float pa  = (a == 0) ? ro.x : ((a == 1) ? ro.y : ro.z);
        if (abs(rda) < 1e-9) { if (pa < 0.0 || pa > uL) return vec2(1.0, -1.0); continue; }
        float ta = (0.0 - pa) / rda, tb = (uL - pa) / rda;
        if (ta > tb) { float tmp = ta; ta = tb; tb = tmp; }
        tn = max(tn, ta); tf = min(tf, tb);
    }
    return vec2(tn, tf);
}

// dominant-axis normal of the box face at cell-local q (exact, no finite differences) [-]
vec3 boxNormal(ivec3 c, vec3 q, out ivec3 nIvec) {
    vec3 aq = abs(q);
    if (aq.x >= aq.y && aq.x >= aq.z) { float s = sign(q.x); nIvec = ivec3(int(s),0,0); return vec3(s,0,0); }
    if (aq.y >= aq.z)                 { float s = sign(q.y); nIvec = ivec3(0,int(s),0); return vec3(0,s,0); }
                                        float s = sign(q.z); nIvec = ivec3(0,0,int(s));   return vec3(0,0,s);
}

// tangent frame for digit decals: right = forward x up convention (forward = -n).
// Derived per-axis; with flip-Y atlas upload the glyphs read upright from the +n side.
vec2 faceUV(vec3 q, vec3 n) {                            // q [m] cell-local -> uv [0,1]^2
    vec3 w = (abs(n.y) > 0.5) ? vec3(0.0, 0.0, -1.0) : vec3(0.0, 1.0, 0.0);
    vec3 f = -n;
    vec3 r = cross(f, w);                                // viewer right [-] (exact for axis n)
    vec3 u = cross(r, f);                                // viewer up [-]
    return vec2(dot(q, r), dot(q, u)) / uH + 0.5;
}

// subtle count ramp as a secondary cue behind the digit decal (k in [0..26]) -> [-]
vec3 countTint(float k) {
    float t = clamp(k / 26.0, 0.0, 1.0);
    return mix(vec3(0.55, 0.70, 0.95), vec3(1.00, 0.45, 0.25), t);   // cool -> hot [-]
}

void main() {
    vec2 ndc = (2.0 * gl_FragCoord.xy - uRes) / uRes.y;             // [-], y up
    vec3 rd = normalize(uCamFwd + uTanHalf * (uCamRight * ndc.x + uCamUp * ndc.y));
    vec3 ro = uCamPos;                                              // [m]

    vec2 tClip = clipBoard(ro, rd);                                 // [m] board entry/exit
    vec3 bg = mix(vec3(0.05, 0.06, 0.09), vec3(0.10, 0.12, 0.17),   // void gradient [-]
                  0.5 + 0.5 * ndc.y);

    bool hit = false;
    float tHit = 0.0; vec3 hitP = vec3(0.0); ivec3 hitC = ivec3(-1);
    uint hitS = 0u; int hitKind = 0;                                // kind: 0 box, 1 mine sphere

    if (tClip.x <= tClip.y) {                                       // ray meets the board volume
        float t = max(tClip.x, 0.0) + 1e-5;                         // start just inside [m]
        for (int it = 0; it < MAX_STEPS && t <= tClip.y; ++it) {
            vec3 p = ro + rd * t;                                   // [m]
            ivec3 c = cellOf(p);                                    // [-]
            bool oob = !inBounds(c);                                // boundary-plane rounding guard
            uint s = oob ? OUTSIDE_U : texelFetch(uState, c, 0).r;  // exact id fetch [-]

            bool revealedBand = (s >= REVEAL_BASE_U && s < REVEAL_BASE_U + COUNT_BAND_U);
            bool clipped = (uClipOn == 1) && (p.z > uClipZ);        // INTERSECT-style half-space skip
            if (oob || revealedBand || clipped) {                   // VOID: exact slab crossing
                t += distToExit(p, rd, c) + 1e-7;                   // bias prevents boundary crawl [m]
                continue;
            }

            vec3 q = p - (vec3(c) + 0.5) * uH;                      // cell-local [m]
            float dGeom; int kind;
            if (s == MINE_U || s == EXPLODED_U) {                   // exposed ordnance: SPHERE2 leaf,
                dGeom = length(q) - 0.42 * uH; kind = 1;            // r < h/2 stays inside the slab [m]
            } else {                                                // OPAQUE shell (hidden / flagged tint)
                dGeom = sdCuboid(q, vec3(0.5 * uH)); kind = 0;      // exact box SDF [m]
            }

            float eps = max(2e-5, 3e-4 * t);                        // hit tolerance [m], screen-scaled
            if (dGeom < eps) {                                      // surface reached: record and stop
                hit = true; tHit = t; hitP = p; hitC = c; hitS = s; hitKind = kind;
                break;
            }
            dGeom = min(dGeom, distToExit(p, rd, c));               // never cross a face un-evaluated
            t += max(dGeom, 0.0) + 1e-7;                            // [m]
        }
    }

    vec3 col = bg;
    if (hit) {
        vec3 q = hitP - (vec3(hitC) + 0.5) * uH;                    // cell-local [m]
        vec3 n; ivec3 nIvec = ivec3(0);
        if (hitKind == 1) n = normalize(q);                         // sphere radial normal [-]
        else              n = boxNormal(hitC, q, nIvec);            // exact face normal [-]

        vec3 base = vec3(0.62, 0.66, 0.72);                         // brushed metal shell [-]
        if (hitS == FLAGGED_U)   base = vec3(0.85, 0.25, 0.15);     // signal red: flag material cue
        if (hitS == MINE_U)      base = vec3(0.30, 0.30, 0.34);     // exposed ordnance [-]
        if (hitS == EXPLODED_U)  base = vec3(0.12, 0.11, 0.11);     // charred crater [-]

        float key = max(dot(n, normalize(vec3(0.5, 0.9, 0.35))), 0.0);
        col = base * (0.28 + 0.72 * key);                           // ambient + Lambert [-]

        if (hitKind == 0) {                                         // digit decal: Model D — the face
            ivec3 cAdj = hitC + nIvec;                              // across this face belongs to...
            uint sAdj = inBounds(cAdj) ? texelFetch(uState, cAdj, 0).r : OUTSIDE_U;
            if (sAdj >= REVEAL_BASE_U && sAdj < REVEAL_BASE_U + COUNT_BAND_U) {
                float k = float(sAdj - REVEAL_BASE_U);              // distance code from the SAME texel
                col = mix(col, countTint(k) * 0.9, 0.25);           // secondary color cue [-]
                if (k <= 26.0) {                                    // atlas covers "0".."26"
                    vec2 uv = clamp(faceUV(q, n), 0.0, 1.0);        // [0,1]^2 face-local
                    vec2 auv = vec2((k + uv.x) / ATLAS_SLOTS, uv.y);
                    float ink = texture(uAtlas, auv).a;             // glyph coverage [-]
                    col = mix(col, vec3(1.0, 0.96, 0.85), ink * 0.92);   // emissive digit [-]
                }
            }
        }

        // hover highlight: component-wise compare — all() takes bvec only, and explicit
        // equality is bulletproof across ES 3.0 translators (v1.2 fix for the blank-scene bug)
        if (uHoverOn == 1 && hitC.x == uHover.x && hitC.y == uHover.y && hitC.z == uHover.z)
            col *= 1.30;                                                     // [-]
        float fog = exp(-0.6 * max(tHit - tClip.x, 0.0) / uL);      // depth cue normalized by L [-]
        col *= fog;
    }

    fragColor = vec4(pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2)), 1.0);   // gamma -> sRGB [-]
}`;

// ---- orbit camera: single source for BOTH render uniforms and CPU pick rays ----
function orbitCamera(yaw, pitch, dist, target) {          // angles [rad], dist/target [m]
    const cp = Math.cos(pitch), sp = Math.sin(pitch);
    const ro = [target[0] + dist * cp * Math.sin(yaw),
                target[1] + dist * sp,
                target[2] + dist * cp * Math.cos(yaw)];
    const f = norm3(sub3(target, ro));                    // forward [-]
    let r = cross3(f, [0, 1, 0]);                         // right = fwd x worldUp (degenerate at poles)
    if (len3(r) < 1e-6) r = [1, 0, 0];
    r = norm3(r);
    const u = cross3(r, f);                               // up [-]
    return { ro, right: r, up: u, fwd: f };
}
const sub3 = (a, b) => [a[0]-b[0], a[1]-b[1], a[2]-b[2]];
const cross3 = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const len3 = (a) => Math.hypot(a[0], a[1], a[2]);
const norm3 = (a) => { const l = len3(a) || 1; return [a[0]/l, a[1]/l, a[2]/l]; };

// ---- digit atlas: canvas-generated strip "0".."26", flip-Y so v=1 is canvas top --
function makeDigitAtlas(gl, slots = 32, cellPx = 64) {
    const cv = document.createElement("canvas");
    cv.width = slots * cellPx; cv.height = cellPx;        // px [-]
    const ctx = cv.getContext("2d");
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.fillStyle = "#ffffff";
    ctx.font = `bold ${Math.floor(cellPx * 0.68)}px "Courier New", monospace`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    for (let s = 0; s <= 26; ++s)                         // Moore-26 max count fits the strip
        ctx.fillText(String(s), s * cellPx + cellPx / 2, cellPx / 2 + cellPx * 0.03);
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);         // upright-glyph derivation in faceUV()
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, cv);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return tex;
}

function createRenderer(canvas) {
    const gl = canvas.getContext("webgl2", { antialias: false, alpha: false });
    if (!gl) throw new Error("WebGL2 unavailable");

    function compile(type, src) {
        const sh = gl.createShader(type);
        gl.shaderSource(sh, src); gl.compileShader(sh);
        if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS))
            throw new Error("shader: " + gl.getShaderInfoLog(sh));
        return sh;
    }
    const prog = gl.createProgram();
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, VERT));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS))
        throw new Error("link: " + gl.getProgramInfoLog(prog));
    gl.useProgram(prog);

    const U = {};                                         // uniform location cache
    for (const name of ["uRes","uCamPos","uCamRight","uCamUp","uCamFwd","uTanHalf","uN","uH",
                        "uInvH","uL","uState","uAtlas","uClipOn","uClipZ","uHover","uHoverOn"])
        U[name] = gl.getUniformLocation(prog, name);

    // state texture: R16UI <- UNSIGNED_SHORT. Memory layout z*(N*N)+y*N+x coincides with the
    // fold convention n = k*Ix*Iy + j*Ix + i — the flat id array uploads with ZERO reordering.
    const texState = gl.createTexture();
    let texN = 0;
    function uploadIds(ids, n) {                         // ids: Int16Array (all >= 0 by setId contract)
        if (n !== texN) {
            gl.bindTexture(gl.TEXTURE_3D, texState);
            gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);   // integer format:
            gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);   // no filtering allowed
            gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
            gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
            gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_WRAP_R, gl.CLAMP_TO_EDGE);
            texN = n;
        }
        const u16 = new Uint16Array(ids.buffer, ids.byteOffset, ids.length);   // zero-copy view
        // negatives are impossible by construction: game.setId enforces the [0..ID_MAX] user band
        gl.bindTexture(gl.TEXTURE_3D, texState);
        gl.texImage3D(gl.TEXTURE_3D, 0, gl.R16UI, n, n, n, 0, gl.RED_INTEGER, gl.UNSIGNED_SHORT, u16);
        // NOTE: full re-upload per move is <1 ms at demo scale; texSubImage3D dirty-region
        // uploads are the planned optimization once boards grow past ~50^3 (PLAN §4).
    }

    const texAtlas = makeDigitAtlas(gl);
    gl.uniform1i(U.uState, 0);
    gl.uniform1i(U.uAtlas, 1);

    let hoverCell = [-1, -1, -1], hoverOn = 0;
    function setHover(loc) { hoverCell = loc || [-1,-1,-1]; hoverOn = loc ? 1 : 0; }

    function render(game, cam, view) {                   // cam: orbitCamera result; view: {tanHalf,...}
        const n = game.n, h = game.h, L = game.L;        // [-], [m], [m]
        gl.viewport(0, 0, canvas.width, canvas.height);  // px
        gl.useProgram(prog);
        gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_3D, texState);
        gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, texAtlas);
        gl.uniform2f(U.uRes, canvas.width, canvas.height);
        gl.uniform3fv(U.uCamPos, cam.ro);
        gl.uniform3fv(U.uCamRight, cam.right);
        gl.uniform3fv(U.uCamUp, cam.up);
        gl.uniform3fv(U.uCamFwd, cam.fwd);
        gl.uniform1f(U.uTanHalf, view.tanHalf);          // [-] tan(aov/2)
        gl.uniform1i(U.uN, n);
        gl.uniform1f(U.uH, h);
        gl.uniform1f(U.uInvH, 1 / h);                    // [1/m]
        gl.uniform1f(U.uL, L);
        gl.uniform1i(U.uClipOn, view.clipOn ? 1 : 0);
        gl.uniform1f(U.uClipZ, view.clipZ);              // [m]
        gl.uniform3i(U.uHover, hoverCell[0], hoverCell[1], hoverCell[2]);
        gl.uniform1i(U.uHoverOn, hoverOn);
        gl.drawArrays(gl.TRIANGLES, 0, 3);               // fullscreen triangle, no attributes
    }

    return { gl, uploadIds, render, setHover };
}

// shaders exposed for headless tooling (run_tests validates them with glslang before shipping)
window.MSRender = { createRenderer, orbitCamera, shaders: { vert: VERT, frag: FRAG } };
})();
