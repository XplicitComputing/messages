// xc-testbed pseudo-physics kernel, JavaScript mirror of xctb_physics.py.
//
// The two implementations must agree: a session played in the browser is promoted to a real
// numerical study later, so divergence between them would silently change the physics being
// studied. Operation order mirrors the Python/numpy version deliberately -- see parity test.
//
// Units are SI throughout (m, m/s, kg, s). Aerodynamic loads use dynamic pressure
// q = 0.5*rho*|v|^2 [Pa] times reference area A [m^2], giving F = q*A*C [N].
(function (root, factory) {
    if (typeof module === "object" && module.exports) { module.exports = factory(); }
    else { root.XCTBPhysics = factory(); }
})(typeof self !== "undefined" ? self : this, function () {
    "use strict";

    const G_STD   = 9.80665;        // [m/s^2] standard gravity
    const RHO_AIR = 1.225;          // [kg/m^3] sea-level ISA density
    const DT      = 1.0 / 240.0;    // [s] fixed physics step (240 Hz)
    const EPS     = 1e-12;          // [-] division guard, matches Python

    class World {
        constructor(n, opts) {
            const o = opts || {};
            this.g           = (o.g !== undefined) ? o.g : G_STD;              // [m/s^2]
            this.rho         = (o.rho !== undefined) ? o.rho : RHO_AIR;        // [kg/m^3]
            this.restitution = (o.restitution !== undefined) ? o.restitution : 0.35; // [-]
            this.friction    = (o.friction !== undefined) ? o.friction : 0.45;       // [-]
            this.dt          = (o.dt !== undefined) ? o.dt : DT;               // [s]
            this.n           = n | 0;
            this.time        = 0.0;   // [s] simulated time
            this.steps       = 0;     // [-] steps taken (replay anchor)

            const f64 = (len) => new Float64Array(len);
            this.pos  = f64(this.n * 3);   // [m]
            this.vel  = f64(this.n * 3);   // [m/s]
            this.mass = f64(this.n);       // [kg]
            this.area = f64(this.n);       // [m^2] reference aerodynamic area
            this.cd   = f64(this.n);       // [-] drag coefficient
            this.cl   = f64(this.n);       // [-] lift coefficient
            this.rad  = f64(this.n);       // [m] contact radius
            // Activity mask: every body participates by default (parity with the numpy kernel,
            // which only ever allocates bodies it intends to simulate). Inactive slots are frozen:
            // no integration, no ground snap, no element-element contacts.
            this.active = new Uint8Array(this.n).fill(1);
        }

        setActive(i, on) {
            this.active[i] = on ? 1 : 0;                            // [-] freeze/thaw one slot
        }

        setBody(i, p) {
            const k = i * 3;
            this.pos[k] = p.x; this.pos[k + 1] = p.y; this.pos[k + 2] = p.z;   // [m]
            this.vel[k] = p.vx; this.vel[k + 1] = p.vy; this.vel[k + 2] = p.vz; // [m/s]
            // [kg] mass divides the force sum in step(): require finite and strictly positive.
            let m = (p.mass === undefined) ? 1.0 : Number(p.mass);             // [-] "12" -> 12, junk -> NaN
            if (!Number.isFinite(m) || m <= 0.0) {
                console.warn(`setBody(${i}): invalid mass ${p.mass}, using 1 kg`);
                m = 1.0;
            }
            this.mass[i] = m;
            this.area[i] = (p.area !== undefined) ? p.area : 0.0;              // [m^2]
            this.cd[i]   = (p.cd !== undefined) ? p.cd : 0.0;                  // [-]
            this.cl[i]   = (p.cl !== undefined) ? p.cl : 0.0;                  // [-]
            this.rad[i]  = (p.rad !== undefined) ? p.rad : 0.1;                // [m]
        }

        step() {
            const dt = this.dt, rho = this.rho, g = this.g;
            for (let i = 0; i < this.n; i++) {
                if (!this.active[i]) { continue; }                  // frozen slot: skip integration
                const k = i * 3;
                const vx = this.vel[k], vy = this.vel[k + 1], vz = this.vel[k + 2];

                const speed = Math.sqrt(vx * vx + vy * vy + vz * vz);          // [m/s]
                const q     = 0.5 * rho * speed * speed;                       // [Pa]
                const drag  = q * this.area[i] * this.cd[i];                      // [N]
                const lift  = q * this.area[i] * this.cl[i];                      // [N]

                const inv   = 1.0 / Math.max(speed, EPS);
                const hx = vx * inv, hy = vy * inv, hz = vz * inv;             // [-] unit velocity

                // lift axis: cross(vhat, [0,1,0]) = (-hz, 0, hx), then normalised
                let sx = -hz, sy = 0.0, sz = hx;
                const slen = Math.sqrt(sx * sx + sy * sy + sz * sz);
                const sinv = 1.0 / Math.max(slen, EPS);
                sx *= sinv; sy *= sinv; sz *= sinv;                            // [-]

                const m = this.mass[i];                                        // [kg]
                let fx = -drag * hx + lift * sx;                               // [N]
                let fy = -drag * hy + lift * sy - m * g;                       // [N] (+ weight)
                let fz = -drag * hz + lift * sz;                               // [N]

                let nvx = vx + (fx / m) * dt;                                  // [m/s]
                let nvy = vy + (fy / m) * dt;
                let nvz = vz + (fz / m) * dt;
                let px  = this.pos[k]     + nvx * dt;                          // [m]
                let py  = this.pos[k + 1] + nvy * dt;
                let pz  = this.pos[k + 2] + nvz * dt;

                if (py < this.rad[i]) {                                        // ground contact
                    const vn = nvy;                                            // [m/s]
                    py = this.rad[i];                                          // de-penetrate
                    nvy = -this.restitution * (vn < 0.0 ? vn : 0.0);

                    const jn = Math.abs((1.0 + this.restitution) * vn);        // [m/s] impulse/mass
                    const vt = Math.sqrt(nvx * nvx + nvz * nvz);               // [m/s]
                    let scale = 1.0 - this.friction * jn / Math.max(vt, EPS);
                    if (scale < 0.0) { scale = 0.0; }
                    else if (scale > 1.0) { scale = 1.0; }
                    nvx *= scale;                                              // friction-limited
                    nvz *= scale;
                }

                this.vel[k] = nvx; this.vel[k + 1] = nvy; this.vel[k + 2] = nvz;
                this.pos[k] = px;  this.pos[k + 1] = py;  this.pos[k + 2] = pz;
            }
            this._bodyContacts();                          // element-element contacts, after integration
            this.time  += dt;                                                  // [s]
            this.steps += 1;                                                   // [-]
        }

        /** Pairwise sphere-sphere contacts among active bodies.
         *
         * The kernel already approximates every body as a contact sphere of radius rad[i] against the
         * ground, so pairs use the same approximation -- TET4/HEX8 are represented by their contact
         * radius here exactly as they are at ground impact. Solver vocabulary follows the vehicle
         * module (CHANGES-v11): normal impulse with restitution suppressed below 0.5 m/s, Coulomb-capped
         * tangential friction, and a bounded position-only de-penetration pass (slop 0.01 m, Baumgarte
         * 0.2) that cannot add energy. NOTE: the numpy kernel has no pair contacts yet; single-body
         * parity is unaffected, multi-body sessions with contact diverge until it mirrors this.
         */
        _bodyContacts() {
            const REST_CUTOFF = 0.5;      // [m/s] slower closing speed: no restitution (jitter guard)
            const SLOP_M      = 0.01;     // [m]   allowed overlap before correction acts
            const BETA        = 0.2;      // [-]   position-correction rate per step

            for (let i = 0; i < this.n; i++) {
                if (!this.active[i]) { continue; }
                const ki = i * 3, mi = this.mass[i], ri = this.rad[i];
                const wi = 1.0 / mi;                                     // [1/kg] inverse mass
                for (let j = i + 1; j < this.n; j++) {
                    if (!this.active[j]) { continue; }
                    const kj = j * 3, mj = this.mass[j], rj = this.rad[j];
                    const wj = 1.0 / mj;                                 // [1/kg]

                    let dx = this.pos[ki]     - this.pos[kj];            // [m] center offset i from j
                    let dy = this.pos[ki + 1] - this.pos[kj + 1];
                    let dz = this.pos[ki + 2] - this.pos[kj + 2];
                    const d2   = dx * dx + dy * dy + dz * dz;            // [m^2]
                    const rsum = ri + rj;                                 // [m] contact distance
                    if (d2 >= rsum * rsum) { continue; }                 // disjoint: nothing to solve

                    let d = Math.sqrt(d2);                               // [m] center distance
                    let nx, ny, nz;                                      // [-] unit normal, i from j
                    if (d < 1e-9) {                                      // coincident centers:
                        const onX = ((i + j) & 1) === 0;                 // deterministic axis so the
                        nx = onX ? 1.0 : 0.0; ny = 0.0;                  // solver never sees a 0/0 normal;
                        nz = onX ? 0.0 : 1.0; d = 0.0;                   // alternating x/z parts stacks sideways
                    } else { nx = dx / d; ny = dy / d; nz = dz / d; }

                    // Relative velocity of i with respect to j, before any impulse this pair.
                    const rvx = this.vel[ki]     - this.vel[kj];         // [m/s]
                    const rvy = this.vel[ki + 1] - this.vel[kj + 1];
                    const rvz = this.vel[ki + 2] - this.vel[kj + 2];
                    const vn  = rvx * nx + rvy * ny + rvz * nz;          // [m/s] normal component

                    if (vn < 0.0) {                                      // approaching: solve the pair
                        const e  = (-vn > REST_CUTOFF) ? this.restitution : 0.0;   // [-]
                        const jn = -(1.0 + e) * vn / (wi + wj);          // [kg*m/s] normal impulse

                        this.vel[ki]     += jn * nx * wi; this.vel[kj] -= jn * nx * wj;
                        this.vel[ki + 1] += jn * ny * wi; this.vel[kj + 1] -= jn * ny * wj;
                        this.vel[ki + 2] += jn * nz * wi; this.vel[kj + 2] -= jn * nz * wj;

                        // Coulomb friction: oppose sliding, capped by mu times the normal impulse.
                        const tx = rvx - vn * nx, ty = rvy - vn * ny, tz = rvz - vn * nz;  // [m/s] tangential rel. vel
                        const tl = Math.sqrt(tx * tx + ty * ty + tz * tz);
                        if (tl > 0.0) {
                            const jt = Math.min(tl / (wi + wj), this.friction * jn);       // [kg*m/s]
                            const s  = jt / tl;                                             // [-] per-(m/s) scale
                            this.vel[ki]     -= tx * s * wi; this.vel[kj] += tx * s * wj;
                            this.vel[ki + 1] -= ty * s * wi; this.vel[kj + 1] += ty * s * wj;
                            this.vel[ki + 2] -= tz * s * wi; this.vel[kj + 2] += tz * s * wj;
                        }
                    }

                    // Position-only de-penetration split by inverse mass: bounded, never adds velocity.
                    const corr = Math.max(rsum - d - SLOP_M, 0.0) * BETA;                  // [m]
                    if (corr > 0.0) {
                        const si = corr * wi / (wi + wj), sj = corr * wj / (wi + wj);      // [m]
                        this.pos[ki]     += nx * si; this.pos[kj] -= nx * sj;
                        this.pos[ki + 1] += ny * si; this.pos[kj + 1] -= ny * sj;
                        this.pos[ki + 2] += nz * si; this.pos[kj + 2] -= nz * sj;
                    }
                }
            }
        }

        snapshot() {
            return { time: this.time, steps: this.steps,
                     pos: Array.from(this.pos), vel: Array.from(this.vel) };
        }
    }

    return { World, G_STD, RHO_AIR, DT, EPS };
});
