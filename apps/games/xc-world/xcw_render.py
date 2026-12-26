"""CPU sphere-tracing preview renderer for xc-world packages (numpy + PIL).

This is the offline proof that a written .xcg evaluates and shades correctly without a
GPU: it walks the same flattened program the WebGL2 shader consumes, using FP64 math.
The browser marcher (web/) mirrors this shading model in FP32; parity of the underlying
SDF evaluation is pinned by tests/parity_test.mjs against xcw_sdf.py.

Shading model (kept deliberately simple and deterministic):
  * composite map = min(terrain_tree, water sphere at sea level) with material tag
  * elevation-driven biome ramp: deep/shallow water, beach, vegetation, rock, ice
  * Lambert sun + ambient + 4-tap distance AO; starfield background from ray hash
"""

import math
import os

import numpy as np

import xcw_sdf as S


def _hash01(x):
    """Deterministic per-ray pseudo-random in [0,1) for the starfield (no wall clock)."""
    h = np.sin(x * 12.9898 + 78.233) * 43758.5453
    return h - np.floor(h)


def _base_radius(topo, prog):
    """Base sphere radius: largest SPHERE2 leaf centered at the origin."""
    best = 0.0
    for nd in prog["nodes"]:
        if nd["op"] == S.SPHERE2 and not nd["deps"]:
            c = np.asarray(nd["center"])
            if np.linalg.norm(c) < 1e-6 * max(1.0, abs(nd["value"])):
                best = max(best, float(nd["value"]))
    return best


def continent_dirs_from_package(pkg_dir):
    """Recover generator meta (incl. continent dirs) by re-running the deterministic
    generator with the seed+params recorded in the System notes."""
    from xcw_assets import read_xcs
    from xcw_gen import generate_world
    xcs_files = [f for f in sorted(os.listdir(pkg_dir)) if f.endswith(".xcs")]
    if not xcs_files:
        return None, None
    sysmsg = read_xcs(os.path.join(pkg_dir, xcs_files[0]))
    seed, params = None, None
    for note in sysmsg.notes:
        if note.startswith("seed="):
            seed = note[len("seed="):]
        elif note.startswith("params="):
            import json as _json
            params = _json.loads(note[len("params="):])
    if seed is None:
        return None, None
    _, meta = generate_world(seed, params)
    return [np.asarray(d) for d in meta["continent_dirs"]], meta


def render_preview(pkg_dir, out_png, width=960, height=540, yaw=0.6, pitch=0.25,
                   dist_mult=3.1, steps=192, sun=None, look_at_dir=None):
    """Render the world in pkg_dir to out_png. Returns dict of render stats."""
    from PIL import Image
    from xcw_assets import read_xcg, read_xcs

    gdir = os.path.join(pkg_dir, "_geometry_data", "0")
    xcg_files = sorted(f for f in os.listdir(gdir) if f.endswith(".xcg"))
    if not xcg_files:
        raise FileNotFoundError(f"no .xcg in {gdir}")
    topo = read_xcg(os.path.join(gdir, xcg_files[0]))

    sea_radius = None
    xcs_files = [f for f in sorted(os.listdir(pkg_dir)) if f.endswith(".xcs")]
    if xcs_files:
        try:
            sysmsg = read_xcs(os.path.join(pkg_dir, xcs_files[0]))
            for vec in sysmsg.physical_constants.data:
                if vec.name == "SeaLevelRadius" and len(vec.values):
                    sea_radius = float(vec.values[0])
        except Exception:
            pass

    ctx = S.leaf_centers_and_params(topo)
    prog = S.flatten_shape(topo.implicit_shape, ctx)
    R = sea_radius if sea_radius else _base_radius(topo, prog)
    if not R or R <= 0:
        raise ValueError("cannot determine base/sea radius from package")

    relief = 0.04 * R
    if sun is None:
        sun = np.array([0.8, 0.35, -0.45])
        sun = sun / np.linalg.norm(sun)

    # --- camera -----------------------------------------------------------------
    if look_at_dir is not None:
        d = np.asarray(look_at_dir, dtype=np.float64)
        d = d / np.linalg.norm(d)
        ro = d * (dist_mult * R)
        # offset the sun so the aimed continent is lit from the side, not head-on
        if sun is None:
            side = np.cross(d, [0.0, 1.0, 0.0])
            if np.linalg.norm(side) < 1e-6:
                side = np.array([1.0, 0.0, 0.0])
            sun = 0.7 * d + 0.7 * side / np.linalg.norm(side)
            sun /= np.linalg.norm(sun)
    else:
        cy, sy = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(pitch), math.sin(pitch)
        ro = np.array([dist_mult * R * cp * sy, dist_mult * R * sp, dist_mult * R * cp * cy])

    aspect = width / height
    tan_half = math.tan(math.radians(22.5))
    ii, jj = np.meshgrid(np.arange(width), np.arange(height))
    ndc_x = (2.0 * (ii + 0.5) / width - 1.0) * aspect * tan_half
    ndc_y = (1.0 - 2.0 * (jj + 0.5) / height) * tan_half
    fwd = -ro / np.linalg.norm(ro)
    right = np.cross(fwd, [0.0, 1.0, 0.0])
    if np.linalg.norm(right) < 1e-9:
        right = np.array([1.0, 0.0, 0.0])
    right = right / np.linalg.norm(right)
    up = np.cross(right, fwd)
    rd = (fwd[None, None, :] + ndc_x[..., None] * right[None, None, :]
          + ndc_y[..., None] * up[None, None, :]).reshape(-1, 3)
    rd = rd / np.linalg.norm(rd, axis=-1, keepdims=True)

    n_rays = len(rd)
    # analytic water: ray-sphere intersection at sea level (camera outside the sphere).
    # Water is NOT part of the marched SDF: the base terrain sphere and the water sphere
    # are coincident at sea level, and marching two coincident surfaces stalls the tracer
    # into speckle. Comparing hit distances instead is exact and tie-breaks to water.
    b = np.sum(ro[None, :] * rd, axis=-1)
    c = float(np.dot(ro, ro)) - R * R
    disc = b * b - c
    t_water = np.where(disc > 0, -b - np.sqrt(np.maximum(disc, 0.0)), np.inf)
    t_water = np.where(t_water > 0, t_water, np.inf)

    pos = np.tile(ro, (n_rays, 1))
    t = np.zeros(n_rays)
    hit = np.zeros(n_rays, dtype=bool)
    mat = np.zeros(n_rays, dtype=np.int8)   # 0 terrain, 1 water

    eps = R * 2e-4
    # Material classification is radial, not temporal: at grazing angles the sphere tracer
    # stalls many eps above the surface (step size >> eps near tangents), so comparing hit
    # distances mislabels limb pixels. A hit point whose radius sits within tol_water of
    # sea level IS the ocean surface (or a flooded floor); anything clearly above is land.
    tol_water = eps * 2.5
    max_t = dist_mult * R + 6.0 * R

    active = np.ones(n_rays, dtype=bool)
    for _ in range(steps):
        if not active.any():
            break
        idx = np.nonzero(active)[0]
        d = S.eval_flat(prog, pos[idx])
        t_new = t[idx] + d
        hit_now = d < eps * (1.0 + t_new / max_t)
        newly = idx[hit_now]
        hit[newly] = True
        rad_hit = np.linalg.norm(pos[newly], axis=-1) - R
        mat[newly] = np.where(rad_hit <= tol_water, 1, 0).astype(np.int8)
        still = idx[~hit_now]
        t[still] = t_new[~hit_now]
        pos[still] = ro[None, :] + rd[still] * t[still][:, None]
        # opaque water: once a ray crosses the sea-level sphere nothing beyond is visible
        active[still] = (t[still] < max_t) & (t[still] < t_water[still])
        active[idx[hit_now]] = False
    # rays that never hit terrain but cross the water sphere are ocean pixels
    water_only = (~hit) & np.isfinite(t_water)
    mat[water_only] = 1
    pos[water_only] = ro[None, :] + rd[water_only] * t_water[water_only][:, None]
    hit |= water_only

    # --- shading ------------------------------------------------------------------
    col = np.zeros((n_rays, 3))
    star_seed = _hash01(rd[:, 0] * 91.7 + rd[:, 1] * 47.3 + rd[:, 2] * 13.1)
    star = np.where(star_seed > 0.9985, (star_seed - 0.9985) / 0.0015, 0.0)
    col[:] = star[:, None] * np.array([0.9, 0.92, 1.0])[None, :]

    hi_idx = np.nonzero(hit)[0]
    if len(hi_idx):
        p = pos[hi_idx]
        n_terr = S.gradient(prog, p)
        rad_len = np.linalg.norm(p, axis=-1, keepdims=True)
        sphere_n = p / np.maximum(rad_len, 1e-9)
        is_water = mat[hi_idx] == 1
        nrm = np.where(is_water[:, None], sphere_n, n_terr)

        elev = rad_len[:, 0] - R             # metres above sea level
        latw = np.abs(p[:, 1]) / np.maximum(rad_len[:, 0], 1e-9)

        deep = np.array([0.02, 0.09, 0.24]); shallow = np.array([0.10, 0.35, 0.55])
        grass = np.array([0.22, 0.45, 0.18])
        rock = np.array([0.42, 0.38, 0.35]); ice = np.array([0.92, 0.94, 0.97])

        t_shallow = np.clip((elev + relief) / max(relief, 1e-9), 0, 1)[:, None]
        base = deep[None, :] * (1 - t_shallow) + shallow[None, :] * t_shallow
        veg_t = (np.clip(1.0 - np.abs(elev - 0.25 * relief) / max(0.9 * relief, 1e-9), 0, 1)
                 * (1.0 - np.clip((latw - 0.6) / 0.3, 0, 1)))[:, None]
        base = base * (1 - veg_t) + grass[None, :] * veg_t
        slope = 1.0 - np.abs(np.sum(nrm * sphere_n, axis=-1))
        rock_t = np.clip(np.clip((elev - 0.55 * relief) / max(0.8 * relief, 1e-9), 0, 1)
                         + slope * 1.5, 0, 1)[:, None]
        base = base * (1 - rock_t) + rock[None, :] * rock_t
        ice_t = np.clip(np.clip((latw - 0.72) / 0.2, 0, 1)
                        + np.clip((elev - 0.9 * relief) / max(0.6 * relief, 1e-9), 0, 1), 0, 1)[:, None]
        base = base * (1 - ice_t) + ice[None, :] * ice_t

        water_col = np.tile(np.array([0.05, 0.22, 0.45]), (len(hi_idx), 1))
        surf = np.where(is_water[:, None], water_col, base)

        ndl = np.clip(np.sum(nrm * sun[None, :], axis=-1), 0.0, 1.0)

        # 4-tap distance AO along the normal -- terrain pixels only; water is smooth and
        # sampling the tree there would measure the coincident base sphere (noise source)
        occ_sum = np.zeros(len(hi_idx))
        for k in range(1, 5):
            h = eps * 6.0 * k
            d_samp = S.eval_flat(prog, p + nrm * h)
            occ_sum += (h - np.clip(d_samp, 0.0, None)) / (2.0 * h)
        ao = np.where(is_water, 1.0, np.clip(1.0 - 0.25 * occ_sum, 0.35, 1.0))

        shade = (0.12 + 0.88 * ndl)[:, None] * ao[:, None]
        lit = surf * shade

        if is_water.any():
            w_idx = hi_idx[is_water]
            halfway = sun[None, :] - rd[w_idx]
            halfway = halfway / np.linalg.norm(halfway, axis=-1, keepdims=True)
            spec = np.clip(np.sum(nrm[is_water] * halfway, axis=-1), 0, 1) ** 48.0
            lit[is_water] += (spec * 0.9 + 0.06)[:, None] * np.array([1.0, 0.97, 0.85])[None, :]

        cos_cam = np.clip(-np.sum(rd[hi_idx] * nrm, axis=-1), 0, 1)
        rim = (1.0 - cos_cam) ** 4.0 * 0.35
        lit += rim[:, None] * np.array([0.35, 0.55, 0.95])[None, :]

        col[hi_idx] = np.clip(lit, 0, 1)

    img = (np.clip(col, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8).reshape(height, width, 3)
    Image.fromarray(img).save(out_png)
    return {"rays": int(n_rays), "hits": int(len(hi_idx)),
            "hit_fraction": float(len(hi_idx)) / n_rays, "sea_radius_m": R}
