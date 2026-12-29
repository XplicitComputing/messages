#!/usr/bin/env python3
"""make_planet_previews -- render the demo planet and its site from xdb_planet fields.

Shading follows xc-world's model (xcw_render.py / web/shader.js): coordinates normalised
by the sea radius for precision, composite map min(terrain, water sphere), tetrahedron-
offset gradient normals, elevation biome ramp, Lambert + ambient, 4-tap distance AO,
Blinn specular and a hashed starfield. The site view marches SiteField's heightfield
minus one drill-bit hole with a safety factor (heightfields are approximate SDFs).
Run from this directory:

    python3 make_planet_previews.py            # writes planet_previews/*.png
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bindings" / "python"))

import xdb_excavate as ex  # noqa: E402
import xdb_planet as planet_mod  # noqa: E402
from xdb_excavate import PlanetField  # noqa: E402

OUT = ROOT / "planet_previews"
SUN = np.array([0.8, 0.35, -0.45])
SUN /= np.linalg.norm(SUN)


def _hash01(x):
    h = np.sin(x * 12.9898 + 78.233) * 43758.5453
    return h - np.floor(h)


def _march(ro, rd, field_fn, steps=128, safety=1.0, t_max=10.0, track_closest=False):
    """Active-ray sphere tracing. Returns (hit_mask, t[, closest_approach]).

    `track_closest` records the smallest distance each ray came to the surface without
    hitting -- grazing rays that nearly touch terrain but slip past are exactly where a
    hard sky/ground boundary shows up as an artifact.
    """
    ro_flat = np.broadcast_to(ro, rd.shape).reshape(-1, 3).copy()
    rd_flat = rd.reshape(-1, 3)
    t_flat = np.zeros(len(ro_flat))
    hit_flat = np.zeros(len(ro_flat), dtype=bool)
    closest = np.full(len(ro_flat), np.inf) if track_closest else None
    active = np.arange(len(ro_flat))
    for _ in range(steps):
        if not len(active):
            break
        pts = ro_flat[active] + rd_flat[active] * t_flat[active][:, None]
        d = field_fn(pts)
        if track_closest:
            np.minimum(closest[active], d, out=closest[active])
        newly_hit = d < 1e-5
        hit_flat[active[newly_hit]] = True
        keep = ~newly_hit & (t_flat[active] + safety * np.maximum(d, 0.0) < t_max)
        t_flat[active[keep]] += safety * np.maximum(d[keep], 0.0)
        active = active[keep]
    out = (hit_flat.reshape(rd.shape[:2]), t_flat.reshape(rd.shape[:2]))
    return (*out, closest.reshape(rd.shape[:2])) if track_closest else out


def _tetra_normal(field_fn, points, eps):
    """Tetrahedron-offset gradient (xc-world's normal scheme: 4 taps, not 6)."""
    k = np.array([1.0, -1.0])
    offsets = [np.array([k[0], k[1], k[1]]) * eps, np.array([k[1], k[1], k[0]]) * eps,
               np.array([k[1], k[0], k[1]]) * eps, np.array([k[0], k[0], k[0]]) * eps]
    grad = sum(o * field_fn(points + o)[:, None] for o in offsets)
    return grad / np.linalg.norm(grad, axis=-1, keepdims=True)


def render_global(planet: PlanetField, radius_m: float, look_dir, width=640, height=360):
    """Planet-scale view. Coordinates normalised by R (presentation transform only)."""
    d = np.asarray(look_dir, dtype=np.float64)
    d /= np.linalg.norm(d)
    ro = d * 3.1
    fwd = -ro / np.linalg.norm(ro)
    right = np.cross(fwd, [0.0, 1.0, 0.0])
    if np.linalg.norm(right) < 1e-9:
        right = np.array([1.0, 0.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    aspect = width / height
    tan_half = math.tan(math.radians(22.5))
    ii, jj = np.meshgrid(np.arange(width), np.arange(height))
    ndc_x = (2.0 * (ii + 0.5) / width - 1.0) * aspect * tan_half
    ndc_y = (1.0 - 2.0 * (jj + 0.5) / height) * tan_half
    rd = ndc_x[..., None] * right + ndc_y[..., None] * up + fwd
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)

    def field_n(pts):
        """Composite normalised distance: min(terrain, sea sphere at radius 1)."""
        world = pts * radius_m
        terrain = planet.evaluate(world) / radius_m
        water = np.linalg.norm(pts, axis=-1) - 1.0
        return np.minimum(terrain, water)

    hit, t = _march(ro, rd, field_n, steps=128)
    image = np.zeros((height, width, 3))
    stars = _hash01(rd[..., 0] * 91.7 + rd[..., 1] * 57.3 + rd[..., 2] * 33.1)
    image[:] = np.stack([0.02, 0.03, 0.07], axis=-1) * (1.0 + 4.0 * (stars > 0.997)[..., None])
    if hit.any():
        points = (np.broadcast_to(ro, rd.shape) + rd * t[..., None])[hit]
        normals = _tetra_normal(field_n, points, eps=1e-4)
        elev = np.linalg.norm(points, axis=-1) - 1.0
        is_water = (np.linalg.norm(points, axis=-1) - 1.0) < \
            planet.evaluate(points * radius_m) / radius_m
        # elevation biome ramp (normalised relief: peaks ~5 km => elev ~0.0017)
        surf = np.empty_like(points)
        deep, shallow, beach, veg, rock, ice = (
            np.array(c) for c in ([0.10, 0.30, 0.48], [0.25, 0.56, 0.71],
                                  [0.85, 0.75, 0.54], [0.29, 0.48, 0.23],
                                  [0.54, 0.42, 0.27], [0.92, 0.94, 0.97]))
        surf[:] = rock
        surf[elev < -0.0004] = deep
        surf[(elev >= -0.0004) & (elev < 0.0)] = shallow
        surf[(elev >= 0.0) & (elev < 0.00015)] = beach
        surf[(elev >= 0.00015) & (elev < 0.0012)] = veg
        surf[elev >= 0.0012] = ice
        surf[is_water] = np.where((elev[is_water] < -0.0004)[..., None], deep, shallow)
        ndl = np.clip(np.sum(normals * SUN, axis=-1), 0.0, 1.0)
        # 4-tap distance AO along the normal
        occ = np.zeros(len(points))
        for h in (0.02, 0.05, 0.12, 0.25):
            occ += np.maximum(0.0, h - field_n(points + normals * h)) / h
        ao = np.clip(1.0 - 0.22 * occ, 0.35, 1.0)
        lit = surf * (0.12 + 0.88 * ndl)[..., None] * ao[..., None]
        hv = SUN - rd[hit]
        hv /= np.linalg.norm(hv, axis=-1, keepdims=True)
        spec = 0.25 * np.clip(np.sum(normals * hv, axis=-1), 0.0, 1.0) ** 32
        image[hit] = lit + spec[..., None]
    return Image.fromarray((np.clip(image, 0.0, 1.0) * 255).astype(np.uint8))


# -- IQ-style shading toolkit (Rainforest / raymarching articles) -------------------------------
SKY_HORIZON = np.array([0.74, 0.79, 0.88])   # warm-light horizon so silhouettes read
SKY_ZENITH = np.array([0.16, 0.34, 0.68])
SUN_COLOR = np.array([1.00, 0.95, 0.85])
HAZE = np.array([0.86, 0.87, 0.88])          # light grey mist: deliberately NOT the blue sky
FOG_SCALE_M = 2400.0                 # [m] distance at which fog reaches ~1; mid-ground stays clear


def _sky(rd):
    """Sky gradient + sun disc and halo for a batch of ray directions."""
    t = np.clip(0.5 + 0.5 * rd[..., 1], 0.0, 1.0)
    sky = SKY_HORIZON[None, :] * (1 - t)[..., None] + SKY_ZENITH[None, :] * t[..., None]
    cos_sun = np.clip(np.sum(rd * SUN, axis=-1), 0.0, 1.0)
    disc = (cos_sun > 0.9995).astype(float) * 3.0
    halo = 0.25 * cos_sun ** 8 + 0.6 * cos_sun ** 64
    return sky + (disc + halo)[..., None] * SUN_COLOR[None, :]


def _tone_map(x):
    """Filmic curve (Narkowicz ACES approx): lifts perceived contrast without clipping."""
    x = np.clip(x, 0.0, None)
    return x * (2.51 * x + 0.03) / (x * (2.43 * x + 0.59) + 0.14)


def _scatter_boulders(site: planet_mod.SiteField, count=28, radius_m=90.0):
    """Deterministic boulder scatter inside the site -- foreground interest, Rainforest-style."""
    rng = np.random.default_rng(7)
    rocks = []
    for _ in range(count * 3):
        if len(rocks) >= count:
            break
        e = float(rng.uniform(-radius_m, radius_m))
        n = float(rng.uniform(-radius_m, radius_m))
        r = float(rng.uniform(0.4, 1.6))
        rocks.append((e, float(site.height(e, n)) - 0.3 * r, n, r))
    return [(np.array([e, up, nn]), r) for e, up, nn, r in rocks]


def _scatter_trees(site: planet_mod.SiteField, count=70, r_min=70.0, r_max=700.0):
    """Mid-field canopy scatter so the plain between foreground and ridge is not empty.

    Measured diagnosis: marching parameters do not change hit bands at all -- the 150-400 m
    gap was geometric (flat plain seen edge-on), not a propagation failure. Canopies give
    that band something to render. Returned as flat arrays so field evaluation can vectorise
    in chunks instead of looping per tree (a Python loop over hundreds of spheres OOMed).
    """
    rng = np.random.default_rng(23)
    canopies, radii, trunks, trunk_r = [], [], [], []
    for _ in range(count * 4):
        if len(canopies) >= count:
            break
        angle = float(rng.uniform(0.0, 2.0 * math.pi))
        dist = float(rng.uniform(r_min, r_max))
        e = dist * math.cos(angle)
        n = dist * math.sin(angle)
        ground = float(site.height(e, n))
        if ground < -1.0:                      # no trees in water
            continue
        canopy_r = float(rng.uniform(2.5, 6.0))
        trunk_h = float(rng.uniform(3.5, 8.0))
        canopies.append([e, ground + trunk_h, n])
        radii.append(canopy_r)
        trunks.append([e, ground + trunk_h * 0.4, n])
        trunk_r.append(max(canopy_r * 0.18, 0.3))
    return (np.array(canopies), np.array(radii),
            np.array(trunks), np.array(trunk_r))


def _heightfield_sdf(pts, site: planet_mod.SiteField):
    """Conservative heightfield SDF with a Lipschitz correction.

    f(p) = p.y - h(x,z) overestimates the true distance on slopes (the perpendicular is
    shorter than the vertical), so raw sphere tracing overshoots and skips mid-ground --
    measured: zero hits between 50 m and 900 m before this correction. Dividing by
    sqrt(1 + |grad h|^2) bounds the gradient, making f a true lower bound on distance.
    """
    e = pts[:, 0]
    n = pts[:, 2]
    eps = 0.5
    gx = (site.height(e + eps, n) - site.height(e - eps, n)) / (2 * eps)
    gz = (site.height(e, n + eps) - site.height(e, n - eps)) / (2 * eps)
    return (pts[:, 1] - site.height(e, n)) / np.sqrt(1.0 + gx * gx + gz * gz)


def _scatter_shrubs(site: planet_mod.SiteField, count=90, radius_m=40.0):
    """Small foliage clumps near the anchor -- procedural grass/foliage stand-ins."""
    rng = np.random.default_rng(11)
    shrubs = []
    for _ in range(count * 3):
        if len(shrubs) >= count:
            break
        e = float(rng.uniform(-radius_m, radius_m))
        n = float(rng.uniform(-radius_m, radius_m))
        r = float(rng.uniform(0.3, 1.0))
        shrubs.append((np.array([e, float(site.height(e, n)) - 0.35 * r, n]), r))
    return shrubs


def _grass_bump(points, ro, site: planet_mod.SiteField):
    """High-frequency normal perturbation for close ground -- grass texture without geometry.

    Numeric gradient of the value-noise lattice at ~1.5 m scale, faded out beyond 80 m so
    distant terrain stays smooth (and cheap).
    """
    dist = np.linalg.norm(points - ro[None, :], axis=-1)
    near = np.clip((80.0 - dist) / 60.0, 0.0, 1.0)
    if not near.any():
        return None
    pts = points[near > 0]
    eps = 0.4
    gx = (planet_mod.SiteField._value_noise((pts[:, 0] + eps) / 1.5, pts[:, 2] / 1.5)
          - planet_mod.SiteField._value_noise((pts[:, 0] - eps) / 1.5, pts[:, 2] / 1.5)) / (2 * eps)
    gz = (planet_mod.SiteField._value_noise(pts[:, 0] / 1.5, (pts[:, 2] + eps) / 1.5)
          - planet_mod.SiteField._value_noise(pts[:, 0] / 1.5, (pts[:, 2] - eps) / 1.5)) / (2 * eps)
    bump = np.zeros_like(points)
    bump[near > 0] = np.stack([-gx, np.zeros(len(pts)), -gz], axis=-1) * 0.35
    return bump


def _soft_shadow(field_fn, points, normals, steps=14, max_t=38.0, k=9.0):
    """IQ's cone-march soft shadow: res = min(res, k * d / t) toward the sun."""
    res = np.ones(len(points))
    for i in range(1, steps + 1):
        t = max_t * (i / steps) ** 2
        d = field_fn(points + normals * 0.05 + SUN[None, :] * t)
        res = np.minimum(res, k * np.maximum(d, 0.0) / t)
    return np.clip(res, 0.0, 1.0)


def _ambient_occlusion(field_fn, points, normals):
    """5-tap distance AO along the normal."""
    occ = np.zeros(len(points))
    for h in (0.3, 0.7, 1.4, 2.5, 4.0):
        d = field_fn(points + normals * h)
        occ += np.maximum(0.0, h - d) / h
    return np.clip(1.0 - 0.26 * occ, 0.22, 1.0)


def _material(points, normals):
    """Slope/elevation albedo ramp: soil-grass on gentle ground, rock on cliffs,
    sand near sea level, snow high up -- with fbm variation so nothing is flat colour."""
    e = points[:, 0]
    n = points[:, 2]
    slope = normals[:, 1]
    elev = points[:, 1]
    v = planet_mod.SiteField._value_noise(e / 7.0 + 3.3, n / 7.0 - 5.1) * 0.5 + 0.5
    grass = np.stack([0.30 + 0.12 * v, 0.40 + 0.10 * v, 0.18 + 0.06 * v], axis=-1)
    soil = np.stack([0.45 + 0.10 * v, 0.38 + 0.08 * v, 0.26 + 0.06 * v], axis=-1)
    rock = np.stack([0.42 + 0.08 * v, 0.40 + 0.07 * v, 0.38 + 0.07 * v], axis=-1)
    sand = np.array([0.76, 0.70, 0.55])
    snow = np.array([0.92, 0.94, 0.97])
    albedo = grass
    to_soil = np.clip((v - 0.55) * 3.0, 0.0, 1.0)
    albedo = albedo * (1 - to_soil)[..., None] + soil * to_soil[..., None]
    steep = np.clip((0.62 - slope) * 4.0, 0.0, 1.0)
    albedo = albedo * (1 - steep)[..., None] + rock * steep[..., None]
    sandy = np.clip((2.5 - elev) / 3.0, 0.0, 1.0)
    albedo = albedo * (1 - sandy)[..., None] + sand * sandy[..., None]
    snowy = np.clip((elev - 620.0) / 180.0, 0.0, 1.0) * np.clip(slope * 1.5, 0.0, 1.0)
    albedo = albedo * (1 - snowy)[..., None] + snow * snowy[..., None]
    return albedo


def _min_sphere_distance(pts, centres, radii, chunk=20_000):
    """Chunked min distance to a set of spheres -- bounded memory for large scatters."""
    out = np.full(len(pts), np.inf)
    if not len(centres):
        return out
    centres = np.asarray(centres, dtype=np.float64)
    radii = np.asarray(radii, dtype=np.float64)
    for start in range(0, len(pts), chunk):
        block = pts[start:start + chunk]
        d = np.linalg.norm(block[:, None, :] - centres[None, :, :], axis=-1) - radii[None, :]
        out[start:start + chunk] = d.min(axis=1)
    return out


def _render_from(site: planet_mod.SiteField, ro, target, width=640, height=360):
    """March the site field with IQ-style shading: materials, 3-light rig, soft shadows,
    AO, aerial-perspective haze and a sky with sun disc/halo. Water is an analytic overlay
    with shoreline foam and sun glint so it never reads as air."""
    origin = np.array([0.0, float(site.height(0.0, 0.0)), 0.0])
    bit = ex.DigBit("cylinder", radius_m=2.0, length_m=6.0)
    boulders = _scatter_boulders(site)
    shrubs = _scatter_shrubs(site)
    trees = _scatter_trees(site)

    def field_fn(pts):
        net = _heightfield_sdf(pts, site)          # Lipschitz-corrected: no mid-field overshoot
        hole = ex.bit_sdf(pts, origin, (0.0, -1.0, 0.0), bit)
        d = np.maximum(net, -hole)             # heightfield minus the drill-bit union
        for centre, r in boulders:              # scattered rocks, Rainforest-style scatter
            d = np.minimum(d, np.linalg.norm(pts - centre, axis=-1) - r)
        for centre, r in shrubs:                # foliage clumps near the anchor
            d = np.minimum(d, np.linalg.norm(pts - centre, axis=-1) - r)
        canopy_c, canopy_r, trunk_c, trunk_r = trees   # mid-field, vectorised in chunks
        d = np.minimum(d, _min_sphere_distance(pts, canopy_c, canopy_r))
        d = np.minimum(d, _min_sphere_distance(pts, trunk_c, trunk_r))
        return d

    ro = np.asarray(ro, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    fwd = target - ro
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, [0.0, 1.0, 0.0]); right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    aspect = width / height
    tan_half = math.tan(math.radians(30.0))
    ii, jj = np.meshgrid(np.arange(width), np.arange(height))
    ndc_x = (2.0 * (ii + 0.5) / width - 1.0) * aspect * tan_half
    ndc_y = (1.0 - 2.0 * (jj + 0.5) / height) * tan_half
    rd = ndc_x[..., None] * right + ndc_y[..., None] * up + fwd
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)
    hit, t, closest = _march(ro, rd, field_fn, steps=240, safety=0.9,
                             t_max=3000.0, track_closest=True)
    image = _sky(rd)
    if hit.any():
        points = (np.broadcast_to(ro, rd.shape) + rd * t[..., None])[hit]
        normals = _tetra_normal(field_fn, points, eps=5e-2)
        bump = _grass_bump(points, ro, site)
        if bump is not None:
            normals = normals + bump
            normals /= np.linalg.norm(normals, axis=-1, keepdims=True)
        albedo = _material(points, normals)
        # foliage mask: hits on shrub spheres get green clump colour with fbm variation
        shrub_dists = np.min(np.stack([np.linalg.norm(points - c, axis=-1) - r
                                       for c, r in shrubs]), axis=0)
        foliage = (shrub_dists < 0.08).astype(float)
        if foliage.any():
            v = planet_mod.SiteField._value_noise(points[:, 0] * 3.7, points[:, 2] * 3.7) \
                * 0.5 + 0.5
            leaf = np.stack([0.14 + 0.16 * v, 0.34 + 0.20 * v, 0.10 + 0.08 * v], axis=-1)
            albedo[foliage > 0] = leaf[foliage > 0]
        # tree canopies read as darker forest green; trunks as bark
        canopy_c, canopy_r, trunk_c, trunk_r = trees
        canopy_dists = _min_sphere_distance(points, canopy_c, canopy_r)
        trunk_dists = _min_sphere_distance(points, trunk_c, trunk_r)
        is_canopy = canopy_dists < 0.08
        if is_canopy.any():
            v = planet_mod.SiteField._value_noise(points[:, 0] * 2.3 + 9.1,
                                                  points[:, 2] * 2.3 - 4.7) * 0.5 + 0.5
            forest = np.stack([0.08 + 0.10 * v, 0.22 + 0.16 * v, 0.07 + 0.06 * v], axis=-1)
            albedo[is_canopy] = forest[is_canopy]
        is_trunk = (~is_canopy) & (trunk_dists < 0.08)
        if is_trunk.any():
            albedo[is_trunk] = np.array([0.30, 0.22, 0.15])
        shadow = _soft_shadow(field_fn, points, normals)[..., None]
        ao = _ambient_occlusion(field_fn, points, normals)[..., None]
        ndl = np.clip(np.sum(normals * SUN, axis=-1), 0.0, 1.0)
        # key / fill / bounce rig (IQ's usual three lights), stronger key for contrast
        key = SUN_COLOR[None, :] * 1.30 * ndl[..., None] * shadow
        # diffuse halved per review: key dominates, shadows read deep instead of washed
        ambient = SKY_HORIZON[None, :] * 0.19 * (0.5 + 0.5 * normals[:, 1:2])
        fill = SKY_HORIZON[None, :] * 0.13 * (0.5 + 0.5 * normals[:, 1:2])
        bounce = np.array([0.40, 0.32, 0.22])[None, :] * albedo \
            * np.clip(-np.sum(normals * SUN, axis=-1), 0.0, 1.0)[..., None] * 0.175
        lit = albedo * (key + fill * ao) + bounce * ao + ambient * ao
        # excavated walls read as freshly cut amber rock
        walls = ex.bit_sdf(points, origin, (0.0, -1.0, 0.0), bit) < 0.05
        if walls.any():
            wall_col = np.array([0.72, 0.52, 0.22]) * (key[walls] + fill[walls] * ao[walls])
            lit[walls] = wall_col
        # aerial perspective toward a distinct haze tint; the curve keeps mid-ground
        # contrast so distant ridges stay readable silhouettes instead of dissolving
        fog = 1.0 - np.exp(-(t[hit] / FOG_SCALE_M) ** 1.15
                           * np.exp(-np.maximum(points[:, 1], 0.0) / 400.0))
        lit = lit * (1 - fog)[..., None] + HAZE[None, :] * fog[..., None]
        image[hit] = _tone_map(lit)
    # horizon haze on miss rays: measured, no miss ray ever comes within 10 m of the
    # surface here, so grazing near-misses are not the artifact -- pure saturated sky at
    # the horizon is. Real atmosphere lightens toward the horizon regardless of terrain,
    # so blend misses toward HAZE by proximity to rd.y = 0.
    miss = ~hit
    if miss.any():
        horizon_proximity = np.exp(-np.abs(rd[..., 1]) * 6.0)
        mist_strength = ((horizon_proximity * 0.85)[miss])[..., None]
        image[miss] = image[miss] * (1 - mist_strength) + HAZE[None, :] * mist_strength
    # analytic water overlay: sea level at up=0, shown only over submerged terrain and
    # only where it is closer than the marched surface (Fresnel-tinted sky reflection)
    with np.errstate(divide="ignore", invalid="ignore"):
        t_water = np.where(rd[..., 1] < -1e-6, -ro[1] / rd[..., 1], np.inf)
    t_terrain = np.where(hit, t, np.inf)
    wp = ro + rd * np.minimum(t_water, 500.0)[..., None]
    seabed = site.height(wp[:, :, 0], wp[:, :, 2])
    in_water = (t_water > 0) & (t_water < t_terrain) & (seabed < -0.05)
    if in_water.any():
        depth_raw = -seabed[in_water]
        depth = np.clip(depth_raw / 30.0, 0.0, 1.0)
        fresnel = 0.04 + 0.96 * (1.0 - np.clip(-rd[..., 1], 0.0, 1.0)) ** 5
        water_col = (np.array([0.06, 0.30, 0.34]) * (1 - depth)[:, None]
                     + _sky(rd)[in_water] * fresnel[in_water][:, None])
        # shoreline foam: white band where the seabed is within ~0.8 m of the surface
        foam = np.clip((0.8 - depth_raw) / 0.8, 0.0, 1.0)
        water_col = water_col * (1 - foam)[:, None] + np.array([0.92, 0.95, 0.97]) * foam[:, None]
        # sun glint: Blinn highlight off the flat water plane
        half = SUN[None, :] - rd[in_water]
        half /= np.linalg.norm(half, axis=-1, keepdims=True)
        glint = np.clip(half[:, 1], 0.0, 1.0) ** 96 * 2.5
        water_col += glint[:, None] * SUN_COLOR[None, :]
        image[in_water] = _tone_map(water_col)
    return Image.fromarray((np.clip(image, 0.0, 1.0) * 255).astype(np.uint8))


def render_site(site: planet_mod.SiteField, width=640, height=360):
    """Ground-level view of the site heightfield with one drill-bit hole subtracted."""
    ro = np.array([-30.0, float(site.height(-30.0, -25.0)) + 3.0, -25.0])
    target = np.array([0.0, float(site.height(0.0, 0.0)) - 2.0, 0.0])
    return _render_from(site, ro, target, width=width, height=height)


def render_player_view(site: planet_mod.SiteField, mode):
    """First/third-person view from xdb_camera poses, facing the north ridge.

    The player stands at the anchor looking north (heading pi/2), so nearby hills and
    the distant 900 m ridge are both in frame -- the local-features shot.
    """
    import xdb_camera as camera
    player = camera.PlayerState(east_m=0.0, north_m=0.0, heading_rad=math.pi / 2,
                                up_m=float(site.height(0.0, 0.0)))
    pose = camera.camera_pose(mode, player, site)
    return _render_from(site, pose.position, pose.target)


def render_coastline(width=640, height=360):
    """Water-vs-air proof shot: a low anchor where terrain crosses sea level.

    The shoreline is constructed deterministically rather than hoped for: search rays of the
    base-0 field for a zero crossing, then shift `base_elevation_m` so it lands exactly at
    the chosen distance. Camera sits over the water looking landward, so foam-edged water,
    shore and dry ground share one frame -- no ambiguity about what is blue.
    """
    probe = planet_mod.SiteField(anchor_dir=np.array([0.0, 1.0, 0.0]),
                                 base_elevation_m=0.0,     # raw terrain terms only
                                 detail_amplitude_m=6.0)
    shore_dist, direction = None, None
    for angle_deg in range(0, 360, 15):
        a = math.radians(angle_deg)
        d_vec = np.array([math.sin(a), 0.0, math.cos(a)])
        samples = np.arange(20.0, 401.0, 5.0)
        pts_e = d_vec[0] * samples
        pts_n = d_vec[2] * samples
        raw = probe.height(pts_e, pts_n)                  # base-0 heights along the ray
        crossings = np.flatnonzero((raw[:-1] < 0.0) & (raw[1:] >= 0.0))
        if len(crossings):
            shore_dist = float(samples[crossings[0]])
            direction = d_vec
            break
    if shore_dist is None:
        raise SystemExit("no ray crosses sea level within 400 m")
    raw_at_shore = float(probe.height(direction[0] * shore_dist, direction[2] * shore_dist))
    coast = planet_mod.SiteField(anchor_dir=np.array([0.0, 1.0, 0.0]),
                                 base_elevation_m=-raw_at_shore, detail_amplitude_m=6.0)
    water_pt = direction * (shore_dist - 35.0)            # over the submerged side
    land_pt = direction * (shore_dist + 25.0)             # on dry ground past the shore
    ro = np.array([water_pt[0], 6.0, water_pt[2]])
    target = np.array([land_pt[0], float(coast.height(land_pt[0], land_pt[2])) + 3.0,
                       land_pt[2]])
    return _render_from(coast, ro, target, width=width, height=height)


def strata_profile(profile: planet_mod.PlanetProfile, path: Path) -> None:
    """Layer bands with temperature and pressure curves against depth."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    depths = np.linspace(0.0, 400.0, 401)
    temps = [profile.temperature_k(float(d)) for d in depths]
    pressures = [profile.pressure_pa(float(d)) / 1e6 for d in depths]   # MPa
    fig, ax = plt.subplots(figsize=(9, 5))
    colors = ["#c9b458", "#8a6b45", "#b07a3f", "#4a5560", "#2e3440"]
    for layer, color in zip(profile.strata, colors):
        bottom = 400.0 if layer.bottom_m is None else layer.bottom_m
        ax.axhspan(layer.top_m, min(bottom, 400.0), color=color, alpha=0.35)
        ax.text(2.0, (layer.top_m + min(bottom, 400.0)) / 2,
                f"{layer.name}  rho={layer.density_kg_m3:.0f} kg/m^3  grade={layer.grade_fraction}",
                va="center", fontsize=9)
    ax.plot(temps, depths, color="#c0392b", label="temperature [K]")
    ax.set_xlabel("temperature [K] (left) / pressure [MPa] (right)")
    ax.set_ylabel("depth below surface [m]")
    ax.invert_yaxis()
    ax2 = ax.twiny()
    ax2.plot(pressures, depths, color="#2471a3", label="pressure")
    ax2.set_xlabel("pressure [MPa]")
    ax.set_title("Stratigraphy: temperature and pressure increase with depth")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _verify(path: Path) -> None:
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG") or len(data) < 4_000:
        raise SystemExit(f"preview {path.name} is missing or suspiciously small ({len(data)} bytes)")
    with Image.open(path) as image:
        if min(image.size) < 200 or np.std(np.asarray(image.convert("L"), dtype=float)) < 5.0:
            raise SystemExit(f"preview {path.name} looks blank: size={image.size}")


def main() -> int:
    OUT.mkdir(exist_ok=True)
    topo, meta = planet_mod.generate_demo_planet()
    planet = PlanetField.from_bytes(topo.SerializeToString())
    render_global(planet, meta["radius_m"], meta["continent_dirs"][0]).save(
        OUT / "00_global_planet.png")
    # fbm ground detail is render-only: gameplay keeps SiteField pure (detail_amplitude_m=0)
    site = planet_mod.SiteField(anchor_dir=np.asarray(meta["continent_dirs"][0]),
                                detail_amplitude_m=6.0)
    render_site(site).save(OUT / "01_site_ground_level.png")
    import xdb_camera as camera
    render_player_view(site, camera.CameraMode.FIRST_PERSON).save(
        OUT / "03_first_person.png")
    render_player_view(site, camera.CameraMode.THIRD_PERSON).save(
        OUT / "04_third_person.png")
    render_coastline().save(OUT / "05_coastline_water_vs_air.png")
    strata_profile(planet_mod.PlanetProfile(), OUT / "02_strata_temperature_pressure.png")
    for name in ("00_global_planet.png", "01_site_ground_level.png",
                 "02_strata_temperature_pressure.png", "03_first_person.png",
                 "04_third_person.png", "05_coastline_water_vs_air.png"):
        _verify(OUT / name)
        print(f"wrote planet_previews/{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
