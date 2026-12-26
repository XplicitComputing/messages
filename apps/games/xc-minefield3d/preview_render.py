#!/usr/bin/env python3
"""preview_render.py - headless "screenshots": software ray-marcher mirroring web/renderer.js FRAG.

Same spec as the GPU client — boundary-clamped hybrid stepping over the id field, same orbit
camera math, same band materials / Lambert key light / fog / gamma — implemented independently in
numpy + Pillow. Two implementations of one convention cross-check each other; these PNGs are the
bundle's preview artifacts (digit decals omitted: they live on the GPU atlas side).

Usage: python3 preview_render.py [--out previews] [--w 640 --h 480]
Scenes: fresh board / mid-game cavities / slice section / post-detonation exposure.
"""
import argparse
import os

import numpy as np

from game3d import Game3D, HIDDEN, REVEAL_BASE, COUNT_BAND, FLAGGED, MINE, EXPLODED

try:
    from PIL import Image
except ImportError:                                              # graceful degradation is run_tests' job
    Image = None

# ---- materials / lighting mirror renderer.js FRAG shade() [-] ------------------
BG_LO = np.array([0.05, 0.06, 0.09]); BG_HI = np.array([0.10, 0.12, 0.17])
COL_SHELL   = np.array([0.62, 0.66, 0.72])                       # brushed metal [-]
COL_FLAG    = np.array([0.85, 0.25, 0.15])                       # signal red [-]
COL_MINE    = np.array([0.30, 0.30, 0.34])                       # exposed ordnance [-]
COL_CRATER  = np.array([0.12, 0.11, 0.11])                       # charred [-]
KEY = np.array([0.5, 0.9, 0.35]); KEY /= np.linalg.norm(KEY)     # key light dir [-]
TAN_HALF = np.tan(np.radians(40.0) / 2.0)                         # aov 40 deg like app default [-]
OUTSIDE = 999                                                     # sentinel id: no geometry [-]

def orbit_camera(yaw, pitch, dist_k, n, h):
    """Port of renderer.js orbitCamera; target = board center [m]."""
    L = n * h; target = np.array([L / 2.0] * 3)                   # [m]
    cp, sp = np.cos(pitch), np.sin(pitch); d = dist_k * L         # [m]
    ro = target + d * np.array([cp * np.sin(yaw), sp, cp * np.cos(yaw)])
    f = target - ro; f /= np.linalg.norm(f)                       # forward [-]
    r = np.cross(f, [0.0, 1.0, 0.0])                              # right = fwd x worldUp [-]
    if np.linalg.norm(r) < 1e-6: r = np.array([1.0, 0.0, 0.0])
    r /= np.linalg.norm(r); u = np.cross(r, f)                    # up [-]
    return ro, r, u, f

def render(ids, n, h, cam, W=640, Hpx=480, clip_z=None, max_steps=220):
    """Vectorized sphere tracer over the pixel grid -> (uint8 RGB [H,W,3], hit_rate [-])."""
    ro, right, up, fwd = cam; L = n * h                           # [m] board edge

    # ---- pixel rays (GL convention: y up; image row 0 = top) --------------------
    xs = np.arange(W) + 0.5; ys = np.arange(Hpx) + 0.5            # px [-]
    ndc_x = (2 * xs - W) / Hpx                                    # [W] aspect-corrected
    ndc_y = (Hpx - 2 * ys) / Hpx                                  # [H] y up
    rd = (fwd[None, None, :] + TAN_HALF * (right[None, None, :] * ndc_x[None, :, None]
                                           + up[None, None, :] * ndc_y[:, None, None]))
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)              # [H,W,3] ray dirs [-]

    grad = (0.5 + 0.5 * ndc_y).reshape(Hpx, 1, 1)                 # bg gradient per row [-]
    col = BG_LO.reshape(1, 1, 3) + grad * (BG_HI - BG_LO).reshape(1, 1, 3)
    col = np.broadcast_to(col, (Hpx, W, 3)).copy()                # [H,W,3]

    # ---- board AABB clip per pixel: slab against [0,L]^3 -> tEnter/tExit [m] -----
    t_in = np.zeros((Hpx, W)); t_out = np.full((Hpx, W), 1e9); miss = np.zeros((Hpx, W), bool)
    for a in range(3):
        rda = rd[..., a]; pa = ro[a]                              # [m], [-]
        par = np.abs(rda) < 1e-12
        safe_r = np.where(par, 1.0, rda)
        ta = (0.0 - pa) / safe_r; tb = (L - pa) / safe_r          # [m] slab crossings
        lo = np.minimum(ta, tb); hi = np.maximum(ta, tb)
        miss |= par & ((pa < 0.0) | (pa > L))                     # parallel ray outside slab: miss
        t_in = np.maximum(t_in, lo); t_out = np.minimum(t_out, hi)
    alive = (~miss) & (t_in <= t_out)
    tEnter = np.where(alive, np.maximum(t_in, 0.0), 0.0)          # [m]
    t = tEnter + 1e-5                                             # start just inside

    hit = np.zeros((Hpx, W), bool); t_hit = np.zeros_like(t)
    s_hit = np.zeros((Hpx, W), np.int64); q_hit = np.zeros((Hpx, W, 3))
    rd_hit = np.zeros((Hpx, W, 3))                                # ray dir at hit [-] (normal guard)

    for _ in range(max_steps):
        act = alive & ~hit                                        # marching pixels [-]
        if not act.any(): break
        p = ro[None, None, :] + rd * t[..., None]                 # [m] sample points
        c = np.floor(p / h).astype(np.int64)                      # cell loc via fold algebra [-]
        inb = (c >= 0).all(-1) & (c < n).all(-1)
        cc = np.clip(c, 0, n - 1)
        flat = (cc[..., 2] * n + cc[..., 1]) * n + cc[..., 0]     # R16UI layout == fold convention
        s = np.where(inb, ids[flat], OUTSIDE)                     # exact id fetch [-]

        revealed = (s >= REVEAL_BASE) & (s < REVEAL_BASE + COUNT_BAND)
        clipped = (p[..., 2] > clip_z) if clip_z is not None else False   # INTERSECT-style skip
        void = (~inb) | revealed | np.asarray(clipped)

        # ---- distToExit: exact slab crossing of the current cell [m] -------------
        d_exit = np.full((Hpx, W), 1e9)
        for a in range(3):
            rda = rd[..., a]; pa_a = p[..., a]; ca = c[..., a].astype(float)
            plane = np.where(rda > 0.0, (ca + 1.0) * h, ca * h)   # exit face ahead [m]
            par = np.abs(rda) < 1e-9
            d = np.maximum((plane - pa_a) / np.where(par, 1.0, rda), 0.0)
            d_exit = np.minimum(d_exit, np.where(par, 1e9, d))

        # ---- geometry distance for non-void pixels (mirror FRAG map()) -----------
        q = p - (c.astype(float) + 0.5) * h                       # cell-local [m]
        qq = np.abs(q) - 0.5 * h                                  # sdfops cuboid: exact box SDF [m]
        d_box = (np.linalg.norm(np.maximum(qq, 0.0), axis=-1)
                 + np.minimum(np.max(qq, axis=-1), 0.0))
        is_mine = (s == MINE) | (s == EXPLODED)                   # SPHERE2 leaf placeholder r=0.42h [m]
        d_geom = np.where(is_mine, np.linalg.norm(q, axis=-1) - 0.42 * h, d_box)
        d_geom = np.where(void | (~inb), 1e9, d_geom)

        eps = np.maximum(2e-5, 3e-4 * t)                          # hit tolerance [m], screen-scaled
        hit_now = act & (~void) & (d_geom < eps)
        first = hit_now & ~hit                                    # record surface on first contact
        hit |= hit_now                                            # stop marching these pixels
        t_hit = np.where(first, t, t_hit); s_hit = np.where(first, s, s_hit)
        q_hit = np.where(first[..., None], q, q_hit)
        rd_hit = np.where(first[..., None], rd, rd_hit)

        step = np.where(void, d_exit, np.minimum(d_geom, d_exit)) + 1e-7   # boundary-clamped [m]
        t = np.where(act, t + np.maximum(step, 0.0), t)
        alive &= t <= t_out                                       # exited board volume -> background

    # ---- shade hits: exact normals, band materials, Lambert, fog, gamma [-] ------
    out = col.copy()
    if hit.any():
        qh = q_hit[hit]; sh = s_hit[hit]; th = t_hit[hit]         # [K,...] hit subsets
        nrm = np.zeros_like(qh)
        mine_m = (sh == MINE) | (sh == EXPLODED)                  # radial normal for spheres [-]
        if mine_m.any():
            v = qh[mine_m]; nrm[mine_m] = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        box_m = ~mine_m                                           # dominant-axis face normal [-]
        if box_m.any():
            qb = qh[box_m]; dom = np.argmax(np.abs(qb), axis=-1)
            sgn = np.sign(np.take_along_axis(qb, dom[..., None], -1))[..., 0]
            rows = np.arange(qb.shape[0])
            for a in range(3):
                sel = dom == a
                nrm[rows[sel], a] = sgn[sel]
            # edge-tie guard: exact cell-edge pixels can tie axes; keep normals front-facing [-]
            backfacing = np.einsum("ij,ij->i", nrm[box_m], rd_hit[hit][box_m]) > 0.0
            if backfacing.any():
                nrm[np.nonzero(box_m)[0][backfacing]] *= -1.0
        base = np.tile(COL_SHELL, (qh.shape[0], 1))               # default: hidden shell [-]
        for val, cval in ((FLAGGED, COL_FLAG), (MINE, COL_MINE), (EXPLODED, COL_CRATER)):
            m = sh == val; base[m] = cval                         # band material table [-]
        lambert = np.maximum(nrm @ KEY, 0.0)                      # [-]
        lit = base * (0.28 + 0.72 * lambert)[:, None]             # ambient + key [-]
        fog = np.exp(-0.6 * np.maximum(th - tEnter[hit], 0.0) / L)[:, None]   # depth cue [m]->[-]
        out[hit] = lit * fog

    out = (np.clip(out, 0.0, 1.0) ** (1.0 / 2.2) * 255.0).astype(np.uint8)     # gamma -> sRGB [-]
    return out, float(hit.mean())

def save(img, path):
    Image.fromarray(img, "RGB").save(path)                        # PNG via Pillow
    print(f"wrote {path} ({img.shape[1]}x{img.shape[0]} px)")

def main():
    ap = argparse.ArgumentParser(description="render id-field previews (software ray-marcher)")
    ap.add_argument("--out", default="previews")
    ap.add_argument("--w", type=int, default=640)
    ap.add_argument("--h", type=int, default=480)
    a = ap.parse_args()
    if Image is None: raise SystemExit("pillow required (pip install pillow)")
    os.makedirs(a.out, exist_ok=True)

    n, h = 8, 0.01                                                # cells [-], pitch [m]
    g = Game3D(n, 12, seed=7)                                     # one board tells the whole story
    cam_iso = orbit_camera(yaw=0.65, pitch=0.42, dist_k=2.6, n=n, h=h)

    img, rate = render(g.ids, n, h, cam_iso, a.w, a.h)            # scene 1: fresh board
    save(img, os.path.join(a.out, "01_fresh_board.png")); print(f"  hit rate {rate:.1%}")
    assert rate > 0.05, "fresh-board render looks empty — marcher suspect"

    first = int(g.grid.unfold((4, 3, 5), (n,) * 3))               # scene 2: mid-game cavities
    opened = g.reveal(first)
    img, rate = render(g.ids, n, h, cam_iso, a.w, a.h)
    save(img, os.path.join(a.out, "02_midgame_cavities.png")); print(f"  {len(opened)} cells opened; hit rate {rate:.1%}")

    cam_sec = orbit_camera(yaw=0.65, pitch=0.95, dist_k=2.4, n=n, h=h)   # scene 3: slice section
    img, rate = render(g.ids, n, h, cam_sec, a.w, a.h, clip_z=5 * h)     # keep p.z <= 5h [m]
    save(img, os.path.join(a.out, "03_slice_section.png")); print(f"  section at z<=5h; hit rate {rate:.1%}")

    mine_c = next(int(c) for c in range(n ** 3) if g.mines[c])    # scene 4: post-detonation exposure
    g.detonate(mine_c)
    for c in range(n ** 3):                                       # full board reveal (web UI parity):
        if not g.mines[c] and g.ids[c] == HIDDEN: g.reveal(c)     # mines visible through opened windows
    cam_close = orbit_camera(yaw=0.9, pitch=0.5, dist_k=2.1, n=n, h=h)
    img, rate = render(g.ids, n, h, cam_close, a.w, a.h)
    save(img, os.path.join(a.out, "04_post_detonation.png")); print(f"  mines exposed; hit rate {rate:.1%}")

    print("preview_render OK — 4 scenes written (software marcher mirrors renderer.js FRAG spec)")

if __name__ == "__main__":
    main()
