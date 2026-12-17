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
        }

        setBody(i, p) {
            const k = i * 3;
            this.pos[k] = p.x; this.pos[k + 1] = p.y; this.pos[k + 2] = p.z;   // [m]
            this.vel[k] = p.vx; this.vel[k + 1] = p.vy; this.vel[k + 2] = p.vz; // [m/s]
            this.mass[i] = (p.mass !== undefined) ? p.mass : 1.0;              // [kg]
            this.area[i] = (p.area !== undefined) ? p.area : 0.0;              // [m^2]
            this.cd[i]   = (p.cd !== undefined) ? p.cd : 0.0;                  // [-]
            this.cl[i]   = (p.cl !== undefined) ? p.cl : 0.0;                  // [-]
            this.rad[i]  = (p.rad !== undefined) ? p.rad : 0.1;                // [m]
        }

        step() {
            const dt = this.dt, rho = this.rho, g = this.g;
            for (let i = 0; i < this.n; i++) {
                const k = i * 3;
                const vx = this.vel[k], vy = this.vel[k + 1], vz = this.vel[k + 2];

                const speed = Math.sqrt(vx * vx + vy * vy + vz * vz);          // [m/s]
                const q     = 0.5 * rho * speed * speed;                       // [Pa]
                const drag  = q * this.area[i] * this.cd;                      // [N]
                const lift  = q * this.area[i] * this.cl;                      // [N]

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
            this.time  += dt;                                                  // [s]
            this.steps += 1;                                                   // [-]
        }

        snapshot() {
            return { time: this.time, steps: this.steps,
                     pos: Array.from(this.pos), vel: Array.from(this.vel) };
        }
    }

    return { World, G_STD, RHO_AIR, DT, EPS };
});
