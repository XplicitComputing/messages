// camera -- orbit camera and projection matrices for the WebGL scene.
//
// Math ported from the desktop GPU view (xcviz.gpu): eye orbits the scene
// center at spherical angles (yaw, pitch) with Z up; look_at/perspective/ortho
// produce column-major Float32Array(16) ready for uniformMatrix4fv. The
// default orbit is elev 30 / azim -60 -- the conventional engineering view
// the desktop app reset to ("reset view" parity).

const DEG = Math.PI / 180.0;
export const DEFAULT_YAW = -60.0;      // degrees (azimuth)
export const DEFAULT_PITCH = 30.0;     // degrees (elevation)
export const FOVY_DEG = 45.0;          // perspective field of view

/** Unit vector from the scene center TOWARD the camera at (yaw, pitch). */
export function viewerDirection(yawDeg, pitchDeg) {
    const e = pitchDeg * DEG, a = yawDeg * DEG;
    return [Math.cos(e) * Math.cos(a), Math.cos(e) * Math.sin(a), Math.sin(e)];
}

/** Column-major look_at (right-handed, -z forward like OpenGL). */
export function lookAt(eye, center, up) {
    const f = norm3(sub3(center, eye));            // forward
    let s = cross3(f, up);                          // side
    s = norm3(s);
    const u = cross3(s, f);                         // true up
    return new Float32Array([
        s[0], u[0], -f[0], 0,
        s[1], u[1], -f[1], 0,
        s[2], u[2], -f[2], 0,
        -dot3(s, eye), -dot3(u, eye), dot3(f, eye), 1,
    ]);
}

/** Column-major perspective projection. */
export function perspective(fovyDeg, aspect, near, far) {
    const t = 1.0 / Math.tan(fovyDeg * DEG / 2.0);
    const m = new Float32Array(16);
    m[0] = t / aspect;
    m[5] = t;
    m[10] = (far + near) / (near - far);
    m[11] = 2.0 * far * near / (near - far);
    m[14] = -1.0;
    return m;
}

/** Column-major orthographic projection over a square world window of half-
 *  extent r (x scaled by aspect -> equal-aspect engineering views). The z
 *  window is scale-invariant: view-z in [-depth, 0] maps to NDC [1, 0], so
 *  meshes of any size stay inside the frustum at any orbit distance. */
export function ortho(r, aspect, depth) {
    const m = new Float32Array(16);
    m[0] = 1.0 / Math.max(r * aspect, 1e-9);
    m[5] = 1.0 / Math.max(r, 1e-9);
    m[10] = -1.0 / Math.max(depth, 1e-9);
    m[15] = 1.0;
    return m;
}

/** Multiply two column-major mat4 arrays (a * b). */
export function mulMat4(a, b) {
    const out = new Float32Array(16);
    for (let c = 0; c < 4; c += 1) {
        for (let r = 0; r < 4; r += 1) {
            let s = 0;
            for (let k = 0; k < 4; k += 1) s += a[k * 4 + r] * b[c * 4 + k];
            out[c * 4 + r] = s;
        }
    }
    return out;
}

/** World point -> pixel coordinates via the VP matrix (null when behind). */
export function projectToScreen(p, vp, width, height) {
    const x = p[0], y = p[1], z = p[2];
    const cw = vp[3] * x + vp[7] * y + vp[11] * z + vp[15];
    if (cw <= 1e-9) return null;                   // behind the camera plane
    const cx = vp[0] * x + vp[4] * y + vp[8] * z + vp[12];
    const cy = vp[1] * x + vp[5] * y + vp[9] * z + vp[13];
    return [(cx / cw * 0.5 + 0.5) * width, (1.0 - (cy / cw * 0.5 + 0.5)) * height];
}

/** Orbit camera state: angles, distance and a world-space pan offset. */
export class Camera {
    constructor() { this.reset(); }

    reset(center = [0, 0, 0], half = 1.0) {
        this.center = center.slice();               // scene center [m]
        this.half = half || 1.0;                    // bounding half-extent [m]
        this.yaw = DEFAULT_YAW;
        this.pitch = DEFAULT_PITCH;
        this.baseDist = 3.0 * this.half;            // comfortable perspective framing
        this.dist = this.baseDist;
        this.pan = [0, 0, 0];                       // world offset of the view target [m]
        this.up = [0, 0, 1];                        // Z-up world; XY top-down snaps override
    }

    /** Ortho window half-extent: proportional to orbit distance so wheel-zoom
     *  magnifies the 2-D engineering views exactly as it does under perspective
     *  (closer -> tighter window -> bigger on screen). */
    orthoHalf() { return this.half * 1.2 * (Math.max(this.dist, 1e-9) / this.baseDist); }

    get target() {                                  // pan shifts the orbit center
        return [this.center[0] + this.pan[0],
                this.center[1] + this.pan[1],
                this.center[2] + this.pan[2]];
    }

    eye() {
        const d = viewerDirection(this.yaw, this.pitch);
        const t = this.target;
        return [t[0] + this.dist * d[0], t[1] + this.dist * d[1], t[2] + this.dist * d[2]];
    }

    /** Drag-to-orbit: 0.4 deg per pixel, pitch clamped like the desktop views. */
    orbit(dxPx, dyPx) {
        this.yaw -= dxPx * 0.4;
        this.pitch = Math.max(-89.0, Math.min(89.0, this.pitch + dyPx * 0.4));
    }

    /** Wheel zoom: distance scales per notch, clamped to the desktop range. */
    zoom(factor) {
        this.dist = Math.max(this.half * 0.5,
                             Math.min(this.dist * factor, this.half * 20.0));
    }

    /** Right-drag pan in the camera's right/up axes; mPerPx converts pixels
     *  to world meters at the target plane (desktop _on_right_motion parity). */
    panPixels(dxPx, dyPx, mPerPx) {
        const d = viewerDirection(this.yaw, this.pitch);
        let right = cross3(d, this.up);             // camera right
        if (Math.hypot(...right) < 1e-9) right = [1, 0, 0];   // pole: any horizontal
        right = norm3(right);
        const up = cross3(right, d);                // camera up
        this.pan[0] += (-dxPx * mPerPx) * right[0] + (dyPx * mPerPx) * up[0];
        this.pan[1] += (-dxPx * mPerPx) * right[1] + (dyPx * mPerPx) * up[1];
        this.pan[2] += (-dxPx * mPerPx) * right[2] + (dyPx * mPerPx) * up[2];
    }

    /** View-projection matrix for the current state; perspective when the
     *  style bit says so, else equal-aspect ortho over the scene window. */
    viewProjection(width, height, usePerspective) {
        const eye = this.eye();
        const view = lookAt(eye, this.target, this.up);
        if (usePerspective) {
            const proj = perspective(FOVY_DEG, width / Math.max(height, 1),
                                     this.half * 0.01, this.half * 40.0);
            return mulMat4(proj, view);
        }
        const r = this.orthoHalf();
        return ortho(r, width / Math.max(height, 1), this.dist + 2.0 * r);
    }

    /** World meters per pixel at the target plane (pan scaling). */
    metersPerPixel(width, height, usePerspective) {
        if (usePerspective) {
            const worldH = 2.0 * this.dist * Math.tan(FOVY_DEG * DEG / 2.0);
            return worldH / Math.max(height, 1);
        }
        return (2.0 * this.orthoHalf()) / Math.max(height, 1);
    }
}

// -- small vector helpers ---------------------------------------------------- //

function sub3(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
function cross3(a, b) {
    return [a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0]];
}
function dot3(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
function norm3(a) {
    const n = Math.hypot(a[0], a[1], a[2]) || 1.0;
    return [a[0] / n, a[1] / n, a[2] / n];
}
