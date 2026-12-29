#!/usr/bin/env python3
"""preview_render.py — headless "screenshots": software ray-AABB renderer mirroring web/app.js.

Same scene spec as the GPU client — SI block dimensions, table top at y = 0 [m],
floor at FLOOR_Y, orbit framing from app.js initial camera, wood blocks with a
Lambert key light + hemisphere ambient, fog-tinted background gradient — implemented
independently in numpy + Pillow. Two implementations of one convention cross-check
each other; these PNGs are the bundle's preview artifacts.

Usage: python3 preview_render.py [--out previews] [--w 640 --h 480]
Scenes: fresh tower / mid-game gaps / placement ghost / collapsed final state.
Scene 04 renders previews/collapse_final.json — the actual end state of the
kinetics collapse (web/collapse.js via web/collapse_dump.mjs) — falling back
to a deterministic scatter only if that dump is absent.
"""
import argparse
import os
import sys

try:
    import numpy as np
    from PIL import Image
except ImportError:                                              # graceful degradation is run_tests' job
    np = None; Image = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jenga_core as JC  # noqa: E402

# ---- materials / lighting mirror app.js [-] -------------------------------------
BG_LO = np.array([0.05, 0.06, 0.09]); BG_HI = np.array([0.10, 0.12, 0.17])
WOOD = np.array([0.79, 0.62, 0.39])                             # block base [-]
TABLE_COL = np.array([0.42, 0.29, 0.18])                        # table top [-]
FLOOR_COL = np.array([0.14, 0.15, 0.18])                        # floor [-]
GHOST_COL = np.array([0.56, 0.82, 0.48])                        # placement ghost [-]
KEY = np.array([0.35, 0.7, 0.25]); KEY /= np.linalg.norm(KEY)   # sun dir (app.js) [-]
TAN_HALF = np.tan(np.radians(42.0) / 2.0)                       # fov 42 deg like app.js [-]


def camera_from_offset(target, offset):
    """Orbit basis from a target + eye offset [m] (app.js framing convention)."""
    ro = np.asarray(target, float) + np.asarray(offset, float)
    f = np.asarray(target, float) - ro; f /= np.linalg.norm(f)   # forward [-]
    r = np.cross(f, [0.0, 1.0, 0.0])                             # right = fwd x worldUp [-]
    if np.linalg.norm(r) < 1e-6: r = np.array([1.0, 0.0, 0.0])
    r /= np.linalg.norm(r); u = np.cross(r, f)                   # up [-]
    return ro, r, u, f


def _slab(ro, rd, lo, hi):
    """Vectorized AABB slab test -> (t_enter [m], axis, sign) for entry face."""
    tmin = np.full(rd.shape[:2], -np.inf); tmax = np.full(rd.shape[:2], np.inf)
    axis = np.zeros(rd.shape[:2], np.int8); sign = np.ones(rd.shape[:2])
    for a in range(3):
        rda = rd[..., a]; pa = ro[a]
        par = np.abs(rda) < 1e-12
        tmax = np.where(par & ((pa < lo[a]) | (pa > hi[a])), -np.inf, tmax)   # parallel + outside: miss
        safe = np.where(par, 1.0, rda)
        ta = (lo[a] - pa) / safe; tb = (hi[a] - pa) / safe       # [m] slab crossings
        t_near = np.minimum(ta, tb); t_far = np.maximum(ta, tb)
        better = t_near > tmin
        axis = np.where(better, a, axis)
        sign = np.where(better, np.where(rda < 0, 1.0, -1.0), sign)   # outward normal sign [-]
        tmin = np.maximum(tmin, t_near); tmax = np.minimum(tmax, t_far)
    hit = (tmin <= tmax) & (tmax > 0)
    return np.where(hit, np.maximum(tmin, 0.0), np.inf), axis, sign


def render(blocks, cam, W=640, Hpx=480, ghost=None):
    """Ray-AABB trace over the pixel grid -> (uint8 RGB [H,W,3], hit_rate [-])."""
    ro, right, up, fwd = cam
    xs = np.arange(W) + 0.5; ys = np.arange(Hpx) + 0.5           # px [-]
    ndc_x = (2 * xs - W) / Hpx                                   # [W] aspect-corrected
    ndc_y = (Hpx - 2 * ys) / Hpx                                 # [H] y up
    rd = (fwd[None, None, :] + TAN_HALF * (right[None, None, :] * ndc_x[None, :, None]
                                           + up[None, None, :] * ndc_y[:, None, None]))
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)             # [H,W,3] ray dirs [-]

    grad = (0.5 + 0.5 * ndc_y).reshape(Hpx, 1, 1)
    col = BG_LO.reshape(1, 1, 3) + grad * (BG_HI - BG_LO).reshape(1, 1, 3)
    col = np.broadcast_to(col, (Hpx, W, 3)).copy()               # [H,W,3]
    best_t = np.full((Hpx, W), np.inf)                           # nearest hit distance [m]

    def shade(base, normal):
        diff = np.maximum(0.0, normal @ KEY)                     # Lambert [-]
        amb = 0.45 + 0.25 * (normal[..., 1] * 0.5 + 0.5)         # hemisphere ambient [-]
        return base * (amb + 0.55 * diff)[..., None]

    def trace_aabb(lo, hi, base_fn):
        nonlocal best_t, col
        t, axis, sign = _slab(ro, rd, lo, hi)
        m = t < best_t
        if not m.any(): return
        normal = np.zeros(rd.shape); normal[..., 0] = np.where(axis == 0, sign, 0.0)
        normal[..., 1] = np.where(axis == 1, sign, 0.0)
        normal[..., 2] = np.where(axis == 2, sign, 0.0)
        p = ro[None, None, :] + rd * np.where(np.isfinite(t), t, 0.0)[..., None]   # [m] hit points
        col[m] = shade(base_fn(p, axis), normal)[m]
        best_t = np.where(m, t, best_t)

    def wood_base(bid):
        tint = 0.94 + 0.12 * (((bid * 2654435761) % 100) / 100.0)   # deterministic per-block [-]
        return lambda p, axis: (0.92 + 0.08 * np.sin(p[..., 0] * 220.0))[..., None] * (WOOD * tint)

    for b in blocks:
        # _dx/_dy/_dz override the upright footprint (flat bodies from collapse_final.json)
        if '_dx' in b:
            dx, dy, dz = b['_dx'], b['_dy'], b['_dz']
        else:
            dx, dz = JC.footprint(b); dy = JC.BLOCK_H                              # [m]
        trace_aabb([b['x'] - dx / 2, b['y'] - dy / 2, b['z'] - dz / 2],
                   [b['x'] + dx / 2, b['y'] + dy / 2, b['z'] + dz / 2], wood_base(b['id']))
    trace_aabb([-JC.TABLE_HALF_X, -0.05, -JC.TABLE_HALF_Z],
               [JC.TABLE_HALF_X, 0.0, JC.TABLE_HALF_Z], lambda p, axis: TABLE_COL)

    # floor plane y = FLOOR_Y [m]
    with np.errstate(divide='ignore', invalid='ignore'):
        tf = (JC.FLOOR_Y - ro[1]) / rd[..., 1]
    m = (tf > 0) & (tf < best_t)
    if m.any():
        normal = np.zeros(rd.shape); normal[..., 1] = 1.0
        col[m] = shade(FLOOR_COL, normal)[m]
        best_t = np.where(m, tf, best_t)

    if ghost is not None:                                        # translucent placement ghost
        dx, dz = JC.footprint(ghost)
        t, _, _ = _slab(ro, rd, [ghost['x'] - dx / 2, ghost['y'] - JC.BLOCK_H / 2, ghost['z'] - dz / 2],
                        [ghost['x'] + dx / 2, ghost['y'] + JC.BLOCK_H / 2, ghost['z'] + dz / 2])
        m = t < best_t
        col[m] = 0.55 * col[m] + 0.45 * GHOST_COL                # alpha blend [-]

    hit_rate = float(np.mean(best_t < np.inf))                   # [-]
    return (np.clip(col, 0, 1) * 255).astype(np.uint8), hit_rate


def save(img, path):
    Image.fromarray(img).save(path)


def framing(layers, yaw_deg=45.0):
    """app.js initial framing: target at 45% tower height, eye offset rotated by yaw."""
    h = layers * JC.BLOCK_H                                      # [m]
    d = h * 1.05 + 0.28                                          # [m] horizontal reach
    a = np.radians(yaw_deg)
    # pitch ~16 deg: top rays (half-fov 21 deg) clear the horizon -> sky visible
    return camera_from_offset([0, h * 0.45, 0], [d * np.sin(a), d * 0.29, d * np.cos(a)])


def main():
    ap = argparse.ArgumentParser(description='headless preview renders for jenga3d')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'previews'))
    ap.add_argument('--w', type=int, default=640); ap.add_argument('--h', type=int, default=480)
    a = ap.parse_args()
    if np is None or Image is None:
        print('preview_render: numpy/Pillow missing — skipping (pip install numpy Pillow)'); return 2
    os.makedirs(a.out, exist_ok=True)

    # 01 — fresh classic tower -----------------------------------------------------
    s = JC.create_tower(18)
    img, rate = render(s['blocks'], framing(18), a.w, a.h)
    save(img, os.path.join(a.out, '01_fresh_tower.png')); print(f'  01 fresh tower: hit rate {rate:.1%}')
    assert 0.25 < rate < 0.95, f'fresh-tower hit rate {rate:.1%} degenerate'

    # 02 — mid-game: three lower blocks pulled and stacked on top ------------------
    s = JC.create_tower(18)
    for bid, slot in [(1, 0), (4, 1), (6, 2)]:                   # layer 0/1/2 pulls
        JC.pull_block(s, bid); JC.settle(s); JC.place_block(s, slot)
    img, rate = render(s['blocks'], framing(19, yaw_deg=35.0), a.w, a.h)
    save(img, os.path.join(a.out, '02_midgame_gaps.png'))
    print(f'  02 mid-game (height {JC.top_layer_index(s) + 1}): hit rate {rate:.1%}')
    assert 0.25 < rate < 0.95, f'mid-game hit rate {rate:.1%} degenerate'

    # 03 — placement ghost above the top layer -------------------------------------
    s = JC.create_tower(12)
    JC.pull_block(s, 7); JC.settle(s)                            # held block; ghost at next slot
    p = JC.next_placement(s)
    spec = p['slots'][0]
    ghost = {'id': -1, 'x': spec['x'], 'z': spec['z'], 'y': spec['y'], 'yaw': p['yaw']}
    img, rate = render(s['blocks'], framing(12, yaw_deg=55.0), a.w, a.h, ghost=ghost)
    save(img, os.path.join(a.out, '03_placement_ghost.png')); print(f'  03 placement ghost: hit rate {rate:.1%}')
    assert 0.25 < rate < 0.95, f'ghost hit rate {rate:.1%} degenerate'

    # 04 — collapsed: final poses from the kinetics sim (web/collapse_dump.mjs),
    # falling back to a deterministic scatter if the dump is absent -------------
    dump_path = os.path.join(a.out, 'collapse_final.json')
    if os.path.exists(dump_path):
        import json as _json
        scene = [{**d, '_dx': d['dx'], '_dy': d['dy'], '_dz': d['dz']}
                 for d in _json.load(open(dump_path))]
        label = 'kinetics final state'
    else:
        s = JC.create_tower(12)
        JC.pull_block(s, 1); JC.settle(s)                        # safe first pull
        JC.pull_block(s, 0); JC.settle(s)                        # second base pull -> collapse
        assert s['collapse'], 'scripted collapse did not trigger'
        scene = []
        for b in s['blocks']:
            if b['state'] == 'down' or (b['layer'] <= 1 and b['state'] == 'tower'):
                scene.append(b)                                 # tipped block + base remnants as the core left them
            else:                                                # deterministic floor scatter
                ang = b['id'] * 2.39996                          # golden angle [-]
                rad = 0.30 + 0.012 * (b['id'] % 5)               # [m] ring radius
                scene.append({**b, 'x': rad * np.cos(ang), 'z': rad * np.sin(ang),
                              'y': JC.FLOOR_Y + JC.BLOCK_H / 2,
                              'yaw': 0 if b['id'] % 2 == 0 else 90})
        label = 'scatter fallback'
    img, rate = render(scene, framing(12, yaw_deg=40.0), a.w, a.h)
    save(img, os.path.join(a.out, '04_collapsed.png')); print(f'  04 collapsed ({label}): hit rate {rate:.1%}')
    assert 0.20 < rate < 0.95, f'collapsed hit rate {rate:.1%} degenerate'

    print(f'previews written to {a.out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
