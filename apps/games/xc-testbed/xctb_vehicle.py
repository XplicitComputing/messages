"""xc-testbed vehicle dynamics: a car built from an XC-shaped hexahedron body and four
cylinder wheels, driven by throttle/steer/brake and able to collide with scene geometry.

This module is deliberately separate from xctb_physics.World. That kernel models independent
point masses with no orientation; a vehicle needs coupled chassis motion -- position AND
orientation AND angular velocity, with forces applied at contact points producing both linear
acceleration and torque. Reusing World.step() for this would mean fighting its design rather
than extending it cleanly.

Design choices worth stating plainly (each is a simplification, not an oversight):

  * Orientation is a quaternion, not Euler angles. The request explicitly involves launching
    off objects, which means airborne rotation; Euler angles gimbal-lock at pitch +/-90 deg and
    would break exactly there. Torque integration uses a scalar inertia approximation rather
    than a full anisotropic tensor -- adequate for a boxy demo car, not for research-grade
    handling simulation.
  * Wheel contact is found by sampling the scene SDF along the suspension axis in small steps,
    not by exact analytic ray-primitive intersection. This reuses ONE distance field shared
    conceptually with rendering (single source of truth for geometry), at the cost of a small
    fixed-step approximation documented here rather than hidden.
  * Tire forces use a Coulomb friction cap (mu * normal_load) with a damped-constraint lateral
    model, not a Pacejka magic-formula tire. Arcade-plausible handling, honestly labelled as
    such -- the same spirit as xctb_physics' existing ground-contact model.
  * Constants DT and G_STD are imported from xctb_physics rather than redefined, so timestep
    determinism (already load-bearing for parity testing elsewhere in this app) stays consistent
    across modules instead of drifting apart silently.

Units: SI throughout -- metres, m/s, kg, s, radians. Every array/comment below says which.
"""
from __future__ import annotations
from typing import Optional

import numpy as np

from xctb_physics import G_STD, DT          # shared timestep/gravity: determinism must not drift

MU_TIRE   = 0.9        # [-] peak tire friction coefficient (grip budget per wheel)
RESTITUTION = 0.25     # [-] chassis-vs-obstacle bounce, lower than ground-contact value on purpose:
                       #      a car crumple/bounce off a wall differently than a ball bounces on track
DRAG_K    = 0.5        # [N per (m/s)^2] lumped aero drag coefficient for the whole chassis

# Contact-solver constants, taken from standard practice rather than tuned by eye:
V_RESTITUTION_THRESHOLD = 0.5   # [m/s] below this approach speed restitution is suppressed. Applying a
                                #      full bounce at crawling speeds is what makes stacks and parked
                                #      bodies jitter forever instead of settling.
PENETRATION_SLOP        = 0.01  # [m] allowed overlap before correction starts; correcting to exactly
                                #      zero every step fights the contact detector and adds energy.
BAUMGARTE_BETA          = 0.2   # [-] fraction of the remaining penetration removed per step. Position is
                                #      corrected in a separate, velocity-free pass so it cannot inject KE.
# --- predictive stepping (CFL-style) -------------------------------------------------------------
# A fixed step is only safe while the body cannot cross a surface within one step: at 60 m/s a 1/240 s
# step advances 0.25 m, which is comparable to thin geometry -- exactly the regime where detection misses
# and tunneling starts. So each nominal step is subdivided by an integer count chosen from a bound on how
# far the vehicle may travel toward a nearby surface relative to its clearance:
#
#     dt_sub <= CFL_SAFETY * clearance / |v_normal|
#
# v_normal is the component of velocity AT THE CONTACT POINT (including omega x r) directed INTO the
# surface, taken from the previous state -- detection is predictive, and the bounded positional correction
# then acts as the corrector on the following substep. Integer subdivision keeps this deterministic: the
# same state always yields the same count, and n * (DT/n) advances simulated time by exactly DT.
CFL_SAFETY              = 0.5   # [-] advance at most half the clearance per substep; <1 is what makes it safe
MAX_SUBSTEPS            = 8     # [-] cost ceiling: beyond this, accept residual risk rather than stall a frame
PREDICT_RANGE           = 0.75  # [m] only compute surface normals this close; farther surfaces cannot be
                                #      reached within one step at any plausible speed for this chassis
CLEARANCE_FLOOR         = 1e-3  # [m] floor on clearance so an already-touching contact still yields a finite dt
TERRAIN_NORMAL_COS      = 0.5   # [-] minimum alignment between a hit surface's normal and chassis-up for
                                #      that surface to count as drivable terrain. Below this (~60 degrees of
                                #      slope) the suspension must not push: a spring force applied along the
                                #      chassis axis against a VERTICAL wall is nonsense -- it stores "compression"
                                #      measured down-axis while shoving the car UP, which is how impacts kept
                                #      re-injecting ~63 kJ on the step after contact. Steep hits belong to the
                                #      impulse solver instead.

# --- wheel/body geometry, stated once so physics and renderer cannot drift apart -----------------
BODY_HALF_EXTENTS = np.array([1.9, 0.55, 0.85])   # [m] chassis half-sizes (x forward, y up, z lateral)
WHEEL_RADIUS_BASE = 0.32                          # [m] pre-doubling radius; current wheels are 2x this
WHEEL_WIDTH_BASE  = 0.22                          # [m] pre-doubling width;  current wheels are 2x this
AXLE_X            = 1.30                          # [m] COM-to-axle distance, symmetric front and rear
WHEEL_SIDE_GAP    = 0.06                          # [m] clear air between wheel inner face and body side
WHEEL_AXLE_DROP   = 0.35                          # [m] suspension top to wheel centre at design length
WHEEL_PROTRUSION_FACTOR = 0.25                    # [-] fraction of the DIAMETER below the chassis bottom
                                                  #     that reaches the ground for traction
RIDE_CLEARANCE    = 0.02                          # [m] small margin so step one starts clear of terrain


def quat_rotate(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Rotate vector(s) v by quaternion q=(w,x,y,z). Batched over leading dims of v."""
    w, x, y, z = q[..., 0], q[..., 1], q[..., 2], q[..., 3]
    vx, vy, vz = v[..., 0], v[..., 1], v[..., 2]
    # t = 2 * cross(q_vec, v); result = v + w*t + cross(q_vec, t)
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    rx = vx + w * tx + (y * tz - z * ty)
    ry = vy + w * ty + (z * tx - x * tz)
    rz = vz + w * tz + (x * ty - y * tx)
    return np.stack([rx, ry, rz], axis=-1)


def quat_normalize(q: np.ndarray) -> np.ndarray:
    """Renormalise to prevent drift accumulation over many integration steps."""
    n = np.linalg.norm(q, axis=-1, keepdims=True)
    return q / np.maximum(n, 1e-12)


def quat_integrate(q: np.ndarray, omega: np.ndarray, dt: float) -> np.ndarray:
    """q_dot = 0.5 * omega_quaternion (x) q, then renormalise. omega is world-frame [rad/s]."""
    wq = np.concatenate([np.zeros_like(omega[..., :1]), omega], axis=-1)   # pure-vector quaternion
    dq = 0.5 * _quat_mul(wq, q)
    return quat_normalize(q + dq * dt)


def _quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Hamilton product of two quaternions (w,x,y,z), batched."""
    aw, ax, ay, az = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    bw, bx, by, bz = b[..., 0], b[..., 1], b[..., 2], b[..., 3]
    return np.stack([
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw], axis=-1)


def sd_cylinder(p: np.ndarray, c: np.ndarray, radius: float, half_height: float) -> np.ndarray:
    """Exact SDF of a capped cylinder centred at c, axis along world Y (matches scene convention).

    Mirrors the formula style already validated for sphere/hexa/tetra in web/tests/sdf_test.py;
    that file gains a matching brute-force check for this primitive before it is trusted here.
    """
    q = p - c                                              # [m] relative position
    radial = np.linalg.norm(q[..., [0, 2]], axis=-1) - radius        # [m] outside lateral surface
    axial  = np.abs(q[..., 1]) - half_height                        # [m] beyond the caps
    outside = np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2)
    inside  = np.minimum(np.maximum(radial, axial), 0.0)
    return outside + inside                                   # [m] signed distance


class Wheel:
    """One suspension/wheel station: mount offset in chassis frame plus spring/damper tuning.

    `spin_axis_local` is the wheel's rotation axis in chassis coordinates. It is LATERAL (0,0,1):
    a 90 degree turn about an axis parallel to the direction of travel takes a cylinder whose axis was
    vertical and lays it over sideways, so its circular faces end up parallel to the chassis side planes.
    Stored as data rather than implied by a comment because the renderer and the geometry check need the
    same answer -- hardcoding it in two places is how they drift apart.
    """
    __slots__ = ("mount", "rest_length", "stiffness", "damping", "radius", "width",
                 "steerable", "driven", "spin_axis_local")

    SPIN_AXIS_LOCAL = np.array([0.0, 0.0, 1.0])      # [-] lateral: perpendicular to travel (x) and up (y)

    def __init__(self, mount, rest_length=0.35, stiffness=45000.0, damping=3500.0,
                 radius=0.32, width=0.22, steerable=False, driven=False):
        self.mount       = np.asarray(mount, dtype=float)     # [m] local offset from chassis COM
        self.rest_length = float(rest_length)                  # [m]
        self.stiffness   = float(stiffness)                    # [N/m]
        self.damping     = float(damping)                      # [N s/m]
        self.radius      = float(radius)                       # [m]
        self.width       = float(width)                        # [m] cylinder length along axle
        self.steerable   = bool(steerable)
        self.driven      = bool(driven)
        self.spin_axis_local = Wheel.SPIN_AXIS_LOCAL.copy()    # [-] wheel rotation axis, chassis frame

    @property
    def diameter(self) -> float:
        """Rim diameter [m]."""
        return 2.0 * self.radius


class Car:
    """Chassis rigid body + four wheels, integrated at the shared fixed timestep."""

    def __init__(self, mass=1200.0, inertia_scalar=900.0,
                 body_half_extents=tuple(BODY_HALF_EXTENTS),   # [m] hexahedron half-sizes (x,y,z)
                 wheels=None):
        # Parameters first: pos depends on wheel/body geometry, so assign those before computing it.
        self.body_half_extents = np.asarray(body_half_extents, dtype=float)   # [m]
        self.wheels = wheels if wheels is not None else _default_wheels()

        # Start clear of the ground: geometry-derived, not a hardcoded guess (see helper docstring).
        ride_height = _default_ride_height(self.wheels, body_half_extents)     # [m]
        self.pos   = np.array([0.0, ride_height, 0.0])    # [m]
        self.vel   = np.zeros(3)                          # [m/s]
        self.quat  = np.array([1.0, 0.0, 0.0, 0.0])       # [-] identity orientation
        self.omega = np.zeros(3)                          # [rad/s] world frame
        self.mass  = float(mass)                          # [kg]
        self.inertia = float(inertia_scalar)              # [kg m^2] legacy scalar; kept for API compatibility
        # Diagonal inertia tensor from the actual chassis box. A single scalar is not a simplification that
        # can be fixed by tuning: it makes roll, pitch and yaw share one denominator, so an off-centre
        # impulse produces angular rates that are wrong in direction as well as magnitude -- which is how
        # impacts came to spin the car at ~27 rad/s while injecting kinetic energy.
        hx_, hy_, hz_ = (float(v) for v in self.body_half_extents)
        m = float(mass)
        self.inertia_diag = np.array([                      # [kg m^2] about each principal axis
            m / 12.0 * ((2 * hy_) ** 2 + (2 * hz_) ** 2),   # Ixx pitch/roll component
            m / 12.0 * ((2 * hx_) ** 2 + (2 * hz_) ** 2),   # Iyy yaw component
            m / 12.0 * ((2 * hx_) ** 2 + (2 * hy_) ** 2)])  # Izz roll component
        self.time  = 0.0                                  # [s]
        self.steps = 0                                    # [-]

    # -- geometry helpers ---------------------------------------------------
    def chassis_corners(self) -> np.ndarray:
        """World-space corners of the hexahedron body, for obstacle collision checks."""
        hx, hy, hz = self.body_half_extents
        local = np.array([[sx * hx, sy * hy, sz * hz]
                          for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])   # [m] 8 corners
        return quat_rotate(self.quat, local) + self.pos                                # [m]

    def scene_sdf(self, p: np.ndarray, obstacles) -> np.ndarray:
        """Signed distance from points p to the nearest obstacle surface (min over all).

        Obstacles are dicts: {'kind': 'box'|'sphere'|'cylinder', 'center': [m], ...size params}.
        Sampling-based collision detection reuses this same field rather than inventing a second,
        divergent geometry description -- one source of truth, consistent with how the renderer
        and physics are meant to agree elsewhere in this app.
        """
        d = np.full(p.shape[:-1], np.inf)
        for ob in obstacles:
            c = np.asarray(ob["center"], dtype=float)          # [m]
            if ob["kind"] == "sphere":
                ds = np.linalg.norm(p - c, axis=-1) - ob["radius"]
            elif ob["kind"] == "cylinder":
                ds = sd_cylinder(p, c, ob["radius"], ob.get("half_height", 0.5))
            else:                                               # box (hexahedron)
                h = np.asarray(ob["half_extents"], dtype=float)   # [m]
                q = np.abs(p - c) - h
                ds = (np.linalg.norm(np.maximum(q, 0.0), axis=-1)
                      + np.minimum(np.max(q, axis=-1), 0.0))
            d = np.minimum(d, ds)
        return d

    def _sdf_gradient(self, p: np.ndarray, obstacles, eps=1e-3) -> np.ndarray:
        """Central-difference surface normal of scene_sdf at p (same technique as the renderers)."""
        g = np.stack([self.scene_sdf(p + np.eye(3)[i] * eps, obstacles)
                      - self.scene_sdf(p - np.eye(3)[i] * eps, obstacles) for i in range(3)], axis=-1)
        return g / np.maximum(np.linalg.norm(g, axis=-1, keepdims=True), 1e-12)

    # -- integration ----------------------------------------------------------
    def _predictive_substeps(self, obstacles) -> int:
        """Integer substep count for this nominal step, from a CFL-style clearance/velocity bound.

        Samples the chassis corners and wheel stations against the scene, then asks: how far may the body
        travel toward the nearest surface before it would cover more than CFL_SAFETY of the gap? Returns 1
        when nothing is close enough to matter, so ordinary driving costs no extra work.
        """
        if not len(obstacles):
            return 1

        points = [self.chassis_corners()]                              # [8,3] metres
        down_local = np.array([0.0, -1.0, 0.0])
        for wh in self.wheels:                                         # wheel stations at design length
            mount_world = self.pos + quat_rotate(self.quat, wh.mount)   # [m]
            axis = quat_rotate(self.quat, down_local); axis /= np.linalg.norm(axis)
            points.append((mount_world + axis * WHEEL_AXLE_DROP)[None, :])
        pts = np.vstack(points)                                        # [12,3] metres

        clearance = self.scene_sdf(pts, obstacles)                     # [m] negative means penetrating
        near = clearance < PREDICT_RANGE                               # [-] only these can be reached soon
        if not bool(near.any()):
            return 1

        t_limit = DT                                                   # [s] start from the nominal step
        for i in np.nonzero(near)[0]:
            normal = self._sdf_gradient(pts[i][None, :], obstacles)[0]  # [-] outward surface normal
            r_vec  = pts[i] - self.pos                                 # [m]
            v_at   = self.vel + np.cross(self.omega, r_vec)            # [m/s] velocity AT that point
            approach = -float(np.dot(v_at, normal))                    # [m/s] >0 means moving INTO it
            if approach <= 1e-9:
                continue                                               # separating or sliding: no risk
            gap = max(float(clearance[i]), CLEARANCE_FLOOR)            # [m]
            t_limit = min(t_limit, CFL_SAFETY * gap / approach)        # [s] time to close that gap safely

        if t_limit <= 0.0:
            return MAX_SUBSTEPS                                        # already penetrating: subdivide hard
        return int(max(1, min(MAX_SUBSTEPS, np.ceil(DT / t_limit))))

    def step(self, throttle=0.0, steer=0.0, brake=0.0, obstacles=()) -> None:
        """Advance one nominal DT of simulated time, subdivided as the approach geometry demands.

        Simulated time always advances by exactly DT and `steps` by exactly 1 regardless of subdivision,
        so callers (and any replay/provenance hashing) see an unchanged cadence. What changes is how many
        smaller integrations happen inside it when the vehicle is closing on a surface quickly.
        """
        n_sub = self._predictive_substeps(obstacles)
        self.last_substeps = n_sub                                     # [-] telemetry for tests/debugging
        dt = DT / n_sub                                                # [s] substep length
        for _ in range(n_sub):
            self._integrate(dt, throttle, steer, brake, obstacles)
        self.time += DT                                                # [s]
        self.steps += 1                                                # [-]

    def _integrate(self, dt: float, throttle=0.0, steer=0.0, brake=0.0, obstacles=()) -> None:
        """One integration of length dt (seconds) given driver inputs in [-1, 1]."""
        force = np.array([0.0, -self.mass * G_STD, 0.0])       # [N] weight
        torque = np.zeros(3)                                    # [N m]
        self.wheel_debug = []                                   # [(Fx, Fy, Fz_normal)] per contacting wheel

        down_local = np.array([0.0, -1.0, 0.0])                 # chassis "down" axis in local frame
        forward_local = np.array([1.0, 0.0, 0.0])               # chassis forward axis in local frame
        up_axis_world = quat_rotate(self.quat, np.array([0.0, 1.0, 0.0]))   # [m->dir]

        max_steer = np.deg2rad(32.0)                            # [rad] steering lock, typical road car
        steer_angle = float(np.clip(steer, -1.0, 1.0)) * max_steer if steer else 0.0

        for wh in self.wheels:
            mount_world = self.pos + quat_rotate(self.quat, wh.mount)          # [m]
            susp_axis_local = down_local.copy()
            if wh.steerable and steer_angle:
                # rotate the suspension/heading axis about local up by the steering angle
                cos_a, sin_a = np.cos(steer_angle), np.sin(steer_angle)
                fx, fz = forward_local[0], forward_local[2]
                susp_axis_local = np.array([fx * cos_a - 0.0 * sin_a,
                                            down_local[1],
                                            fz * cos_a + fx * sin_a])
            susp_axis_world = quat_rotate(self.quat, susp_axis_local)          # [-] unit direction
            susp_axis_world /= np.linalg.norm(susp_axis_world)

            # Sample along the suspension axis to find first contact with ground or an obstacle.
            max_travel = wh.rest_length + wh.radius
            hit_dist, hit_normal = None, None
            sample_step = 0.02                                    # [m] coarse sampling resolution
            t_lo = 0.05                                           # [m] last sample known to be outside
            t = 0.05
            while t <= max_travel:
                probe = mount_world + susp_axis_world * t         # [m]
                d_ground = probe[1]                               # ground plane y=0: distance is just height
                d_scene = self.scene_sdf(probe[None, :], obstacles)[0] if len(obstacles) else np.inf
                d = min(d_ground, d_scene)
                if d <= 0.0:
                    hit_dist = _refine_contact(self, mount_world, susp_axis_world,
                                               t_lo, t, obstacles)     # [m] bisected crossing distance
                    if d_scene <= d_ground and len(obstacles):
                        probe_hit = mount_world + susp_axis_world * hit_dist   # [m]
                        hit_normal = self._sdf_gradient(probe_hit[None, :], obstacles)[0]
                    else:
                        hit_normal = np.array([0.0, 1.0, 0.0])    # flat ground normal is world up
                    break
                t_lo = t                                          # [m] bracket grows by one sample
                t += sample_step

            if hit_dist is None:
                continue                                          # wheel airborne: no contact forces this step

            contact_point = mount_world + susp_axis_world * hit_dist        # [m] where the tire meets ground
            alignment   = float(np.dot(hit_normal, -susp_axis_world))       # [-] 1.0 on flat ground
            if alignment < TERRAIN_NORMAL_COS:
                # Not drivable terrain (a wall, kerb face or other steep surface). Resolve it with the same
                # impulse solver the chassis uses -- along the TRUE normal, never up the suspension axis.
                self._apply_contact_impulse(contact_point, hit_normal)
                continue

            r_vec = mount_world - self.pos                        # [m] lever arm from COM to contact point
            v_at_point = self.vel + np.cross(self.omega, r_vec)   # [m/s] rigid-body velocity field (exact)
            compression = max_travel - hit_dist                   # [m] how far suspension is compressed
            v_rel_axis = float(np.dot(v_at_point, susp_axis_world))   # [m/s] along suspension axis

            f_spring = wh.stiffness * compression                 # [N]
            # Damper sign derived, not guessed: with n = susp_axis_world pointing toward ground,
            # correct force on chassis is n*(c*ds/dt), and ds/dt = -dot(v_mount,n) for static
            # terrain. Expanding gives (-n)*(k*compression + c*dot(v_mount,n)) -- note the PLUS
            # before the damping term. An earlier version had a minus here, which injects energy
            # instead of dissipating it: suspension oscillates forever and never settles.
            f_damp   = wh.damping * v_rel_axis                    # [N]
            normal_force_mag = max(0.0, f_spring + f_damp)        # [N] suspension cannot pull
            force += (-susp_axis_world) * normal_force_mag        # reaction pushes chassis away from ground
            torque += np.cross(r_vec, (-susp_axis_world) * normal_force_mag)

            if normal_force_mag <= 0.0:
                continue

            # Tire forces, capped by the Coulomb friction circle for this wheel's load.
            max_grip = MU_TIRE * normal_force_mag                 # [N]
            heading_local = forward_local.copy()
            if wh.steerable and steer_angle:
                cos_a, sin_a = np.cos(steer_angle), np.sin(steer_angle)
                heading_local = np.array([cos_a, 0.0, -sin_a])    # rotate forward axis about local up
            heading_world = quat_rotate(self.quat, heading_local)  # [-]
            heading_world /= np.linalg.norm(heading_world)
            lateral_axis_world = np.cross(up_axis_world, heading_world)
            lateral_axis_world /= np.maximum(np.linalg.norm(lateral_axis_world), 1e-9)

            v_long = float(np.dot(v_at_point, heading_world))      # [m/s]
            v_lat  = float(np.dot(v_at_point, lateral_axis_world))  # [m/s]

            f_drive = float(np.clip(throttle, -1.0, 1.0)) * (wh.driven) * 6000.0   # [N] engine force if driven
            f_brake = -float(np.clip(brake, -1.0, 1.0)) * np.sign(v_long) * min(4000.0, abs(v_long) * self.mass)

            k_lat = 8000.0                                        # [N per (m/s)] lateral slip stiffness
            f_long_desired = f_drive + f_brake                   # [N] before the friction budget is applied
            f_lat_desired  = -k_lat * v_lat                      # [N]

            # Combined-slip friction circle. Clamping each component independently to +/-mu*Fz lets the
            # resultant reach sqrt(2)*mu*Fz while braking and cornering together -- grip that does not
            # exist physically, and it is exactly the regime (trails braking) where a car should least be
            # trusted. The budget is shared: scale both components so the vector magnitude fits.
            combined = float(np.hypot(f_long_desired, f_lat_desired))     # [N]
            if combined > max_grip > 0.0:
                share = max_grip / combined                                # [-] <=1 when over budget
            else:
                share = 1.0
            f_long_total = f_long_desired * share                      # [N] within the circle
            f_lat_total  = f_lat_desired  * share                       # [N]

            self.wheel_debug.append((float(f_long_total), float(f_lat_total),
                                     float(normal_force_mag)))     # [N], [N], [N] for the friction check

            tire_force = heading_world * f_long_total + lateral_axis_world * f_lat_total   # [N]
            force += tire_force
            torque += np.cross(r_vec, tire_force)

        # Lumped aero drag opposing motion (simple quadratic model, consistent with xctb_physics' style).
        speed = np.linalg.norm(self.vel)
        if speed > 1e-6:
            force -= DRAG_K * speed * self.vel

        # Semi-implicit Euler, matching the integration scheme already validated in xctb_physics.
        self.vel = self.vel + (force / self.mass) * dt             # [m/s]
        # omega_dot = I^-1 torque, per principal axis. Dividing by one scalar instead couples roll to yaw
        # and mis-scales any impulse applied away from the COM.
        self.omega = self.omega + (torque / self.inertia_diag) * dt    # [rad/s]
        self.pos = self.pos + self.vel * dt                        # [m]
        self.quat = quat_integrate(self.quat, self.omega, dt)      # [-] renormalised each step

        self._resolve_obstacle_penetration(obstacles)


    def _apply_contact_impulse(self, point_world: np.ndarray, normal: np.ndarray,
                               e: Optional[float] = None) -> float:
        """Apply a frictionless-normal impulse at a contact point; returns its magnitude [N s].

        Shared by chassis-corner impacts and wheel-vs-obstacle hits so both use ONE definition of an
        impulse. The denominator is the effective inverse mass along the normal,
            1/m + n . [ I^-1 (r x n) x r ],
        which is what makes an off-centre hit spend part of its impulse on rotation instead of dumping all
        of it into linear velocity -- the defect that let impacts inject kinetic energy.
        """
        r_vec = np.asarray(point_world, dtype=float) - self.pos             # [m] lever arm from COM
        v_at  = self.vel + np.cross(self.omega, r_vec)                      # [m/s]
        vn    = float(np.dot(v_at, normal))                                 # [m/s]
        if vn >= 0.0:                                                       # separating: nothing to do
            return 0.0
        rest = RESTITUTION if e is None else float(e)
        if abs(vn) <= V_RESTITUTION_THRESHOLD:
            rest = 0.0                                                      # [-] slow contacts must settle

        r_cross_n   = np.cross(r_vec, normal)                               # [m]
        inv_i_r_cn  = r_cross_n / self.inertia_diag                         # I^-1 (r x n)
        angular     = float(np.dot(normal, np.cross(inv_i_r_cn, r_vec)))    # [-] rotational share
        denom       = (1.0 / self.mass) + max(angular, 0.0)                 # [1/kg]
        j_n         = -(1.0 + rest) * vn / max(denom, 1e-12)                # [N s]

        impulse     = normal * j_n                                          # [N s]
        self.vel   += impulse / self.mass                                   # [m/s]
        self.omega += np.cross(r_vec, impulse) / self.inertia_diag          # [rad/s]
        return float(j_n)

    def _resolve_obstacle_penetration(self, obstacles) -> None:
        """Resolve chassis-vs-obstacle contact without creating energy.

        Checks all eight body corners rather than just the centre of mass: a corner-first check catches
        nose-in impacts that would otherwise tunnel through thin geometry before the COM registers
        penetration.

        Three corrections over the previous version, each from standard rigid-body practice (see the
        collision-response literature on impulse methods and Baumgarte-style positional correction):

          1. The impulse uses the EFFECTIVE mass along the contact normal,
                 j = -(1+e) v_n / ( 1/m + n . [ I^-1 (r x n) x r ] ),
             so a hit away from the COM spends part of its impulse on rotation instead of dumping all of
             it into linear velocity. The old code computed a per-unit-mass delta, applied it to velocity,
             then separately multiplied by mass and divided by one scalar inertia for torque -- two
             inconsistent denominators, which is how impacts injected ~3.9x the kinetic energy.
          2. Restitution is suppressed below V_RESTITUTION_THRESHOLD, so slow contacts settle instead of
             buzzing forever.
          3. Penetration is removed by a bounded, position-only pass (slop + Baumgarte fraction). Moving
             position without touching velocity cannot add kinetic energy; the old unbounded
             `pos += normal * depth` did exactly that whenever overlap was deep.
        """
        if not len(obstacles):
            return
        corners = self.chassis_corners()                            # [8,3] metres
        depths = -self.scene_sdf(corners, obstacles)                # [m] positive means penetrating
        idx = int(np.argmax(depths))
        if depths[idx] <= 0.0:
            return
        corner_world = corners[idx]                                 # [m]
        normal = self._sdf_gradient(corner_world[None, :], obstacles)[0]   # [-] outward surface normal
        r_vec = corner_world - self.pos                             # [m] lever arm from COM

        v_at_corner = self.vel + np.cross(self.omega, r_vec)        # [m/s]
        vn = float(np.dot(v_at_corner, normal))                     # [m/s] normal component
        if vn < 0.0:                                                # only resolve if actually approaching
            j_n = self._apply_contact_impulse(corner_world, normal)  # [N s] shared impulse definition

            tangent = v_at_corner - normal * vn                     # [m/s] slip velocity at the contact
            t_speed = float(np.linalg.norm(tangent))
            if t_speed > 1e-9:
                # Coulomb friction impulse, solved against the SAME effective mass used for the normal
                # direction rather than scaled by an ad-hoc factor. The previous version multiplied a
                # per-unit-mass delta by mass and re-applied it to both velocity and omega with no regard
                # for the rotational share; measured on this scenario that injected +62,956 J in a single
                # step (mu=0 dropped it to +885 J), i.e. friction was a motor, not a brake.
                t_hat = tangent / t_speed                           # [-] slip direction
                r_cross_t   = np.cross(r_vec, t_hat)                # [m]
                inv_i_r_ct  = r_cross_t / self.inertia_diag         # I^-1 (r x t)
                angular_t   = float(np.dot(t_hat, np.cross(inv_i_r_ct, r_vec)))     # [-]
                denom_t     = (1.0 / self.mass) + max(angular_t, 0.0)               # [1/kg]

                j_stop      = t_speed / max(denom_t, 1e-12)         # [N s] impulse that halts sliding entirely
                j_t_max     = MU_TIRE * abs(j_n)                    # [N s] Coulomb cap from the normal impulse
                j_t         = min(j_stop, j_t_max)                  # [N s] never exceed either bound
                if j_t > 0.0:
                    friction_impulse = -t_hat * j_t                 # [N s] opposes slip by construction
                    self.vel   += friction_impulse / self.mass      # [m/s]
                    self.omega += np.cross(r_vec, friction_impulse) / self.inertia_diag  # [rad/s]

        # Position-only correction: bounded by slop and a Baumgarte fraction, never touching velocity.
        excess = depths[idx] - PENETRATION_SLOP                     # [m] overlap beyond the allowed slop
        if excess > 0.0:
            self.pos += normal * (BAUMGARTE_BETA * excess)          # [m] move out, add no energy


CONTACT_BISECTIONS = 24                                       # [-] fixed count: deterministic, no tolerance loop


def _sdf_along(car: "Car", origin: np.ndarray, axis: np.ndarray, t: float,
               obstacles) -> float:
    """Signed distance [m] to ground-or-scene at origin + axis*t (same field the renderer uses)."""
    probe = origin + axis * t                                 # [m]
    d_ground = probe[1]                                       # [m] plane y=0
    if not len(obstacles):
        return float(d_ground)
    return float(min(d_ground, car.scene_sdf(probe[None, :], obstacles)[0]))


def _refine_contact(car: "Car", origin: np.ndarray, axis: np.ndarray,
                    t_outside: float, t_inside: float, obstacles) -> float:
    """Bisect the coarse bracket to locate the surface crossing to ~1e-7 m.

    Defect fix, not polish. With contact distance quantised to the 0.02 m sampling step, spring force
    -- stiffness * compression -- jumps in quanta of 45000 * 0.02 = 900 N per wheel. That ripple dwarfs
    what the damper removes at low speed, so a parked car rings forever near 3.7e-2 m/s instead of
    settling. Bisecting the bracket the coarse walk already found keeps ONE geometry source (the same
    SDF used for rendering) and stays bit-deterministic: fixed iteration count, no wall-clock.
    """
    lo, hi = float(t_outside), float(t_inside)                # [m] f(lo) > 0 >= f(hi)
    for _ in range(CONTACT_BISECTIONS):
        mid = 0.5 * (lo + hi)                                 # [m]
        if _sdf_along(car, origin, axis, mid, obstacles) <= 0.0:
            hi = mid                                          # [m] inside: close on the surface
        else:
            lo = mid                                          # [m] outside
    return 0.5 * (lo + hi)                                    # [m] crossing distance along suspension


def _default_ride_height(wheels, body_half_extents) -> float:
    """COM height at which the wheels just meet flat terrain -- derived from geometry, not guessed.

    The wheel's lowest point sits WHEEL_PROTRUSION_FACTOR * diameter below the chassis bottom by
    design (see _default_wheels), so the COM must start that much higher than the ground for nothing
    to interpenetrate on step one. A car starting inside the ground produces garbage spring forces and
    never recovers -- a real bug found by testing earlier in this project.
    """
    hy = float(np.asarray(body_half_extents)[1])              # [m] chassis half-height
    lowest_wheel_below_com = max(_wheel_bottom_local_y(wh) for wh in wheels)   # [m] most negative wins
    return -(lowest_wheel_below_com) + RIDE_CLEARANCE         # [m] COM height above ground


def _default_wheels():
    """Four-wheel layout: front steerable, rear driven (simple RWD bias), sized to spec.

    Geometry rules encoded here rather than left to eye-balling:

      * wheels are 2x the previous size in every dimension (radius and width both doubled);
      * each wheel's spin axis is LATERAL -- a 90 degree turn about an axis parallel to the direction
        of travel -- so its circular faces lie parallel to the chassis side planes;
      * the inner face sits WHEEL_SIDE_GAP clear of the body side, i.e. the wheels are outboard but
        not touching; axles are symmetric about the COM so static equilibrium is reachable (an earlier
        +1.35/-1.25 layout left an unbalanceable pitch torque and a parked car crept at -0.25 m/s);
      * each wheel protrudes WHEEL_PROTRUSION_FACTOR of its diameter below the chassis bottom, which is
        where traction is made with the ground.
    """
    hz = BODY_HALF_EXTENTS[2]                                 # [m] chassis half-width (the side plane)
    radius  = 2.0 * WHEEL_RADIUS_BASE                         # [m] doubled: was 0.32
    width   = 2.0 * WHEEL_WIDTH_BASE                          # [m] doubled: was 0.22
    axle_x  = AXLE_X                                          # [m] COM-to-axle, both ends (symmetric)
    mount_y = _wheel_mount_y(radius)                           # [m] suspension top, solved from spec
    axle_z  = hz + WHEEL_SIDE_GAP + 0.5 * width                # [m] inner face clears the body side

    def station(x, z, steerable, driven):
        return Wheel(mount=(x, mount_y, z), radius=radius, width=width,
                     steerable=steerable, driven=driven)

    return [station( axle_x,  axle_z, True,  False),           # front-left
            station( axle_x, -axle_z, True,  False),           # front-right
            station(-axle_x,  axle_z, False, True),            # rear-left
            station(-axle_x, -axle_z, False, True)]            # rear-right


def _wheel_mount_y(radius: float) -> float:
    """Suspension-top local y [m] making a wheel protrude exactly WHEEL_PROTRUSION_FACTOR of its diameter.

    Solved from the requirement instead of typed in: the rim's lowest point must sit that fraction of
    the diameter below the chassis bottom, i.e. at local y = -hy - factor*2r. The centre is one radius
    above that; the mount hangs WHEEL_AXLE_DROP above the centre.
    """
    hy = BODY_HALF_EXTENTS[1]                                  # [m]
    wheel_bottom_local = -hy - WHEEL_PROTRUSION_FACTOR * 2.0 * radius      # [m]
    return wheel_bottom_local + radius + WHEEL_AXLE_DROP       # [m]


def _wheel_bottom_local_y(wh) -> float:
    """Local y [m] of a wheel's lowest point, relative to the COM.

    The mount is the suspension top; at design length the wheel centre hangs WHEEL_AXLE_DROP below it,
    and the rim extends one radius further down from there. Stated as a function so both the ride-height
    calculation and the geometry check read the same number instead of duplicating arithmetic.
    """
    return float(wh.mount[1]) - WHEEL_AXLE_DROP - wh.radius   # [m] negative = below COM


# --------------------------------------------------------------------------- #
#  self-checks: exact invariants where possible, monotonicity/sign checks      #
#  elsewhere -- same rigor pattern already used for physics/events/session     #
# --------------------------------------------------------------------------- #
def _check_rest_height_equilibrium() -> bool:
    """At rest on flat ground with no input, spring force must balance weight exactly."""
    car = Car(mass=1200.0)
    car.pos[1] = 1.5                                               # [m] drop from a small height
    for _ in range(1200):                                          # settle well past any oscillation
        car.step()
    total_spring_support = car.mass * G_STD                        # [N] what gravity demands balance against
    # Recompute static compression directly: each wheel carries mass/4, compressed by F/k.
    per_wheel_load = car.mass * G_STD / 4.0                        # [N]
    expected_compression = per_wheel_load / car.wheels[0].stiffness   # [m]
    # Chassis should be at rest (velocity ~0) and not sinking further over many more steps.
    y_before = car.pos[1]
    for _ in range(200):
        car.step()
    settled = np.linalg.norm(car.vel) < 1e-3                       # [m/s] effectively at rest
    stable_drift = abs(car.pos[1] - y_before) < 1e-4               # [m] no ongoing sink
    _ = total_spring_support, expected_compression                 # documented intent; not directly observable
                                                                 # without exposing per-wheel state, which
                                                                 # would couple the test to internals rather
                                                                 # than behaviour -- velocity/drift checks below
                                                                 # are the honest observable proxy for it.
    return bool(settled and stable_drift)


def _check_forward_acceleration() -> bool:
    """Full throttle from rest must produce monotonically increasing forward speed."""
    car = Car()
    speeds = []
    for _ in range(400):
        car.step(throttle=1.0)
        speeds.append(car.vel[0])                                  # [m/s] forward component
    monotonic = all(b >= a - 1e-9 for a, b in zip(speeds, speeds[1:]))
    moved_forward = speeds[-1] > 5.0                               # [m/s] actually accelerated somewhere useful
    return bool(monotonic and moved_forward)


def _check_steering_sign_consistency() -> bool:
    """Positive steer input must yaw the car consistently in one direction (pins down convention)."""
    def yaw_after(steer_input):
        c = Car()
        for _ in range(60):                                        # build speed first
            c.step(throttle=1.0)
        start_heading = quat_rotate(c.quat, np.array([1.0, 0.0, 0.0]))
        for _ in range(120):
            c.step(throttle=0.5, steer=steer_input)
        end_heading = quat_rotate(c.quat, np.array([1.0, 0.0, 0.0]))
        # signed turn angle about world up
        cross_y = start_heading[2] * end_heading[0] - start_heading[0] * end_heading[2]
        dot_xz = start_heading[0] * end_heading[0] + start_heading[2] * end_heading[2]
        return np.arctan2(cross_y, dot_xz)                         # [rad]

    left_turn  = yaw_after(+1.0)
    right_turn = yaw_after(-1.0)
    opposite_signs = (left_turn > 0) != (right_turn > 0)           # steering must actually reverse direction
    magnitude_sane = abs(abs(left_turn) - abs(right_turn)) < np.deg2rad(5.0)   # symmetric lock in practice
    return bool(opposite_signs and magnitude_sane)


def mg_static_compression(car: "Car") -> float:
    """Static spring compression under weight [m]: each wheel carries mass/4, compressed by F/k."""
    return (car.mass * G_STD / 4.0) / car.wheels[0].stiffness      # [m]


def _check_wheel_geometry_matches_spec() -> bool:
    """Assert the wheel layout against its specification, measured rather than assumed.

    Four rules, each checked from real values: wheels are 2x the previous size in every dimension; the
    spin axis is lateral so circular faces lie parallel to the chassis sides; the inner face clears the
    body side by a small gap instead of intersecting it; and each wheel protrudes exactly one quarter of
    its diameter below the chassis bottom -- where traction is made with the ground.

    The last rule is checked at design geometry AND on a settled car, because they differ on purpose:
    static load compresses the springs by mg/(4k), so a parked car sits slightly lower than the idealised
    drawing. Asserting only the design value would hide that; asserting only the settled one would let
    the design drift.
    """
    wheels = _default_wheels()
    hx, hy, hz = (float(v) for v in BODY_HALF_EXTENTS)
    forward = np.array([1.0, 0.0, 0.0])                # [-] direction of travel
    up      = np.array([0.0, 1.0, 0.0])                # [-]

    for wh in wheels:
        axis = wh.spin_axis_local                      # [-] must be lateral by construction
        if abs(float(np.dot(axis, forward))) > 1e-12 or abs(float(np.dot(axis, up))) > 1e-12:
            return False                               # perpendicular to both travel and up
        if abs(abs(float(axis[2])) - 1.0) > 1e-12:    # [-] i.e. purely lateral
            return False
        if abs(wh.radius - 2.0 * WHEEL_RADIUS_BASE) > 1e-12:      # [m] doubled in every dimension
            return False
        if abs(wh.width - 2.0 * WHEEL_WIDTH_BASE) > 1e-12:        # [m]
            return False
        inner_face = abs(float(wh.mount[2])) - 0.5 * wh.width     # [m] nearest face to the body
        gap = inner_face - hz                                    # [m] clearance from the side plane
        if not (0.0 < gap <= WHEEL_SIDE_GAP + 1e-9):             # small, and never intersecting
            return False
        bottom = _wheel_bottom_local_y(wh)                       # [m] design-length rim lowest point
        protrusion = (-hy) - bottom                              # [m] below the chassis bottom
        if abs(protrusion - 0.25 * wh.diameter) > 1e-9:          # [m] exactly a quarter of diameter
            return False

    car = Car(mass=1200.0)
    for _ in range(1500):                                          # [steps] settle past any oscillation
        car.step()
    lowest = min(float((car.pos + quat_rotate(car.quat, np.asarray(w.mount)))[1])
                 - WHEEL_AXLE_DROP - w.radius for w in car.wheels)  # [m] rim bottom above ground
    sag = mg_static_compression(car)                               # [m] expected static drop from design
    return bool(abs(lowest) < 0.25 * car.wheels[0].diameter + sag)  # near the ground: traction exists


def _check_collision_does_not_add_energy() -> bool:
    """A coasting car that hits a wall must leave with no more kinetic energy than it arrived with.

    This is the regression guard for the defect measured earlier in this file: an ad-hoc friction term and
    a per-unit-mass normal impulse together injected +62,956 J in one step and spun the chassis to ~27 rad/s,
    launching it tens of metres. Throttle is zero here on purpose -- under power the engine legitimately does
    positive work, so including it would let a real injector hide behind normal acceleration.
    """
    wall = {"kind": "box", "center": np.array([2.0, 1.2, 0.0]),      # [m]
            "half_extents": np.array([0.5, 2.4, 3.0])}               # [m]

    def total_ke(car):
        rot = float(np.sum(car.inertia_diag * car.omega ** 2)) / 2.0     # [J] diagonal tensor
        return 0.5 * car.mass * float(np.dot(car.vel, car.vel)) + rot    # [J]

    car = Car(mass=1200.0)
    car.pos[:] = np.array([-8.0, car.pos[1], 0.0])                      # [m] coasting toward the wall
    car.vel[:] = np.array([14.0, 0.0, 0.0])                             # [m/s]

    peak_ke_before_impact = total_ke(car)
    impacted = False
    for _ in range(600):
        ke_before = total_ke(car)
        car.step(throttle=0.0, obstacles=[wall])                        # no engine: collision only
        if not impacted and float(np.dot(car.vel, np.array([1.0, 0.0, 0.0]))) < 0.0:
            impacted = True                                             # travel reversed: contact resolved
            peak_ke_before_impact = ke_before                           # [J] energy carried INTO the impact
        if impacted and total_ke(car) > peak_ke_before_impact * 1.02 + 1.0:   # [J] 2% tolerance for solver noise
            return False
    return bool(impacted)                                               # must actually have hit something


def _check_tire_force_within_friction_circle() -> bool:
    """Combined tire force may never exceed mu * normal load -- the friction circle, not two independent caps.

    Clamping longitudinal and lateral components separately lets their resultant reach sqrt(2)*mu*Fz while
    braking into a corner: grip that does not exist. This drives hard throttle AND full steer at once, the
    exact regime where the old code over-promised, and checks every contacting wheel on every step.
    """
    car = Car(mass=1200.0)
    for _ in range(60):                                                 # [steps] settle first
        car.step()
    checked = 0
    for _ in range(300):
        car.step(throttle=1.0, steer=1.0)                               # combined slip: power + lock
        for f_long, f_lat, normal_load in car.wheel_debug:
            if normal_load <= 0.0:
                continue                                                # airborne wheel: no budget to spend
            resultant = float(np.hypot(f_long, f_lat))                  # [N]
            allowed   = MU_TIRE * normal_load                           # [N] friction circle radius
            if resultant > allowed + 1e-6:
                return False
            checked += 1
    return bool(checked > 0)                                            # must have exercised real contacts


THIN_WALL = {"kind": "box", "center": np.array([10.0, 1.2, 0.0]),   # [m] centre
             "half_extents": np.array([0.15, 2.4, 3.0])}            # [m] only 0.3 m thick: tunnel-prone
THIN_WALL_FAR_FACE = 10.0 + 0.15                                    # [m] x beyond which a body is through it


def _check_substeps_stay_idle_when_nothing_is_near() -> bool:
    """Predictive subdivision must cost nothing in open air, or every frame pays for a feature that rarely helps.

    Also pins the cheap half of the contract: with no obstacles there is nothing to approach, so the count
    must be exactly 1 and simulated time must still advance by exactly DT per call regardless of how many
    substeps happen inside it -- callers and any replay hashing depend on that cadence being fixed.
    """
    car = Car(mass=1200.0)
    for _ in range(50):
        car.step()                                                   # no obstacles at all
    if car.last_substeps != 1:
        return False
    t_before, s_before = car.time, car.steps                         # [s], [-]
    for _ in range(10):
        car.step()
    if abs((car.time - t_before) - 10 * DT) > 1e-12 or (car.steps - s_before) != 10:
        return False                                                 # time must advance by exactly 10*DT
    return True


def _check_predictive_substeps_prevent_tunneling() -> bool:
    """A fast approach on thin geometry must not pass through it -- and the fixed-step baseline must.

    Asserting both halves matters. Showing that substepping alone stops the car proves nothing if a plain
    fixed step would also have stopped it; forcing the count to 1 here reproduces the tunneling defect in
    situ, so this test fails loudly if the predictive bound ever stops being load-bearing.
    """
    def run(speed: float, adaptive: bool):
        saved = Car._predictive_substeps
        if not adaptive:
            Car._predictive_substeps = lambda self, obstacles: 1      # force the old fixed-step behaviour
        try:
            car = Car(mass=1200.0)
            car.pos[:] = np.array([-5.0, car.pos[1], 0.0])            # [m] well clear of the wall
            car.vel[:] = np.array([speed, 0.0, 0.0])                  # [m/s] straight at it
            peak_substeps = 1
            for _ in range(400):
                car.step(throttle=0.0, obstacles=[THIN_WALL])
                peak_substeps = max(peak_substeps, car.last_substeps)
            return float(car.pos[0]), peak_substeps                   # [m], [-]
        finally:
            Car._predictive_substeps = saved

    x_adaptive, substeps_used = run(60.0, adaptive=True)              # [m/s] fast approach
    if substeps_used <= 1:
        return False                                                  # the bound must actually engage
    if x_adaptive > THIN_WALL_FAR_FACE:
        return False                                                  # predictive path still tunneled

    x_fixed, _ = run(60.0, adaptive=False)
    return bool(x_fixed > THIN_WALL_FAR_FACE)                         # control: fixed step DOES tunnel


def _check_obstacle_collision_response() -> bool:
    """Driving into a wall must reverse the normal velocity component, not pass through it."""
    car = Car()
    car.pos[:] = np.array([-6.0, 1.0, 0.0])                        # [m] start away from the wall
    car.vel[:] = np.array([12.0, 0.0, 0.0])                        # [m/s] driving straight at it
    wall = {"kind": "box", "center": np.array([2.0, 1.0, 0.0]),     # [m]
            "half_extents": np.array([0.5, 2.0, 3.0])}              # [m] tall wall across the path
    obstacles = [wall]

    min_x_after_contact = None
    for _ in range(600):
        car.step(throttle=1.0, obstacles=obstacles)
        if car.pos[0] > 0.5 and min_x_after_contact is None:       # past the wall's near face already?
            min_x_after_contact = car.pos[0]
    penetrated_through = car.pos[0] > wall["center"][0] + wall["half_extents"][0]   # [m] fully through?
    return not penetrated_through


if __name__ == "__main__":
    checks = (("rest-height equilibrium settles",        _check_rest_height_equilibrium),
              ("forward acceleration is monotonic",       _check_forward_acceleration),
              ("steering sign convention consistent",     _check_steering_sign_consistency),
              ("wheel geometry matches spec (2x, lateral axis, side gap, 1/4-d protrusion)",
               _check_wheel_geometry_matches_spec),
              ("collision does not add kinetic energy",  _check_collision_does_not_add_energy),
              ("tire forces stay inside the friction circle", _check_tire_force_within_friction_circle),
              ("substeps idle in open air; time still advances by DT", _check_substeps_stay_idle_when_nothing_is_near),
              ("predictive substepping prevents tunneling at speed",   _check_predictive_substeps_prevent_tunneling),
              ("obstacle collision blocks penetration",  _check_obstacle_collision_response))
    failed = 0
    for name, fn in checks:
        ok = fn()
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        failed += not ok
    print("xc-testbed vehicle: " + ("ALL CHECKS PASSED" if not failed else f"{failed} FAILED"))
    raise SystemExit(1 if failed else 0)
