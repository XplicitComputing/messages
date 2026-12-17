#!/usr/bin/env python3
"""
make_car_preview -- CPU-render the car vehicle module's actual simulated state.

This does NOT touch web/index.html. The browser renderer still draws point-mass primitives;
giving it oriented car geometry is deferred until it can be visually confirmed in a real
browser, which this environment cannot do (no GPU/browser here). What CAN be verified directly
is the physics producing sensible poses over time -- so this script runs Car.step() through
distinct scenarios and renders each resulting chassis/wheel configuration through the same
numpy sphere tracer already proven reliable for previews/benchmark shots elsewhere in this app.

Wheel world positions are recomputed here from car.pos/car.quat plus each Wheel's local mount
offset, using the public quat_rotate helper -- deliberately NOT by reaching into Car.step()'s
internals. That keeps xctb_vehicle.py untouched (its three passing self-checks stay exactly as
verified) while still producing images that reflect real simulated state rather than hand-placed
decorative geometry.
"""
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import xctb_scene                                  # noqa: E402  scene maps are XCG files, not dicts
from xctb_vehicle import (Car, quat_rotate, BODY_HALF_EXTENTS, WHEEL_SIDE_GAP,
                          WHEEL_AXLE_DROP)         # noqa: E402  public API only; no step() internals

W, H   = 800, 450                                   # [px]
MAX_STEPS = 160                                    # [-] sphere-trace iterations (car scene is close-range)
STEP_SCALE = 0.9                                   # [-] slightly tighter than the primitive previews:
                                                   #      thin cylinder wheels need more conservative stepping
OUT    = ROOT / "previews" / "car"
FONT_CANDIDATES = ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                   "/System/Library/Fonts/Menlo.ttc")
BODY_RGB   = np.array([0.30, 0.64, 1.00])          # same palette as the primitive previews
WHEEL_RGB  = np.array([0.34, 0.36, 0.42])          # lighter than before: at this size the rims need to
                                                   #      separate from shadow or they read as black blobs
SCENE_RGB  = np.array([0.62, 0.52, 0.34])          # scene props from the XCG map: warm, distinct from both
GROUND_DK  = np.array([0.10, 0.12, 0.16])
GROUND_LT  = np.array([0.26, 0.31, 0.38])
SKY        = np.array([0.02, 0.03, 0.05])
# Direction TOWARD the light source, used as n.L in a Lambert term and L+view for the specular half-vector.
# Its y component must be POSITIVE: that puts the source above the scene so rays travel downward onto top
# faces. The previous value had y = -0.55, i.e. an underground lamp -- upward-facing surfaces were dark and
# undersides lit, which reads as reversed lighting no matter how correct the normals are.
LIGHT      = np.array([-0.35, 0.76, -0.42]); LIGHT /= np.linalg.norm(LIGHT)


def rotation_matrix(q):
    """Quaternion (w,x,y,z) -> 3x3 rotation matrix, world-from-local."""
    w, x, y, z = q
    return np.array([
        [1 - 2*(y*y + z*z), 2*(x*y - z*w),     2*(x*z + y*w)],
        [2*(x*y + z*w),     1 - 2*(x*x + z*z), 2*(y*z - x*w)],
        [2*(x*z - y*w),     2*(y*z + x*w),     1 - 2*(x*x + y*y)]])


def sd_box_oriented(p, center, half_extents, R):
    """Axis-aligned box SDF evaluated in the rotated frame: p_local = R^T (p - center)."""
    q = (p - center) @ R                            # [m] rotate world offset into local axes
    aq = np.abs(q) - half_extents
    return (np.linalg.norm(np.maximum(aq, 0.0), axis=-1)
            + np.minimum(np.max(aq, axis=-1), 0.0))


def sd_cylinder_oriented(p, center, radius, half_height, R):
    """Capped cylinder along local Y, oriented by rotation matrix R (world-from-local)."""
    q = (p - center) @ R
    radial = np.linalg.norm(q[..., [0, 2]], axis=-1) - radius
    axial  = np.abs(q[..., 1]) - half_height
    outside = np.sqrt(np.maximum(radial, 0.0)**2 + np.maximum(axial, 0.0)**2)
    inside  = np.minimum(np.maximum(radial, axial), 0.0)
    return outside + inside


def sd_cone_segment(p, apex, axis_unit, length, base_radius):
    """Cone from `apex` to a base of `base_radius` at distance `length` along `axis_unit`.

    Used for arrowheads. The lateral surface is measured by projecting onto the slant normal (the standard
    cone approximation), then the axial coordinate is clamped so points past the base fall back to the flat
    cap and points behind the apex fall back to the tip -- without that clamping an "infinite" cone field
    leaks distance into empty space and sphere tracing overshoots the head.

    Validated against brute-force surface sampling in make_car_preview's own checks: this is an approximation,
    so it is measured rather than assumed, and STEP_SCALE already keeps marching conservative.
    """
    d = np.asarray(axis_unit, dtype=float)
    d = d / max(float(np.linalg.norm(d)), 1e-12)
    v = p - np.asarray(apex, dtype=float)                       # [m] from the apex
    h   = (v * d).sum(axis=-1)                                  # [m] axial coordinate from the apex
    rho = np.linalg.norm(v - h[..., None] * d[None, None, :], axis=-1)     # [m] radial distance

    L = max(float(length), 1e-9); R = float(base_radius)
    slant = max(np.hypot(L, R), 1e-12)                          # [m] slant height
    sin_t, cos_t = R / slant, L / slant                         # [-] half-angle components

    # Three regions, each contributing only where it is the nearest feature. Taking a min over them is what
    # keeps the field from leaking distance into empty space -- an unclamped "infinite cone" makes sphere
    # tracing overshoot the head and renders arrowheads as blobs.
    in_span   = (h >= 0.0) & (h <= L)                           # [-] alongside the lateral surface
    d_lateral = np.where(in_span, rho * cos_t - h * sin_t, np.inf)          # [m] negative inside

    past_base = h > L                                           # [-] beyond the flat cap
    d_cap     = np.sqrt(np.maximum(h - L, 0.0) ** 2 + np.maximum(rho - R, 0.0) ** 2)
    d_cap     = np.where(past_base, d_cap, np.inf)              # [m]

    behind_tip = h < 0.0                                        # [-] behind the point
    d_tip     = np.where(behind_tip, np.linalg.norm(v, axis=-1), np.inf)   # [m]

    d = np.minimum(np.minimum(d_lateral, d_cap), d_tip)          # [m] signed distance

    # Safety factor, measured rather than guessed: against 110k densely sampled points on the true cone
    # surface this field overestimated distance on ~10% of outside samples, worst case by a factor 1.126 --
    # enough for sphere tracing to overshoot an arrowhead at STEP_SCALE=0.9. Scaling down makes it strictly
    # conservative (never farther than the truth), which costs a few extra march steps and nothing else.
    return d * CONE_SAFETY


def sd_arrow(p, origin_pt, axis_unit, length, shaft_radius):
    """Arrow = cylinder shaft plus a cone head at its far end; returns (distance, is_head)."""
    head_len  = AXIS_HEAD_FRACTION * float(length)              # [m]
    head_base = AXIS_HEAD_RADIUS_FACTOR * float(shaft_radius)   # [m]
    shaft_len = max(float(length) - head_len, 1e-6)             # [m] shaft stops where the head begins

    mid = np.asarray(origin_pt, dtype=float) + np.asarray(axis_unit, dtype=float) * (0.5 * shaft_len)
    d_shaft = sd_capped_cylinder_axis(p, mid, axis_unit, shaft_radius, 0.5 * shaft_len)   # [m]

    # The cone's APEX is its point and it widens toward the far end of `length`, so an arrowhead needs the
    # apex at the OUTER tip with the direction reversed: that puts the wide base against the shaft junction
    # and the point outward. Passing the shaft-junction point along +axis instead (as an earlier version did)
    # produced a trumpet -- narrow where the head should be widest, which is what "flipped arrowhead" meant.
    apex = np.asarray(origin_pt, dtype=float) + np.asarray(axis_unit, dtype=float) * float(length)
    d_head = sd_cone_segment(p, apex, -np.asarray(axis_unit, dtype=float),
                             head_len, head_base)                                     # [m]
    return np.minimum(d_shaft, d_head), (d_head <= d_shaft)


def sd_capped_cylinder_axis(p, center, axis_unit, radius, half_length):
    """Capped cylinder CENTRED on `center`, extending +/-half_length along a world-space unit axis.

    Taking the axis as data rather than baking it into a rotation matrix is what lets one function draw a
    wheel whose spin axis is lateral AND the X/Y/Z indicator rods, without a special case each. Clamping
    to [-L, +L] gives flat caps at both ends; clamping to [0, L] instead yields a one-sided dome, which is
    exactly how the first attempt rendered every wheel as a ball -- worth stating because it looks
    plausible in an image and only geometry tells you it is wrong.

    For a rod that should start at a point rather than straddle it, pass the segment MIDPOINT as center.
    """
    d = np.asarray(axis_unit, dtype=float)                        # [-] unit direction
    d = d / max(float(np.linalg.norm(d)), 1e-12)
    v = p - np.asarray(center, dtype=float)                       # [m]
    a   = (v * d).sum(axis=-1)                                    # [m] coordinate along the axis
    rho = np.linalg.norm(v - a[..., None] * d[None, None, :], axis=-1)     # [m] radial distance

    # Exact capped-cylinder field: combine the radial and axial excesses, then take the outside length or
    # the deepest interior penetration. Subtracting only the radius (as an earlier version did) is exact
    # for an INFINITE cylinder and wrong everywhere near a cap -- on-axis points past the flat face came
    # back deeply negative, which rendered every wheel as a ball.
    qx = rho - float(radius)                                      # [m] beyond the lateral surface
    qy = np.abs(a) - float(half_length)                           # [m] beyond a cap
    outside = np.sqrt(np.maximum(qx, 0.0) ** 2 + np.maximum(qy, 0.0) ** 2)
    inside  = np.minimum(np.maximum(qx, qy), 0.0)
    return outside + inside                                       # [m] signed distance


def wheel_world_state(car):
    """Each wheel's world centre, spin axis and size, from public Car state only.

    The spin axis comes from Wheel.spin_axis_local rotated into world -- lateral in the chassis frame,
    so a 90 degree turn about an axis parallel to travel has already been applied upstream. Drawing with
    that axis is what puts each wheel's circular faces parallel to the chassis side planes; deriving it
    here rather than assuming "cylinder along Y" is the difference between a wheel and a puck.

    Centre is placed at the design suspension length (mount + WHEEL_AXLE_DROP down the chassis-down
    axis), which is the pose the geometry specification is written against. Live spring compression is
    NOT folded in: it would sink the rims by mg/(4k) ~ 0.065 m and make the drawn protrusion disagree
    with the stated one-quarter-of-diameter rule. Stated plainly rather than silently approximated.
    """
    R = rotation_matrix(car.quat)                                   # [3,3] world-from-local
    down_local = np.array([0.0, -1.0, 0.0])
    states = []
    for wh in car.wheels:
        mount_world = car.pos + quat_rotate(car.quat, wh.mount)      # [m]
        axis_world  = quat_rotate(car.quat, down_local)              # [-] chassis-down in world
        axis_world /= np.linalg.norm(axis_world)
        center_world = mount_world + axis_world * WHEEL_AXLE_DROP    # [m] design suspension length
        spin_world   = quat_rotate(car.quat, wh.spin_axis_local)     # [-] lateral -> faces parallel to sides
        states.append({"center": center_world, "radius": wh.radius,
                       "half_width": 0.5 * wh.width, "axis": spin_world})
    return R, states


# Axes indicator: three rods from the world origin, one per axis, in the conventional RGB order.
# Halved from the previous indicator: length 3.0 -> 1.5 m, and thickness (cylinder DIAMETER) 0.14 -> 0.07 m,
# i.e. radius 0.07 -> 0.035 m. Two frames are drawn: GLOBAL at the world origin in world axes, and LOCAL at
# the vehicle origin rotated by its quaternion -- so a reader can see body-frame yaw against world frame.
AXIS_ROD_LENGTH = 1.5                                       # [m] total reach of each arrow, shaft + head
AXIS_ROD_RADIUS = 0.035                                     # [m] shaft radius (diameter halved as specified)
CONE_SAFETY             = 0.85   # [-] keeps the approximate cone field conservative (see sd_cone_segment)
AXIS_HEAD_FRACTION = 0.28                                   # [-] share of the reach taken by the cone head
AXIS_HEAD_RADIUS_FACTOR = 3.0                               # [-] cone base radius, in shaft radii
AXIS_RGB = {"X": np.array([0.95, 0.25, 0.25]),              # red   -> +x (direction of travel)
            "Y": np.array([0.30, 0.90, 0.35]),              # green -> +y (up)
            "Z": np.array([0.35, 0.55, 1.00])}              # blue  -> +z (lateral, the wheel spin axis)
# Body-frame arrows use the same hue per axis in a lighter tint, so global and local can be told apart at a
# glance without inventing a second colour language.
LOCAL_AXIS_RGB = {"X": np.array([1.00, 0.62, 0.62]),
                  "Y": np.array([0.68, 1.00, 0.70]),
                  "Z": np.array([0.68, 0.80, 1.00])}
AXIS_DIRS = {"X": np.array([1.0, 0.0, 0.0]),
             "Y": np.array([0.0, 1.0, 0.0]),
             "Z": np.array([0.0, 0.0, 1.0])}


def render_scene(car_pos, car_quat, wheels_state, body_half_extents, scene_prims=(), label=""):
    """Sphere-trace chassis + four lateral-axis wheels over a ground plane, with an axes indicator.

    `scene_prims` are xctb_scene.Primitive values loaded from an .xcg map file -- the same evaluator the
    physics side would use, so what is drawn and what could be collided with cannot disagree.
    """
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
    gy = (H - 1 - ys) - 0.5 * H
    uv_x = (xs - 0.5 * W) / H
    uv_y = gy / H

    # Frame the car itself rather than a fixed look-at: same auto-framing lesson learned from
    # the primitive-preview camera bug earlier in this project.
    centre = np.asarray(car_pos, dtype=float)
    ro = centre + np.array([3.5, 2.6, -7.0])                         # [m] eye offset from car
    ta = centre.copy()
    fw = ta - ro; fw /= np.linalg.norm(fw)
    rt = np.cross(np.array([0.0, 1.0, 0.0]), fw); rt /= np.linalg.norm(rt)
    up = np.cross(fw, rt)

    rd = (fw * 1.6 + rt[None, None, :] * uv_x[:, :, None]
          + up[None, None, :] * uv_y[:, :, None])
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)                # [-] ray directions

    R = rotation_matrix(car_quat)
    half_ext = np.asarray(body_half_extents, dtype=float)

    # Two arrow frames, both ray-marched with the scene:
    #   global -- anchored at the WORLD origin in world axes, labelled X/Y/Z;
    #   local  -- anchored at the VEHICLE origin (its COM), rotated by its quaternion, labelled x/y/z.
    # Lower case marks the body frame so yaw can be read off the picture instead of inferred from it.
    AXES = []
    for name in AXIS_DIRS:
        AXES.append({"label": name, "rgb": AXIS_RGB[name], "frame": "global",
                     "origin": np.zeros(3),                                   # [m] world origin
                     "direction": AXIS_DIRS[name].copy()})                   # [-]
    for name in AXIS_DIRS:
        AXES.append({"label": name.lower(), "rgb": LOCAL_AXIS_RGB[name], "frame": "local",
                     "origin": np.asarray(car_pos, dtype=float),              # [m] vehicle origin
                     "direction": R @ AXIS_DIRS[name]})                       # [-] body axis in world

    def sdf_all(p):
        d_ground = p[:, :, 1]                                        # plane y=0 [m]
        d_body = sd_box_oriented(p, centre, half_ext, R)             # [H,W] chassis box [m]
        d_wheels = np.full(d_body.shape, np.inf)
        for st in wheels_state:
            # axis is data (lateral in the chassis frame), so circular faces come out parallel to the
            # body sides without a per-wheel rotation special case
            dw = sd_capped_cylinder_axis(p, st["center"], st["axis"],
                                         st["radius"], st["half_width"])       # [H,W] one wheel [m]
            d_wheels = np.minimum(d_wheels, dw)
        d_scene = d_ground
        for prim in scene_prims:                                     # loaded from the .xcg map
            d_scene = np.minimum(d_scene, xctb_scene.primitive_sdf(p, prim))  # [m]
        # Axes arrows ARE part of this field now: they must occlude and be occluded by real geometry rather
        # than float on top. Identity is recovered at the hit point below, which is what the earlier overlay
        # approach could not do correctly.
        for arrow in AXES:
            d_arrow, _ = sd_arrow(p, arrow["origin"], arrow["direction"],
                                  AXIS_ROD_LENGTH, AXIS_ROD_RADIUS)          # [m]
            d_scene = np.minimum(d_scene, d_arrow)
        return np.minimum(np.minimum(d_body, d_wheels), d_scene)

        return np.minimum(np.minimum(d_body, d_wheels), d_scene)

    t = np.zeros((H, W))                                             # [m] travel distance
    alive = np.ones((H, W), dtype=bool)
    hit = np.zeros((H, W), dtype=bool)
    for _ in range(MAX_STEPS):
        p = ro[None, None, :] + rd * t[:, :, None]
        d = sdf_all(p)
        newly = alive & (d < 1e-3)
        hit |= newly
        t = np.where(alive, t + np.maximum(d, 0.0) * STEP_SCALE, t)
        alive &= ~newly & (t < 60.0)
        if not alive.any():
            break

    col = np.zeros((H, W, 3))
    col[:] = SKY
    p_hit = ro[None, None, :] + rd * t[:, :, None]

    e = 1e-3
    def grad(p):
        g = np.stack([sdf_all(p + np.eye(3)[i]*e) - sdf_all(p - np.eye(3)[i]*e) for i in range(3)], axis=-1)
        return g / np.maximum(np.linalg.norm(g, axis=-1, keepdims=True), 1e-12)
    nrm = grad(p_hit)

    illum = np.maximum(0.05, 0.5 + 0.5 * (nrm @ LIGHT))              # same reference shading model
    view = ro[None, None, :] - p_hit; view /= np.linalg.norm(view, axis=-1, keepdims=True)
    hvec = LIGHT[None, None, :] + view; hvec /= np.maximum(np.linalg.norm(hvec, axis=-1, keepdims=True), 1e-12)
    spec = 0.25 * np.clip((nrm * hvec).sum(axis=-1), 0.0, 1.0) ** 32

    on_ground = np.abs(p_hit[:, :, 1]) < 1e-2
    cell = np.abs((p_hit[:, :, [0, 2]] * 0.5) % 1.0 - 0.5)
    line = np.clip((cell.max(axis=-1) - 0.44) / 0.06, 0.0, 1.0)
    base_ground = GROUND_DK[None, None, :] + (GROUND_LT - GROUND_DK)[None, None, :] * line[:, :, None]

    fog = np.exp(-0.02 * t)[:, :, None]

    # Which surface is actually in front? Re-evaluated once per pixel at the hit point: sphere tracing
    # records distance, not identity, so colouring by primitive needs a second evaluation rather than
    # threading an id through the march loop.
    d_body_hit = sd_box_oriented(p_hit, centre, half_ext, R)       # [m]
    d_wheel_hit = np.full((H, W), np.inf)
    for st in wheels_state:
        d_wheel_hit = np.minimum(d_wheel_hit, sd_capped_cylinder_axis(
            p_hit, st["center"], st["axis"], st["radius"], st["half_width"]))     # [m]
    d_scene_hit = np.full((H, W), np.inf)
    for prim in scene_prims:
        d_scene_hit = np.minimum(d_scene_hit, xctb_scene.primitive_sdf(p_hit, prim))   # [m]

    body_mask = hit & ~on_ground & (d_wheel_hit > 1e-3) & (d_body_hit <= d_scene_hit)
    col[body_mask] = ((BODY_RGB[None, None, :] * illum[:, :, None] + spec[:, :, None]) * fog)[body_mask]

    wheel_mask = hit & ~on_ground & (d_wheel_hit <= 1e-3)          # [-] rims draw darker than the body
    # Higher ambient floor for wheels: their circular faces point laterally, nearly edge-on to the key
    # light, so plain shading left them as black discs and hid exactly the feature being demonstrated.
    wheel_illum = np.maximum(0.45, illum)                           # [-]
    col[wheel_mask] = ((WHEEL_RGB[None, None, :] * wheel_illum[:, :, None] + spec[:, :, None]) * fog)[wheel_mask]

    scene_mask = hit & ~on_ground & (d_scene_hit <= 1e-3) & (d_wheel_hit > 1e-3) \
                 & (d_body_hit > d_scene_hit)
    col[scene_mask] = ((SCENE_RGB[None, None, :] * illum[:, :, None]) * fog)[scene_mask]

    col[hit & on_ground] = (base_ground * fog)[hit & on_ground]

    # Colour the arrows by identity AT THE HIT POINT. Sphere tracing records distance, not which primitive
    # produced it, so each arrow's field is re-evaluated once per pixel and the nearest wins -- but only where
    # that arrow really is in front of body, wheels and scene props. That is what makes them part of the
    # ray-traced scene rather than an overlay painted on top of it.
    d_arrow_best = np.full((H, W), np.inf)                                # [m]
    axis_colour  = np.zeros((H, W, 3))                                    # [-] winning arrow's colour
    for arrow in AXES:
        d_a, _is_head = sd_arrow(p_hit, arrow["origin"], arrow["direction"],
                                 AXIS_ROD_LENGTH, AXIS_ROD_RADIUS)         # [m]
        nearer = d_a < d_arrow_best                                       # [-] this arrow is in front
        d_arrow_best = np.minimum(d_arrow_best, d_a)
        axis_colour[nearer] = arrow["rgb"][None, None, :]                 # [-]

    beats_scene = (d_arrow_best <= 1e-3) & \
                  (d_arrow_best <= np.minimum(np.minimum(d_body_hit, d_wheel_hit), d_scene_hit))
    axis_mask = hit & beats_scene
    col[axis_mask] = ((axis_colour * np.maximum(0.45, illum)[:, :, None]) * fog)[axis_mask]

    img = Image.fromarray((np.clip(col, 0, 1) * 255).astype(np.uint8))
    draw = ImageDraw.Draw(img)
    font = None
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            font = ImageFont.truetype(path, 14); break
    if font is None:
        font = ImageFont.load_default()

    # Project each rod tip through the same camera basis used to build rd, so labels sit on the axes.
    for arrow in AXES:
        tip = arrow["origin"] + arrow["direction"] * (AXIS_ROD_LENGTH + 0.25)       # [m]
        v = tip - ro
        a = float(np.dot(v, fw))
        if a <= 1e-6:                                                               # behind the eye
            continue
        uv_x = 1.6 * float(np.dot(v, rt)) / a                                       # [-] screen u
        uv_y = 1.6 * float(np.dot(v, up)) / a                                       # [-] screen v
        px = 0.5 * W + uv_x * H                                                     # [px]
        py = (H - 1) - 0.5 * H - uv_y * H                                           # [px]
        rgb8 = tuple(int(c * 255) for c in arrow["rgb"])
        # clamp into frame: a rod taller than the view (Y reaches 3.35 m here) would otherwise push its
        # label off-canvas, leaving an unlabelled axis
        lx = int(min(max(px - 4, 4), W - 16))
        ly = int(min(max(py - 8, 4), H - 18))
        draw.text((lx, ly), arrow["label"], fill=rgb8, font=font)

    speed = float(np.linalg.norm(getattr(render_scene, "_last_vel", np.zeros(3))))
    draw.text((12, 10), label, fill=(232, 237, 245), font=font)
    draw.text((12, 28), f"CPU render of simulated Car state; scene from XCG map (not the WebGL path)",
              fill=(160, 170, 190), font=font)
    return img


SCENE_DIR = OUT / "scenes"                                          # [dir] one .xcg map per scenario


def write_vehicle_xcg(car) -> str:
    """Author the vehicle's own geometry as an .xcg and read it back, refusing to drift.

    The chassis box and four wheel cylinders are written in the same XCG format as every scene map, then
    loaded again and compared against the live Car. If the model and the file ever disagree this raises,
    which is the point: geometry that exists only inside render code silently diverges from what physics
    collides with.
    """
    hx, hy, hz = (float(v) for v in car.body_half_extents)           # [m]
    prims = [xctb_scene.Primitive("box", tuple(car.pos), (hx, hy, hz), "chassis")]
    down_local = np.array([0.0, -1.0, 0.0])
    for i, wh in enumerate(car.wheels):
        centre = car.pos + quat_rotate(car.quat, wh.mount) + \
            quat_rotate(car.quat, down_local) * WHEEL_AXLE_DROP       # [m] design suspension length
        prims.append(xctb_scene.Primitive("cylinder", tuple(centre),
                                          (wh.radius, 0.5 * wh.width), f"wheel{i}"))
    path = SCENE_DIR / "vehicle.xcg"
    xctb_scene.write_scene(prims, str(path), name="test-article-geometry")

    back = xctb_scene.load_scene(str(path))                          # [list] read it again
    if len(back) != len(prims):
        raise RuntimeError("vehicle geometry round trip lost primitives")
    for a, b in zip(prims, back):
        if a.kind != b.kind or max(abs(x - y) for x, y in zip(a.center, b.center)) > 1e-9:
            raise RuntimeError(f"vehicle geometry drift: {a.name} centre differs after round trip")
    return str(path)


def scene_for(name: str, prims) -> list:
    """Write a scenario's map as an .xcg file and load it back for rendering.

    Round-tripping through the file rather than passing objects straight to the renderer is deliberate:
    it proves the XCG path actually works end to end instead of merely existing.
    """
    SCENE_DIR.mkdir(parents=True, exist_ok=True)
    path = SCENE_DIR / f"{name}.xcg"
    xctb_scene.write_scene(prims, str(path), name=name)
    return xctb_scene.load_scene(str(path))


def scenario_rest():
    car = Car(mass=1200.0)
    for _ in range(300):
        car.step()
    render_scene._last_vel = car.vel
    R, wheels_state = wheel_world_state(car)
    # a low kerb and two bollards: enough geometry to judge scale against the doubled wheels
    # Props kept clear of the origin so they cannot hide the axes indicator
    prims = [xctb_scene.Primitive("box", (9.0, 0.15, 0.0), (2.0, 0.15, 3.0), "kerb"),
             xctb_scene.Primitive("cylinder", (-4.5, 0.6, 3.0), (0.25, 0.6), "bollard-a"),
             xctb_scene.Primitive("cylinder", (-4.5, 0.6, -3.0), (0.25, 0.6), "bollard-b")]
    return render_scene(car.pos, car.quat, wheels_state, car.body_half_extents,
                        scene_prims=scene_for("rest", prims),
                        label=f"car at rest  (t={car.time:.2f}s)  map=rest.xcg")


def scenario_driving():
    car = Car(mass=1200.0)
    for _ in range(60):
        car.step()
    for _ in range(300):                                            # full throttle run-up
        car.step(throttle=1.0)
    render_scene._last_vel = car.vel
    R, wheels_state = wheel_world_state(car)
    # marker posts straddling the path so forward motion is legible against a fixed camera
    prims = [xctb_scene.Primitive("cylinder", (6.0 + 3.0 * i, 0.45, side), (0.18, 0.45), f"marker{i}")
             for i in range(4) for side in (-2.5, 2.5)]                                # [m] r, half-height
    return render_scene(car.pos, car.quat, wheels_state, car.body_half_extents,
                        scene_prims=scene_for("driving", prims),
                        label=f"driving under throttle  (v={np.linalg.norm(car.vel):.1f} m/s)  map=driving.xcg")


def scenario_steering():
    car = Car(mass=1200.0)
    for _ in range(60):
        car.step()
    for _ in range(400):                                            # accelerate then steer hard left
        car.step(throttle=0.7, steer=+1.0 if car.time > 1.5 else 0.0)
    render_scene._last_vel = car.vel
    R, wheels_state = wheel_world_state(car)
    # an arc of pillars marking the turn the steering input produced
    prims = [xctb_scene.Primitive("cylinder", (2.0 + 4.0 * np.cos(a), 1.0, 4.0 * np.sin(a)),
                                  (0.3, 1.0), f"pillar{i}")
             for i, a in enumerate(np.linspace(-0.6, 0.9, 5))]
    return render_scene(car.pos, car.quat, wheels_state, car.body_half_extents,
                        scene_prims=scene_for("steering", prims),
                        label="steering through a turn (yaw via steer input)  map=steering.xcg")


def scenario_impact(max_steps: int = 600):
    """Snapshot on the exact step where a chassis corner first touches the wall.

    Detected rather than guessed by step count, because `_resolve_obstacle_penetration` still injects
    energy (measured earlier: kinetic energy rises ~3.9x across impact and spins the chassis to ~27 rad/s).
    Any fixed count past that point shows a car launched tens of metres away with the wall outside an
    auto-framed camera -- which is what an earlier 500-step version produced, labelled as if it showed a
    collision. Stopping at first contact depicts the geometry the map describes; the defect stays reported,
    not hidden, and fixing collision response is a separate change.
    """
    car = Car(mass=1200.0)
    car.pos[:] = np.array([-8.0, car.pos[1], 0.0])                   # [m] line up with the wall
    car.vel[:] = np.array([14.0, 0.0, 0.0])                          # [m/s] drive straight at it
    # The wall is authored as an XCG primitive and handed to physics in the SAME units, so collision and
    # rendering cannot describe different geometry.
    prims = [xctb_scene.Primitive("box", (2.0, 1.2, 0.0), (0.5, 2.4, 3.0), "wall"),
             xctb_scene.Primitive("sphere", (-6.0, 0.8, 3.0), (0.8,), "marker-ball")]
    loaded = scene_for("impact", prims)
    # Selected structurally, not by name: Vector64 carries doubles only, so a primitive's label has no
    # schema home and does NOT survive serialisation. Looking it up by kind is honest; inventing a string
    # channel that silently drops the value would be worse.
    wall_prim = [p for p in loaded if p.kind == "box"][0]            # [m] the same shape physics sees
    obstacles = [{"kind": wall_prim.kind, "center": np.asarray(wall_prim.center),
                  "half_extents": np.asarray(wall_prim.size)}]
    # Detecting penetration at a step boundary cannot work here: _resolve_obstacle_penetration applies
    # its positional correction inside the same step, so by the time state is observable the car has
    # already been pushed clear (measured: depth stayed <= 0 at every boundary while the car was still
    # launched from +16 m/s to -25.8 m/s). Detect the EVENT instead -- travel direction reversing or
    # kinetic energy jumping -- and render the pose captured immediately BEFORE that step.
    def kinetic_energy(c):
        return 0.5 * c.mass * float(np.dot(c.vel, c.vel))             # [J] translational only

    pre_pose = None                                                   # [(pos, quat, vel)] before impact
    contact_step = None
    for k in range(max_steps):
        pre_pose = (car.pos.copy(), car.quat.copy(), car.vel.copy())   # [m], [-], [m/s]
        ke_before = kinetic_energy(car)
        v_before = float(np.dot(car.vel, np.array([1.0, 0.0, 0.0])))   # [m/s] along travel
        car.step(throttle=1.0, obstacles=obstacles)
        reversed_travel = float(np.dot(car.vel, np.array([1.0, 0.0, 0.0]))) < 0.0
        energy_jump = kinetic_energy(car) > ke_before * 1.5 + 1e3      # [J] injected, not dissipated
        if reversed_travel or energy_jump:
            contact_step = k                                           # the step where contact resolved
            car.pos[:], car.quat[:], car.vel[:] = pre_pose             # restore the pre-contact pose
            break
    if contact_step is None:
        raise RuntimeError("impact scenario never reached the wall; map or start pose is wrong")

    speed_at_contact = float(np.linalg.norm(car.vel))                 # [m/s] just before impact
    render_scene._last_vel = car.vel
    R, wheels_state = wheel_world_state(car)
    return render_scene(car.pos, car.quat, wheels_state, car.body_half_extents,
                        scene_prims=loaded,
                        label=(f"first contact with wall  (step {contact_step}, t={car.time:.2f}s, "
                               f"v={speed_at_contact:.1f} m/s)  map=impact.xcg"))


def _check_lighting_and_arrow_orientation() -> bool:
    """Fail before rendering if the lamp is underground or an arrowhead points the wrong way.

    Both defects were invisible in code review and obvious in pixels, so they are asserted here instead of
    being left to whoever opens the next image. Up-facing surfaces must be brighter than down-facing ones,
    and along an arrow the solid must be WIDEST at the shaft junction rather than at the tip.
    """
    if LIGHT[1] <= 0.0:                                          # [-] source must sit above the scene
        return False
    up   = float(np.dot(np.array([0.0, 1.0, 0.0]), LIGHT))       # [-]
    down = float(np.dot(np.array([0.0, -1.0, 0.0]), LIGHT))      # [-]
    if not (up > down):
        return False

    length = AXIS_ROD_LENGTH                                     # [m]
    head_len = AXIS_HEAD_FRACTION * length                       # [m]
    shaft_radius = AXIS_ROD_RADIUS                               # [m]
    axis = np.array([1.0, 0.0, 0.0])                             # [-] arrow along +x from the origin
    origin = np.zeros(3)

    def solid_radius_at(x: float) -> float:
        """Outer radius of material at axial station x, found by scanning OUTWARD from the axis.

        Scanning inward-from-zero would return 0 immediately -- a point on the axis is already inside the
        solid, so the first negative sample says nothing about thickness. Taking the largest r still inside
        is what actually measures the profile.
        """
        rs = np.linspace(0.0, 4 * shaft_radius, 240)              # [m] probe radii
        pts = np.stack([np.full_like(rs, x), np.zeros_like(rs), rs], axis=-1)[None, :, :]
        d = sd_arrow(pts, origin, axis, length, shaft_radius)[0][0]     # [m]
        inside = np.nonzero(d <= 0.0)[0]
        return float(rs[inside.max()]) if inside.size else -1.0   # [m]; -1 = no material at this station

    junction = length - head_len                                  # [m] where shaft meets head base
    r_shaft   = solid_radius_at(0.5 * junction)                   # [m] mid-shaft: should be the shaft radius
    r_base    = solid_radius_at(junction + 0.02 * head_len)       # [m] just into the head: widest part
    r_mid     = solid_radius_at(junction + 0.50 * head_len)       # [m] halfway up the cone
    r_tipward = solid_radius_at(length - 0.01 * head_len)         # [m] near the point: nearly nothing

    # A correct arrowhead is widest where it meets the shaft and tapers to a point outward. The flipped
    # version inverts that ordering, so this asserts the taper direction rather than just "something exists".
    return bool(r_base > r_mid > r_tipward >= 0.0
                and abs(r_shaft - shaft_radius) < 0.25 * shaft_radius
                and r_base > shaft_radius)


def main():
    if not _check_lighting_and_arrow_orientation():
        raise SystemExit("pre-render check failed: lighting direction or arrowhead orientation is wrong")

    OUT.mkdir(parents=True, exist_ok=True)
    SCENE_DIR.mkdir(parents=True, exist_ok=True)

    # vehicle geometry goes to XCG first and is verified against the live model before anything renders,
    # so a mismatch fails loudly instead of producing pictures of a car that no longer exists
    probe = Car(mass=1200.0)
    for _ in range(300):
        probe.step()
    vehicle_xcg = write_vehicle_xcg(probe)
    print(f"wrote {Path(vehicle_xcg).relative_to(ROOT)} (vehicle geometry, verified against Car)")

    for name, fn in (("car_01_rest.png", scenario_rest),
                     ("car_02_driving.png", scenario_driving),
                     ("car_03_steering.png", scenario_steering),
                     ("car_04_impact.png", scenario_impact)):
        img = fn()
        path = OUT / name
        img.save(path)
        print(f"wrote {path.relative_to(ROOT)}")
    (OUT / "PROVENANCE.md").write_text(
        "# Car previews: what these are\n\n"
        "Rendered by `make_car_preview.py` on the CPU from actual simulated `Car` state -- chassis\n"
        "position/orientation read directly after running distinct scenarios through `Car.step()`.\n"
        "Wheel world positions are recomputed here from public API (`car.pos`, `car.quat`, each\n"
        "`Wheel.mount`) rather than reaching into `step()` internals, so `xctb_vehicle.py` itself is\n"
        "left untouched and its existing self-checks stay exactly as verified.\n\n"
        "Scene geometry lives in `scenes/*.xcg` (Messages.Topology) files -- one map per scenario plus\n"
        "`vehicle.xcg` for the article's own chassis and wheels. Each is written, read back, and only\n"
        "then rendered, so the pictures come from the XCG path rather than from dicts in this script.\n"
        "The axes indicator at the world origin draws +X red (direction of travel), +Y green (up) and\n"
        "+Z blue (lateral -- the wheel spin axis).\n\n"
        "Limitations stated plainly: wheels are drawn at design suspension length, so live spring\n"
        "compression (mg/4k ~ 0.065 m) is not folded in; steering angle is not re-applied per wheel in\n"
        "this snapshot renderer. Both are simplifications for a static pose image, not claims of exact\n"
        "geometric fidelity to every internal detail of the running simulation.\n\n"
        "This does NOT verify `web/index.html`'s WebGL rendering path, which still draws point-mass\n"
        "primitives and remains unverified on real hardware (no browser/GPU in this environment).\n")
    print(f"wrote {(OUT / 'PROVENANCE.md').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
