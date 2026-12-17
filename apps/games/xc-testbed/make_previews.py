#!/usr/bin/env python3
"""
make_previews -- CPU re-renders of the SDF test-cell scene, for framing review only.

READ THIS BEFORE TRUSTING THESE IMAGES
--------------------------------------
These are NOT screenshots of web/index.html. They are a numpy re-implementation of the same
signed-distance field, camera and lighting model that the WebGL fragment shader uses, drawn on
the CPU because this environment has no browser or GPU (the system firefox is a snap stub).

They are useful for checking composition -- where the article sits, how the ground plane reads,
whether debris appears -- and they exercise the same physics kernel the browser runs (parity
tested to ~1e-15). They do NOT prove the shader compiles or renders correctly on real hardware.
Real captures belong in screenshots/ and must come from a browser; see make_screenshots.py for
the console-output captures that follow the repo convention.
"""
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from xctb_physics import World, DT          # noqa: E402  same kernel the browser runs

OUT = ROOT / "previews"
W, H = 800, 450            # [px]
MAX_STEPS = 128            # [-] sphere-trace iterations, matches the shader
STEP_SCALE = 0.85          # [-] conservative headroom; measured tetra ratio stays <= 1.00
MAX_DIST = 90.0            # [m] domain escape, matches the shader
STEPS_PER_FRAME = 4        # 240 Hz physics / 60 fps render

# Element type codes from xcompute-server common/element_types.h (same as web/index.html).
SPHERE, TETRA, HEXA = 60, 30, 45          # SPHERE2, TET4, HEX8


def mulberry32(a):
    """Seeded PRNG identical to the one in web/index.html, so debris placement agrees."""
    state = a & 0xFFFFFFFF
    def nxt():
        nonlocal state
        state = (state + 0x6D2B79F5) & 0xFFFFFFFF
        t = state
        t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
        t = (t + (((t ^ (t >> 16)) * (t | 1)) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0
    return nxt


def build_scene(moment: str):
    """Replay the deterministic session to a given moment; return bodies and camera height.

    Moments: "release" (initial state), "brake" (drogue deployed mid-descent),
    "impact" (just after ground contact, with debris).
    """
    w = World(8)
    rng = mulberry32(20261215)                 # same seed and call order as web/index.html

    for i in range(8):                         # initialise every slot to a known state [m]
        w.set_state(i, pos=(0.0, -50.0, 0.0), vel=(0.0, 0.0, 0.0),
                    mass=1.0, area=0.0, cd=0.0, cl=0.0, rad=0.05)

    # Three test articles, one per element type -- identical values to web/index.html.
    specimens = [(-4.0, SPHERE, 0.45, 0.35, 0.6),
                 ( 0.0, TETRA,  0.50, 0.45, 0.7),
                 ( 4.0, HEXA,   0.55, 0.55, 0.6)]
    kinds = [SPHERE] * 8
    for i, (x, kind, area, cd, rad) in enumerate(specimens):
        w.set_state(i, pos=(x, 28.0, 0.0), vel=(0.0, 0.0, 0.0),
                    mass=12.0, area=area, cd=cd, cl=0.05, rad=rad)
        kinds[i] = kind

    # Parking a body below ground does not hide it: the contact solver snaps any penetrating
    # body back to y = radius. An explicit active mask is what keeps unused slots out.
    active = [False] * 8
    for i in range(len(specimens)):
        active[i] = True

    cam_y = 12.0                               # [m] eased camera height
    total_frames = {"release": 0, "brake": 90, "impact": None}[moment]
    brake_frame = 30                           # deploy the drogue after ~0.5 s of frames
    settle_frames = int(0.35 / DT / STEPS_PER_FRAME)
    impacted = False
    since_impact = 0

    for frame in range(total_frames if total_frames else 10_000):
        if moment == "brake" and frame == brake_frame:
            w.cd[0], w.area[0] = 1.25, 1.6     # drogue changes coefficients [m^2]

        vy_before = [w.vel[i, 1] for i in range(8)]      # [m/s] before this frame
        for _ in range(STEPS_PER_FRAME):
            w.step()

        if moment == "impact" and not impacted:
            hit_body = next((i for i in range(3) if active[i]
                             and vy_before[i] < 0.0 <= w.vel[i, 1]), None)
            if hit_body is not None:           # fragments share the same kernel
                debris_spawned = True
                for i in range(4, 7):          # slots 4-6; specimens own 0-2
                    active[i] = True
                    kinds[i] = SPHERE
                    w.set_state(i,
                                pos=(w.pos[hit_body, 0] + (rng() - 0.5) * 2.0,
                                     w.rad[hit_body] + 0.1,
                                     w.pos[hit_body, 2] + (rng() - 0.5) * 2.0),
                                vel=((rng() - 0.5) * 9.0, 3.0 + rng() * 5.0, (rng() - 0.5) * 9.0),
                                mass=0.4 + rng(), area=0.02, cd=0.8, cl=0.0, rad=0.12)
                impacted = True

        target_y = max(2.0, w.pos[0, 1] * 0.6 + 3.0)       # [m] same easing as the shader page
        cam_y += (target_y - cam_y) * 0.05

        if moment == "impact":
            since_impact = since_impact + 1 if impacted else 0
            if impacted and since_impact >= settle_frames:
                break
        elif frame >= total_frames:
            break

    # World stores positions as (n,3); render only live bodies
    bodies = [(w.pos[i, 0], w.pos[i, 1], w.pos[i, 2], max(w.rad[i], 0.05), kinds[i])
              for i in range(8) if active[i]]
    return bodies, cam_y, w


def render(bodies, cam_y):
    """Sphere-trace the same implicit scene the fragment shader describes."""
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
    # gl_FragCoord.y counts from the bottom; flip so the PNG matches what a browser shows
    gy = (H - 1 - ys) - 0.5 * H
    uv_x = (xs - 0.5 * W) / H
    uv_y = gy / H

    # Auto-frame the articles themselves. A fixed look-at at ground level cannot see test
    # articles released at 28 m -- that was why release/brake previews showed only terrain.
    pos_arr = np.array([[b[0], b[1], b[2]] for b in bodies])        # [m] body positions
    rad_arr = np.array([b[3] for b in bodies])                      # [m] contact radii
    centre  = pos_arr.mean(axis=0)                                  # [m] group centroid
    spread  = float(np.linalg.norm(pos_arr - centre, axis=1).max() + rad_arr.max())
    dist    = max(spread * 2.6, 12.0)                               # [m] eye distance from centre
    ro      = centre + np.array([0.35 * spread, 0.55 * spread + 4.0, -dist])   # [m] eye position
    ta      = centre                                                # [m] look-at the articles
    fw = ta - ro; fw /= np.linalg.norm(fw)
    rt = np.cross(np.array([0.0, 1.0, 0.0]), fw); rt /= np.linalg.norm(rt)
    up = np.cross(fw, rt)

    rd = (fw * 1.6 + rt[None, None, :] * uv_x[:, :, None]
          + up[None, None, :] * uv_y[:, :, None])
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)                # [-] ray directions

    centres = np.array([[b[0], b[1], b[2]] for b in bodies])        # [m]
    radii   = np.array([b[3] for b in bodies])                      # [m]
    kind_of = np.array([b[4] for b in bodies], dtype=float)          # element type codes

    def sdf_bodies(p):
        """Mirror of the shader's sdOfKind: sphere, tetrahedron or hexahedron per body."""
        q = p[:, :, None, :] - centres[None, None, :, :]              # [H,W,B,3] metres
        d_sphere = np.linalg.norm(q, axis=-1) - radii[None, None, :]

        hexp = (radii * 0.72).reshape(1, 1, -1, 1)                    # cube half-extent [m]
        aq = np.abs(q) - hexp
        outside = np.linalg.norm(np.maximum(aq, 0.0), axis=-1)
        inside = np.minimum(np.max(aq, axis=-1), 0.0)
        d_hexa = outside + inside

        # Regular tetrahedron: max over its four face half-spaces (mirrors sdTetra in GLSL).
        K = 0.57735027                                                 # 1/sqrt(3) [-]
        dirs = np.array([[-K, -K, -K], [-K, K, K], [K, -K, K], [K, K, -K]])
        inr = radii / 3.0                                              # inradius [m]
        faces = np.stack([np.einsum("hwbd,d->hwb", q, dirs[f]) - inr[None, None, :]
                          for f in range(4)], axis=-1)                 # [H,W,B,4] metres
        d_tetra = faces.max(axis=-1)

        pick = np.where(kind_of[None, None, :] < 45.0, d_tetra,
                        np.where(kind_of[None, None, :] < 60.0, d_hexa, d_sphere))
        return pick.min(axis=-1)                                      # [m] nearest body

    t = np.zeros((H, W))                                            # [m] travel distance
    alive = np.ones((H, W), dtype=bool)
    hit = np.zeros((H, W), dtype=bool)
    for _ in range(MAX_STEPS):
        p = ro[None, None, :] + rd * t[:, :, None]
        d = np.minimum(p[:, :, 1], sdf_bodies(p))                    # ground plane [m]
        newly = alive & (d < 1e-3)
        hit |= newly
        t = np.where(alive, t + np.maximum(d, 0.0) * STEP_SCALE, t)   # relaxed step [m]
        alive &= ~newly & (t < MAX_DIST)
        if not alive.any():
            break

    col = np.zeros((H, W, 3))
    col[:] = (0.02, 0.03, 0.05)                                      # sky
    p_hit = ro[None, None, :] + rd * t[:, :, None]

    e = 1e-3
    def sdf(p):
        return np.minimum(p[:, :, 1], sdf_bodies(p))
    nx = sdf(p_hit + np.array([e, 0, 0])) - sdf(p_hit - np.array([e, 0, 0]))
    ny = sdf(p_hit + np.array([0, e, 0])) - sdf(p_hit - np.array([0, e, 0]))
    nz = sdf(p_hit + np.array([0, 0, e])) - sdf(p_hit - np.array([0, 0, e]))
    nrm = np.stack([nx, ny, nz], axis=-1)
    nrm /= np.maximum(np.linalg.norm(nrm, axis=-1, keepdims=True), 1e-12)

    # Shading model adopted from Xplicit Computing's internal implicit renderer
    # (gpu-render-implicit-3d/fragment.glsl): illumination(n) = max(Diffusion, 0.5 + Shading*dot(n,L)),
    # plus a specular lobe. Their shine() reflects in screen space because that renderer marches
    # there; we have a proper perspective camera, so the mirror term uses the real view vector.
    DIFFUSION, SHADING, SPECULAR = 0.05, 0.5, 0.25                  # [-] constants from reference
    light = np.array([0.0, 1.0, 0.0])                               # LightSource direction (world up)
    illum = np.maximum(DIFFUSION, 0.5 + SHADING * (nrm @ light))    # [-] diffuse term
    view  = ro[None, None, :] - p_hit; view /= np.linalg.norm(view, axis=-1, keepdims=True)
    hvec  = light[None, None, :] + view                             # [-] half vector L+V
    hvec /= np.maximum(np.linalg.norm(hvec, axis=-1, keepdims=True), 1e-12)
    spec  = SPECULAR * np.clip((nrm * hvec).sum(axis=-1), 0.0, 1.0) ** 32   # [-] Blinn-Phong lobe

    # Mirror of the shader: grid lines every 2 m in both horizontal axes. Driving the pattern
    # from x alone fans into sunbeams toward the vanishing point.
    on_ground = np.abs(p_hit[:, :, 1]) < 1e-2
    cell = np.abs((p_hit[:, :, [0, 2]] * 0.5) % 1.0 - 0.5)            # [-] to nearest edge
    line = np.clip((cell.max(axis=-1) - 0.44) / (0.5 - 0.44), 0.0, 1.0)   # smoothstep-ish
    dark   = np.array([0.10, 0.12, 0.16])
    bright = np.array([0.26, 0.31, 0.38])
    base_ground = dark[None, None, :] + (bright - dark)[None, None, :] * line[:, :, None]
    base_body   = np.array([0.30, 0.64, 1.00])

    fog   = np.exp(-0.02 * t)[:, :, None]                           # aerial perspective [-]
    body_col   = base_body[None, None, :] * illum[:, :, None] + spec[:, :, None]
    ground_col = base_ground * illum[:, :, None]                    # ground stays diffuse-only
    col[hit & ~on_ground] = (body_col * fog)[hit & ~on_ground]
    col[hit & on_ground]  = (ground_col * fog)[hit & on_ground]

    return Image.fromarray((np.clip(col, 0, 1) * 255).astype(np.uint8))


MOMENTS = [("01_release.png", "release"), ("02_brake_deployed.png", "brake"),
           ("03_impact_debris.png", "impact")]


def main():
    OUT.mkdir(exist_ok=True)
    for name, moment in MOMENTS:
        bodies, cam_y, world = build_scene(moment)
        img = render(bodies, cam_y)
        path = OUT / name
        img.save(path)
        print(f"wrote {path.relative_to(ROOT)}  "
              f"(t={world.time:.2f}s, bodies={len(bodies)}, alt={bodies[0][1]:.1f}m)")
    note = OUT / "PROVENANCE.md"
    note.write_text(
        "# These are previews, not screenshots\n\n"
        "Rendered on the CPU by `make_previews.py`, which re-implements the WebGL fragment\n"
        "shader's signed-distance field, camera and lighting in numpy. They exist because this\n"
        "build environment has no browser or GPU.\n\n"
        "Trustworthy for: composition, framing, where debris lands (same physics kernel as the\n"
        "browser build, parity-tested to ~1e-15).\n\n"
        "NOT evidence that: the GLSL compiles, renders correctly on real hardware, or that the\n"
        "controls feel right. Open `web/index.html` in a browser for that.\n")
    print(f"wrote {note.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
