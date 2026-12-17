"""xc-testbed pseudo-physics kernel: deterministic, fixed-step, structure-of-arrays.

Design constraints (measured, see bundle FINDINGS.md section 4):
  * numpy rewards uniform work over bodies and punishes per-body Python, so state is SoA;
  * the game must be replayable bit-for-bit, because a session's pseudo-physics trace can
    become the driver for a real numerical study -- no wall-clock, no unseeded randomness;
  * every quantity carries SI units in comments (m, m/s, kg, s).

Aerodynamics use dynamic pressure q = 0.5*rho*|v|^2 [Pa] times reference area A [m^2],
so loads are F = q*A*C [N] with dimensionless coefficients C.
"""
from __future__ import annotations
import hashlib
import numpy as np

G_STD   = 9.80665      # [m/s^2] standard gravity
RHO_AIR = 1.225        # [kg/m^3] sea-level ISA density
DT      = 1.0 / 240.0  # [s] fixed physics step (240 Hz)


class World:
    """Fixed-step rigid-point-mass world with gravity, aero loads and ground contact."""

    def __init__(self, n: int, *, g: float = G_STD, rho: float = RHO_AIR,
                 restitution: float = 0.35, friction: float = 0.45, dt: float = DT):
        self.g           = float(g)            # [m/s^2]
        self.rho         = float(rho)          # [kg/m^3]
        self.restitution = float(restitution)  # [-]
        self.friction    = float(friction)     # [-]
        self.dt          = float(dt)           # [s]
        self.n           = int(n)
        self.time        = 0.0                 # [s] simulated time
        self.steps       = 0                   # [-] steps taken (replay anchor)
        self._alloc()

    def _alloc(self):
        z = lambda *s: np.zeros(s, dtype=np.float64)   # noqa: E731
        self.pos  = z(self.n, 3)     # [m]   position
        self.vel  = z(self.n, 3)     # [m/s] velocity
        self.mass = z(self.n)        # [kg]
        self.area = z(self.n)        # [m^2] reference aerodynamic area
        self.cd   = z(self.n)        # [-]   drag coefficient
        self.cl   = z(self.n)        # [-]   lift coefficient
        self.rad  = z(self.n)        # [m]   contact radius

    def set_state(self, i, pos, vel, mass=1.0, area=0.0, cd=0.0, cl=0.0, rad=0.1):
        """Author one body; units are SI as documented on the arrays."""
        self.pos[i]  = pos                                    # [m]
        self.vel[i]  = vel                                    # [m/s]
        self.mass[i] = mass                                   # [kg]
        self.area[i] = area                                   # [m^2]
        self.cd[i], self.cl[i] = cd, cl                       # [-]
        self.rad[i]  = rad                                    # [m]

    def step(self) -> None:
        """Advance one fixed step: semi-implicit (symplectic) Euler + contact impulse."""
        speed = np.linalg.norm(self.vel, axis=1)              # [m/s]
        q     = 0.5 * self.rho * speed**2                     # [Pa] dynamic pressure
        drag  = (q * self.area * self.cd)[:, None]            # [N]
        lift  = (q * self.area * self.cl)[:, None]            # [N]

        vhat = self.vel / np.maximum(speed, 1e-12)[:, None]   # [-] unit velocity
        side = np.cross(vhat, np.array([0.0, 1.0, 0.0]))      # lift axis (vertical-plane model)
        side /= np.maximum(np.linalg.norm(side, axis=1), 1e-12)[:, None]

        force = -drag * vhat + lift * side                    # [N] aero resultant
        force += self.mass[:, None] * np.array([0.0, -self.g, 0.0])   # [N] weight

        self.vel += (force / self.mass[:, None]) * self.dt    # [m/s]
        self.pos += self.vel * self.dt                        # [m]
        self._ground_contact()
        self.time += self.dt                                  # [s]
        self.steps += 1                                       # [-]

    def _ground_contact(self) -> None:
        """Resolve penetration with restitution and a Coulomb friction cap."""
        hit = self.pos[:, 1] < self.rad                       # ground test [m]
        if not hit.any():
            return
        vn = self.vel[hit, 1]                                 # [m/s] normal component
        self.pos[hit, 1] = self.rad[hit]                      # de-penetrate to contact
        self.vel[hit, 1] = -self.restitution * np.where(vn < 0.0, vn, 0.0)

        tangential   = self.vel[hit].copy()                   # [m/s]
        tangential[:, 1] = 0.0                                # keep only the plane component
        jn            = np.abs((1.0 + self.restitution) * vn)  # [m/s] normal impulse / unit mass
        vt            = np.linalg.norm(tangential, axis=1)     # [m/s]
        scale         = np.clip(1.0 - self.friction * jn / np.maximum(vt, 1e-12), 0.0, 1.0)[:, None]
        out           = self.vel[hit].copy()                   # [m/s] resolved velocity
        out[:, [0, 2]] = tangential[:, [0, 2]] * scale         # friction-limited tangential
        self.vel[hit]  = out

    def fingerprint(self) -> str:
        """Stable hash of state; two runs match iff the simulation is bit-reproducible."""
        h = hashlib.sha256()
        for a in (self.pos, self.vel):
            h.update(np.ascontiguousarray(a).tobytes())
        return h.hexdigest()[:16]


# --------------------------------------------------------------------------- #
#  self-checks: exact invariants rather than fuzzy tolerances                 #
# --------------------------------------------------------------------------- #
def _check_ballistic_exactness() -> bool:
    """Semi-implicit Euler has a KNOWN offset from the analytic solution.

    For constant acceleration, summing v after each update gives
        y_n = y_0 + v_0*t + 0.5*a*t^2 + 0.5*a*dt*t
    so the residual after removing that term must vanish to round-off -- a far
    stronger test than asserting closeness to the closed form.
    """
    w = World(1, restitution=0.0)
    w.set_state(0, pos=(0.0, 100.0, 0.0), vel=(0.0, 0.0, 0.0))   # [m], at rest [m/s]
    y0 = 100.0                                                    # [m]
    for _ in range(240):                                          # 1 s of flight
        w.step()
    t = w.time                                                    # [s]
    analytic = y0 - 0.5 * w.g * t**2                              # [m] free fall
    expected_bias = 0.5 * w.g * w.dt * t                          # [m] scheme offset
    residual = abs(w.pos[0, 1] - (analytic - expected_bias))      # [m]
    return residual < 1e-9                                        # round-off only


def _check_determinism() -> bool:
    """Identical inputs must produce identical state hashes across runs."""
    def run():
        w = World(8)
        rng = np.random.default_rng(20261215)                     # seeded: replayable
        for i in range(w.n):
            w.set_state(i, pos=rng.uniform(-5, 5, 3), vel=rng.uniform(-2, 2, 3),
                        mass=float(rng.uniform(1, 20)), area=float(rng.uniform(0.05, 1.0)),
                        cd=0.4, cl=0.2, rad=0.2)
        for _ in range(600):
            w.step()
        return w.fingerprint(), w.time
    a, b = run(), run()
    return a == b


def _check_contact_invariants() -> bool:
    """No body may end a step below ground, and friction must not add speed."""
    rng = np.random.default_rng(7)
    w = World(64, restitution=0.35, friction=0.45)
    for i in range(w.n):
        w.set_state(i, pos=(rng.uniform(-3, 3), rng.uniform(0.0, 2.0), rng.uniform(-3, 3)),
                    vel=(rng.uniform(-8, 8), rng.uniform(-12, 0.0), rng.uniform(-8, 8)),
                    mass=float(rng.uniform(1, 30)), area=0.1, cd=0.3, cl=0.0, rad=0.15)
    for _ in range(400):
        before = np.linalg.norm(w.vel[:, [0, 2]], axis=1)         # [m/s] tangential speed
        w.step()
        if (w.pos[:, 1] < w.rad - 1e-9).any():
            return False                                          # penetration occurred
        after = np.linalg.norm(w.vel[:, [0, 2]], axis=1)          # [m/s]
        touching = w.pos[:, 1] <= w.rad + 1e-12
        if (after[touching] > before[touching] + 1e-9).any():
            return False                                          # friction amplified motion
    return True


if __name__ == "__main__":
    checks = (("ballistic exactness (scheme offset removed)", _check_ballistic_exactness),
              ("determinism / replayable fingerprint",        _check_determinism),
              ("contact: no penetration, friction is dissipative", _check_contact_invariants))
    failed = 0
    for name, fn in checks:
        ok = fn()
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        failed += not ok
    print("xc-testbed physics kernel: " + ("ALL CHECKS PASSED" if not failed else f"{failed} FAILED"))
    raise SystemExit(1 if failed else 0)
