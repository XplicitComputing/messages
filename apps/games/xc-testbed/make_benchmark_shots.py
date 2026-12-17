#!/usr/bin/env python3
"""
make_benchmark_shots -- one image per benchmark element count.

WHY THIS IS NOT THE SDF RENDERER
--------------------------------
The in-game fragment shader sphere-traces an implicit field, which costs O(pixels x bodies)
every march step. That is fine for the handful of articles a player controls, and hopeless at
benchmark scale: 360k pixels x 1e6 bodies per step cannot be rendered here at all.

So these images use a projected-billboard renderer instead:
  * ground is shaded analytically per pixel (ray/plane intersection + the same grid pattern as
    the shader), which costs O(pixels) and scales independently of body count;
  * bodies are projected to screen space and drawn far-to-near as discs or single pixels,
    costing O(N log N);
  * projection matches the shader's camera algebra exactly (ux = 1.6*b/a, uy = 1.6*c/a, with
    pixel radius 1.6*(r/d)*H), so sizes are comparable to SDF renders rather than invented.

Bodies are shown at rest in their release layout -- a static configuration, not an integrated
frame. Each overlay carries the measured kernel cost for that element count, which is the part
that actually varies between cases.
"""
import importlib.util
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from xctb_physics import World          # noqa: E402  kernel only; no protobuf needed here

W, H   = 800, 450                       # [px]
FOV    = 1.0472                         # [rad] matches the shader
RMAX   = 16                             # [px] largest billboard radius drawn as a disc
OUT    = ROOT / "previews" / "benchmark"
FONT_CANDIDATES = ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                   "/System/Library/Fonts/Menlo.ttc")
BODY_RGB   = np.array([0.30, 0.64, 1.00])       # same palette as the shader
GROUND_DK  = np.array([0.10, 0.12, 0.16])
GROUND_LT  = np.array([0.26, 0.31, 0.38])
SKY        = np.array([0.02, 0.03, 0.05])
LIGHT      = np.array([-0.35, -0.55, 0.76]); LIGHT /= np.linalg.norm(LIGHT)


def load_demo_module():
    """Reuse the demo's specimen generation rather than duplicating it here."""
    spec = importlib.util.spec_from_file_location("xc_testbed_mod", ROOT / "xc-testbed.py")
    mod  = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_camera(centre, span):
    """Overview camera framing the whole spread; the game camera follows one body instead."""
    ro = np.array([centre[0], max(8.0, span * 0.45) + 6.0,
                   centre[2] - (span * 1.35 + 20.0)])          # [m] eye
    ta = np.array([centre[0], 2.0, centre[2]])                 # [m] look-at
    fw = ta - ro; fw /= np.linalg.norm(fw)
    rt = np.cross(np.array([0.0, 1.0, 0.0]), fw); rt /= np.linalg.norm(rt)
    up = np.cross(fw, rt)
    return ro, fw, rt, up


def ground_layer(ro, fw, rt, up, fog_ref):
    """Analytic per-pixel ground: ray/plane intersection plus the shader's grid pattern."""
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
    ux = (xs - 0.5 * W) / H                                    # [-] matches shader uv
    uy = ((H - 1 - ys) - 0.5 * H) / H                          # flip: GL y grows upward
    rd = fw[None, None, :] + rt[None, None, :] * (ux[:, :, None] * 1.6) \
         + up[None, None, :] * (uy[:, :, None] * 1.6)
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)

    col = np.broadcast_to(SKY, (H, W, 3)).copy()
    below = rd[:, :, 1] < -1e-6                                # rays that can reach y=0
    t = np.where(below, -ro[1] / np.where(below, rd[:, :, 1], -1.0), 0.0)   # [m]
    hit = below & (t > 0.0) & (t < 20000.0)
    p = ro[None, None, :] + rd * t[:, :, None]                 # [H,W,3] metres

    cell = np.abs((p[:, :, [0, 2]] * 0.5) % 1.0 - 0.5)         # [-] distance to grid edge
    line = np.clip((cell.max(axis=-1) - 0.44) / 0.06, 0.0, 1.0)
    base = GROUND_DK[None, None, :] + (GROUND_LT - GROUND_DK)[None, None, :] * line[:, :, None]
    # Fog is scene-relative: a fixed 0.02/m extinction tuned for metre-scale scenes renders a
    # kilometre-wide layout pure black, which would make every large case unreadable.
    fade = np.exp(-1.2 * t / fog_ref)[:, :, None]               # [-] aerial perspective
    col[hit] = (base * fade)[hit]
    return col


def disc_offsets(radius):
    """Integer pixel offsets inside a disc of the given radius."""
    r = int(np.ceil(radius))
    dy, dx = np.mgrid[-r:r + 1, -r:r + 1]
    keep = (dx * dx + dy * dy) <= radius * radius
    return np.column_stack([dy[keep], dx[keep]])                # [K,2] row,col offsets


def draw_bodies(col, pos, radii, cam, fog_ref):
    """Project bodies and paint them far-to-near so nearer geometry overwrites."""
    ro, fw, rt, up = cam
    v   = pos - ro                                              # [N,3] metres
    a   = v @ fw                                                 # [N] forward distance [m]
    b   = v @ rt
    c   = v @ up
    dist = np.linalg.norm(v, axis=1)                             # [N] metres

    safe_a = np.where(a > 0.5, a, np.nan)
    px = (1.6 * b / safe_a) * H + 0.5 * W                        # [px]
    py = 0.5 * H - (1.6 * c / safe_a) * H                        # [px] row index
    r_px = np.where(dist > 1e-6, 1.6 * (radii / np.maximum(dist, 1e-6)) * H, 0.0)

    vis = np.isfinite(px) & np.isfinite(py) & (a > 0.5)
    vis &= (px > -RMAX) & (px < W + RMAX) & (py > -RMAX) & (py < H + RMAX)
    if not vis.any():
        return col, 0

    order = np.nonzero(vis)[0]          # sample generation order no longer affects the result

    rows_l, cols_l, depth_l, shade_l = [], [], [], []
    for i in order:
        r = min(r_px[i], RMAX)
        cy, cx = int(round(py[i])), int(round(px[i]))
        if r <= 1.0:                                              # sub-pixel: single write
            if 0 <= cy < H and 0 <= cx < W:
                rows_l.append(np.array([cy])); cols_l.append(np.array([cx]))
                depth_l.append(np.array([a[i]])); shade_l.append(np.array([0.85]))
            continue
        offs = disc_offsets(r)                                    # [K,2]
        yy = cy + offs[:, 0]; xx = cx + offs[:, 1]
        inside = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W)
        if not inside.any():
            continue
        ny = offs[inside, 0] / r; nx = offs[inside, 1] / r        # [-] billboard normal xy
        nz = np.sqrt(np.clip(1.0 - nx * nx - ny * ny, 0.0, 1.0))
        lam = np.clip(nx * LIGHT[1] + ny * LIGHT[0] + nz * LIGHT[2], 0.0, 1.0)
        rows_l.append(yy[inside]); cols_l.append(xx[inside])
        depth_l.append(np.full(inside.sum(), a[i]))
        shade_l.append(0.35 + 0.65 * lam)

    if not rows_l:
        return col, 0
    rr = np.concatenate(rows_l).astype(np.int64)
    cc = np.concatenate(cols_l).astype(np.int64)
    dd = np.concatenate(depth_l)                                   # [m] camera-space depth
    sh = np.concatenate(shade_l) * np.exp(-1.2 * dd / fog_ref)     # scene-relative fog [-]

    # NumPy's buffered assignment does not honour order for duplicate indices, so a sorted
    # painter's pass can silently let a far body overwrite a near one. Resolve pixel ownership
    # with an explicit depth buffer instead: unbuffered minimum, then keep only winners.
    flat = rr * W + cc
    zbuf = np.full(H * W, np.inf)
    np.minimum.at(zbuf, flat, dd)                # nearest depth per pixel [m]
    best = dd <= zbuf[flat] + 1e-6               # samples that own their pixel [-]

    col[rr[best], cc[best]] = BODY_RGB[None, :] * sh[best, None]
    return col, len(order)


def measure_kernel(n, mod):
    """Time a few kernel steps so the overlay reports real cost, not an estimate."""
    specs = mod.make_specimens(n)
    w = mod.build_world(n, specs)
    for _ in range(2):
        w.step()
    reps = max(3, min(40, int(2e5 / max(n, 1))))
    t0 = time.perf_counter()
    for _ in range(reps):
        w.step()
    return (time.perf_counter() - t0) / reps * 1e6                # [us/step]


def render_case(n, mod):
    specs = mod.make_specimens(n)
    pos = np.column_stack([specs["x"],                            # [m] rest on the deck
                           specs["rad"],
                           specs["z"]])
    span = float(max(np.abs(specs["x"]).max(), np.abs(specs["z"]).max())) if n else 10.0
    centre = (float(pos[:, 0].mean()), 0.0, float(pos[:, 2].mean()))
    cam = make_camera(centre, max(span, 6.0))

    # Fog reference: distance to the farthest corner of the layout, so contrast survives every
    # scale instead of being tuned to one.
    ro = cam[0]
    top_y = float(specs["rad"].max()) if n else 1.0               # [m]
    corners = np.array([[cx, cy, cz] for cx in (centre[0] - span, centre[0] + span)
                        for cy in (0.0, top_y)
                        for cz in (centre[2] - span, centre[2] + span)])
    fog_ref = float(np.linalg.norm(corners - ro, axis=1).max())

    col = ground_layer(*cam, fog_ref)
    col, drawn = draw_bodies(col, pos, specs["rad"], cam, fog_ref)
    img = Image.fromarray((np.clip(col, 0, 1) * 255).astype(np.uint8))

    us_step = measure_kernel(n, mod)
    frame_us = us_step * 4                                        # 4 substeps per 60 fps frame
    fits = "real-time" if frame_us <= 1e6 / 60 else f"{frame_us/1e3:.0f} ms/frame"

    draw = ImageDraw.Draw(img)
    font = None
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            font = ImageFont.truetype(path, 15); break
    if font is None:
        font = ImageFont.load_default()
    lines = [f"{n:,} elements", 
             f"kernel {us_step:,.0f} us/step  ->  {fits}",
             "projected billboards + analytic ground (not the SDF marcher)"]
    y = 12
    for text in lines:
        draw.text((14, y), text, fill=(232, 237, 245), font=font)
        y += 19
    return img, drawn, fog_ref


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    mod = load_demo_module()
    sizes = [int(s) for s in sys.argv[1:]] or list(mod.BENCH_SIZES)
    for n in sizes:
        t0 = time.perf_counter()
        img, drawn, fog_ref = render_case(n, mod)
        path = OUT / f"benchmark_{n}_elements.png"
        img.save(path)
        print(f"wrote {path.relative_to(ROOT)}  "
              f"({drawn:,}/{n:,} bodies on screen, fog_ref={fog_ref:,.0f} m, "
              f"{time.perf_counter()-t0:.1f}s)")

    (OUT / "PROVENANCE.md").write_text(
        "# Benchmark images: what these are\n\n"
        "Rendered by `make_benchmark_shots.py` with a **projected-billboard** renderer, because\n"
        "the in-game SDF sphere tracer costs O(pixels x bodies) per march step and cannot be\n"
        "evaluated at benchmark scale outside a GPU.\n\n"
        "* Ground: analytic ray/plane intersection with the shader's grid pattern -- O(pixels).\n"
        "* Bodies: projected to screen space, drawn far-to-near as discs or single pixels --\n"
        "  O(N log N). Projection algebra matches the shader (ux = 1.6*b/a, radius 1.6*(r/d)*H).\n"
        "* Bodies are shown at rest in their release layout, not mid-integration.\n"
        "* The overlay reports measured kernel cost for that element count -- that is the figure\n"
        "  that differs between cases; the picture illustrates scale, not simulation state.\n\n"
        "Not evidence that the GLSL renders correctly on real hardware. See ../PROVENANCE.md.\n")
    print(f"wrote {(OUT / 'PROVENANCE.md').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
