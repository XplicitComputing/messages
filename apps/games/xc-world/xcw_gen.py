"""Deterministic seeded planet generator producing Messages::Topology worlds.

A world is a base sphere (the sea-level reference) with superposed implicit-shape
features at three scales, built only from operators whose semantics are pinned by
tests/test_sdf_formulas.py:

    large  : continent clusters   -- SMOOTH_UNION of blob chains onto the base sphere
    medium : mountain ranges      -- SMOOTH_UNION arcs of spheres, blended into continents
    small  : craters (DIFFERENCE + torus rim), canyons (chain DIFFERENCE), boulders

Determinism is a feature (house rule): identical seed+params produce byte-identical
.xcg/.xco output. All randomness flows through sfc32 seeded by an integer mix of the
seed string; placement decisions use only PRNG draws and closed-form geometry -- never
evaluated-field feedback -- so web/xcw_gen.js can mirror this module exactly (parity
tested in tests/parity_test.mjs). No wall-clock values enter any artifact.

Units: SI metres by default (radius=6371e3 m, Earth-like); length_units enum 0 (m) is
recorded on grid_control/mesh_control per house convention. Renderers may normalise by
the base radius for fp32 shader precision -- that is a presentation concern only.

NOTE on smoothing radii: SMOOTH_UNION swells the result by up to k*ln(2) beyond both
operands (smin(a,b,k) <= min(a,b), equality only as k->0). Every blend radius below is
therefore a small fraction of the intended relief/feature size, never of R directly.
"""

import hashlib
import math

from xcw_bindings import Shape, Topology, Vector64, Record64, Extrema
import xcw_sdf as S

GENERATOR_VERSION = "1.0"

# ---------------------------------------------------------------------------
# PRNG: sfc32 seeded via FNV-1a + splitmix32-style integer mixing.
# Every operation is exact uint32 arithmetic; web/xcw_gen.js mirrors this verbatim.
# ---------------------------------------------------------------------------
_M32 = 0xFFFFFFFF


def seed_states(seed_str):
    """Derive the four sfc32 state words from a seed string (cross-language stable)."""
    h = 0x811C9DC5
    for byte in ("xc-world|" + seed_str).encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & _M32
    states = []
    x = h
    for _ in range(4):
        x = (x + 0x9E3779B9) & _M32
        z = x
        z = ((z ^ (z >> 16)) * 0x21F0AAAD) & _M32
        z = ((z ^ (z >> 15)) * 0x735A2D97) & _M32
        states.append((z ^ (z >> 15)) & _M32)
    if all(v == 0 for v in states):
        states[0] = 1
    return states


class Rng:
    def __init__(self, seed_str):
        self.a, self.b, self.c, self.d = seed_states(seed_str)

    def next_u32(self):
        a, b, c, d = self.a, self.b, self.c, self.d
        t = (a + b) & _M32
        a = b ^ (b >> 9)
        b = (c + (c << 3)) & _M32
        c = ((c << 21) | (c >> 11)) & _M32
        d = (d + 1) & _M32
        t = (t + d) & _M32
        self.a, self.b, self.c, self.d = a, b, c, d
        return t

    def uniform(self, lo=0.0, hi=1.0):
        # 53-bit mantissa from two u32 draws: exact in fp64 and in JS doubles
        hi_bits = self.next_u32() >> 5      # 27 bits
        lo_bits = self.next_u32() >> 6      # 26 bits
        v = (hi_bits * 67108864.0 + lo_bits) / 9007199254740992.0  # /2^53
        return lo + (hi - lo) * v

    def randint(self, lo, hi):
        """Inclusive integer range."""
        return lo + int(self.uniform(0, hi - lo + 1)) % (hi - lo + 1)


# ---------------------------------------------------------------------------
# small vector helpers (pure python; mirrored in JS with identical operation order)
# ---------------------------------------------------------------------------
def v_add(a, b): return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
def v_sub(a, b): return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
def v_scale(a, s): return [a[0] * s, a[1] * s, a[2] * s]
def v_dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def v_cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
def v_norm(a): return math.sqrt(v_dot(a, a))
def v_normalize(a):
    n = v_norm(a)
    return [a[0] / n, a[1] / n, a[2] / n] if n > 0 else [0.0, 0.0, 0.0]


def tangent_basis(d):
    """Deterministic orthonormal (t1, t2) spanning the plane orthogonal to unit d."""
    helper = [1.0, 0.0, 0.0] if abs(d[0]) < 0.9 else [0.0, 1.0, 0.0]
    t1 = v_normalize(v_cross(d, helper))
    t2 = v_cross(d, t1)
    return t1, t2


def fibonacci_dir(i, n):
    """Unit vector on the sphere, low-discrepancy spiral (same formula as JS mirror)."""
    golden = math.pi * (3.0 - math.sqrt(5.0))
    y = 1.0 - 2.0 * ((i + 0.5) / n)
    r = math.sqrt(max(0.0, 1.0 - y * y))
    theta = golden * i
    return [math.cos(theta) * r, y, math.sin(theta) * r]


def random_unit_dir(rng):
    """Uniform point on the unit sphere from two PRNG draws (z, phi); mirrors JS exactly."""
    z = rng.uniform(-1.0, 1.0)
    phi = rng.uniform(0.0, 2.0 * math.pi)
    r = math.sqrt(max(0.0, 1.0 - z * z))
    return [r * math.cos(phi), z, r * math.sin(phi)]


def jitter_dir(d, rng, max_angle):
    """Random tangent offset of at most max_angle radians from unit vector d."""
    t1, t2 = tangent_basis(d)
    ang = rng.uniform(0.0, max_angle)
    phi = rng.uniform(0.0, 2.0 * math.pi)
    off = v_add(v_scale(t1, math.cos(phi) * math.tan(ang)), v_scale(t2, math.sin(phi) * math.tan(ang)))
    return v_normalize(v_add(d, off))


# ---------------------------------------------------------------------------
# world builder: accumulates NODE1 centers + ShapeParams rows alongside the tree
# ---------------------------------------------------------------------------
class WorldBuilder:
    def __init__(self):
        self.centers = []      # flat [x,y,z,...] for Topology.nodes.element_centers
        self.params_rows = []  # list of 8-float rows, indexed by element_index
        self.n_leaves = 0

    def add_leaf(self, opcode, center, value=0.0, params8=None):
        ei = len(self.centers) // 3
        self.centers.extend([float(center[0]), float(center[1]), float(center[2])])
        row = [0.0] * 8
        if params8 is not None:
            for i, v in enumerate(params8[:8]):
                row[i] = float(v)
        self.params_rows.append(row)
        sh = Shape()
        sh.opcode = opcode
        sh.value = float(value)
        sh.element_index = ei
        self.n_leaves += 1
        return sh

    def op(self, opcode, deps, value=0.0):
        sh = Shape()
        sh.opcode = opcode
        sh.value = float(value)
        for d in deps:
            sh.dependencies.add().CopyFrom(d)
        return sh

    def sphere_at(self, center, radius):
        return self.add_leaf(S.SPHERE2, center, value=radius)


DEFAULT_PARAMS = {
    "radius_m": 6371000.0,          # Earth-like; SI metres (length_units enum 0)
    "relief_frac": [0.020, 0.045],  # target peak relief as fraction of R (stylised game planet)
    "continents": 4,                # large-scale landmass clusters
    "continent_blobs": [3, 6],      # spheres per cluster
    "continent_radius_frac": [0.10, 0.22],   # blob radii as fraction of R
    "mountain_chains": 5,           # medium-scale ranges
    "mountain_spheres": [4, 8],
    "mountain_radius_frac": [0.015, 0.040],
    "craters": 6,                   # small-scale impact bowls (+ torus rims)
    "crater_radius_frac": [0.020, 0.060],
    "canyons": 3,                   # chain-cut trenches
    "boulders": 12,                 # tiny surface scatter unions
}


def generate_world(seed_str, params=None):
    """Build a planet Topology from a seed string and (optional) parameter overrides.

    Returns (topology, meta) where meta is a JSON-safe provenance dict (no wall clock).
    """
    p = dict(DEFAULT_PARAMS)
    if params:
        p.update(params)
    R = float(p["radius_m"])
    rng = Rng(seed_str)
    relief = R * rng.uniform(*p["relief_frac"])   # planet-wide relief budget for this seed
    wb = WorldBuilder()

    # -- base sphere: the sea-level reference -------------------------------
    world = wb.sphere_at([0.0, 0.0, 0.0], R)

    continent_dirs = []

    # -- large scale: continents --------------------------------------------
    n_cont = int(p["continents"])
    for i in range(n_cont):
        d_c = jitter_dir(random_unit_dir(rng), rng, 0.35)
        continent_dirs.append(d_c)
        m = rng.randint(*p["continent_blobs"])
        sub = None
        e_sum = 0.0
        for j in range(m):
            d_b = jitter_dir(d_c, rng, 0.22) if (i + j) else d_c
            rr = R * rng.uniform(*p["continent_radius_frac"])
            # per-blob target top elevation; sink the centre so only a cap protrudes:
            #   top = rho + rr  =>  rho = R + e - rr
            e_j = relief * rng.uniform(0.3, 1.0) / max(1, m) ** 0.5
            e_sum += e_j
            c_b = v_scale(d_b, R + e_j - rr)
            leaf = wb.sphere_at(c_b, rr)
            # intra-cluster blend: fraction of the cluster's own relief (swelling <= 0.69k)
            sub = leaf if sub is None else wb.op(S.SMOOTH_UNION, [sub, leaf],
                                                 value=0.5 * e_sum / m)
        k_big = 0.35 * (e_sum / m) + 0.15 * relief
        world = wb.op(S.SMOOTH_UNION, [world, sub], value=k_big)

    # -- medium scale: mountain ranges ---------------------------------------
    n_chains = int(p["mountain_chains"])
    for i in range(n_chains):
        base_dir = continent_dirs[rng.randint(0, len(continent_dirs) - 1)] if continent_dirs \
            else random_unit_dir(rng)
        # random great-circle start + direction for the range
        d0 = jitter_dir(base_dir, rng, 0.18)
        u1, u2 = tangent_basis(d0)
        step_ang = rng.uniform(0.045, 0.095)
        heading = rng.uniform(0.0, 2.0 * math.pi)
        n_sph = rng.randint(*p["mountain_spheres"])
        r_base = R * rng.uniform(*p["mountain_radius_frac"])
        peak_e = relief * rng.uniform(1.0, 1.6)     # peaks rise above the continental budget
        sub = None
        for j in range(n_sph):
            # advance along the arc with a meandering heading
            ang = step_ang * (j + 1)
            hdg = heading + 0.6 * math.sin(2.3 * j + i)
            dir_j = v_normalize(v_add(
                v_scale(d0, math.cos(ang)),
                v_scale(v_add(v_scale(u1, math.cos(hdg)), v_scale(u2, math.sin(hdg))), math.sin(ang))))
            env = math.sin(math.pi * (j + 0.5) / n_sph) ** 0.7   # ridge envelope: fat middle
            rr = r_base * env * rng.uniform(0.75, 1.25)
            e_j = peak_e * env
            c_m = v_scale(dir_j, R + e_j - rr)      # sink so the cap tops out at R + e_j
            leaf = wb.sphere_at(c_m, rr)
            sub = leaf if sub is None else wb.op(S.SMOOTH_UNION, [sub, leaf], value=0.5 * r_base)
        world = wb.op(S.SMOOTH_UNION, [world, sub], value=0.4 * r_base)

    # -- small scale: craters with torus rims ---------------------------------
    n_cr = int(p["craters"])
    for i in range(n_cr):
        d_k = jitter_dir(continent_dirs[rng.randint(0, len(continent_dirs) - 1)] if continent_dirs
                         else random_unit_dir(rng), rng, 0.30)
        rc = R * rng.uniform(*p["crater_radius_frac"])
        depth_frac = rng.uniform(0.5, 0.9)
        h_off = rc * (1.0 - depth_frac)          # cutter centre height above local surface
        r_s = R + relief * rng.uniform(-0.2, 0.8)  # analytic local-surface stand-in (no field feedback)
        c_cut = v_scale(d_k, r_s + h_off)
        cutter = wb.sphere_at(c_cut, rc)
        world = wb.op(S.DIFFERENCE, [world, cutter])          # DIFFERENCE(a,b)=a\b : b cuts a
        if rng.uniform(0.0, 1.0) < 0.8:                        # most craters keep a rim
            mouth_r = math.sqrt(max(rc * rc - h_off * h_off, 1e-9)) * rng.uniform(0.95, 1.15)
            tube = rc * rng.uniform(0.03, 0.06)
            c_rim = v_scale(d_k, r_s + tube * 0.2)
            rim = wb.add_leaf(S.TORUS3, c_rim, value=tube,
                              params8=[d_k[0], d_k[1], d_k[2], mouth_r])
            world = wb.op(S.SMOOTH_UNION, [world, rim], value=0.5 * tube)

    # -- small scale: canyons (one chained cutter subtree per canyon) ----------
    n_can = int(p["canyons"])
    for i in range(n_can):
        base_dir = continent_dirs[rng.randint(0, len(continent_dirs) - 1)] if continent_dirs \
            else random_unit_dir(rng)
        d0 = jitter_dir(base_dir, rng, 0.15)
        u1, u2 = tangent_basis(d0)
        step_ang = rng.uniform(0.03, 0.06)
        heading = rng.uniform(0.0, 2.0 * math.pi)
        n_sph = rng.randint(4, 7)
        r_cav = R * rng.uniform(0.012, 0.025)
        sub = None
        for j in range(n_sph):
            ang = step_ang * (j + 1)
            hdg = heading + 0.9 * math.sin(3.1 * j + 2.0 * i)
            dir_j = v_normalize(v_add(
                v_scale(d0, math.cos(ang)),
                v_scale(v_add(v_scale(u1, math.cos(hdg)), v_scale(u2, math.sin(hdg))), math.sin(ang))))
            c_x = v_scale(dir_j, R * rng.uniform(0.995, 1.005))
            leaf = wb.sphere_at(c_x, r_cav * rng.uniform(0.8, 1.2))
            sub = leaf if sub is None else wb.op(S.SMOOTH_UNION, [sub, leaf], value=0.3 * r_cav)
        world = wb.op(S.DIFFERENCE, [world, sub])

    # -- small scale: boulders --------------------------------------------------
    n_bld = int(p["boulders"])
    for i in range(n_bld):
        d_b = jitter_dir(fibonacci_dir((i * 13) % max(1, n_bld), n_bld + 7), rng, 0.5)
        r_b = R * rng.uniform(0.002, 0.006)
        c_b = v_scale(d_b, R + relief * rng.uniform(-0.3, 1.0) - 0.4 * r_b)
        leaf = wb.sphere_at(c_b, r_b)
        world = wb.op(S.SMOOTH_UNION, [world, leaf], value=0.25 * r_b)

    # -- assemble Topology ------------------------------------------------------
    topo = Topology()
    topo.implicit_shape.CopyFrom(world)
    topo.name = f"world_{seed_str}"
    topo.ndim = 3
    topo.revision.major_rev = 1
    topo.revision.minor_rev = 0
    topo.info = (f"xc-world generated planet; seed={seed_str}; generator v{GENERATOR_VERSION}; "
                 f"length units: metres (enum 0)")

    n_nodes = len(wb.centers) // 3
    topo.nodes.element_types.extend([S.NODE1] * n_nodes)
    topo.nodes.element_ids.extend([0] * n_nodes)          # Default region per element.hpp
    topo.nodes.element_centers.extend(wb.centers)

    if wb.params_rows:                                     # ShapeParams arena, row i <-> element_index i
        rec = Record64(name="world_shape_params", length_units=0)
        vec = Vector64(name="ShapeParams", components=8, units="", interleaved=False)
        flat = []
        for row in wb.params_rows:
            flat.extend(row)
        vec.values.extend(flat)
        vec.size_hint.extend([len(wb.params_rows), 8])    # house rule: size_hint always populated
        rec.data.append(vec)
        topo.data.CopyFrom(rec)

    ext = Extrema(dims=3, is_set=True, coordinate_space=0)
    lim = R * 1.6
    ext.min.extend([-lim, -lim, -lim])
    ext.max.extend([lim, lim, lim])
    topo.grid_control.bounds.CopyFrom(ext)
    topo.mesh_control.bounds.CopyFrom(ext)
    topo.grid_control.length_units = 0                    # enum 0 = metres (house convention)
    topo.mesh_control.length_units = 0

    meta = {
        "generator": f"xc-world/{GENERATOR_VERSION}",
        "seed": seed_str,
        "params": p,
        "relief_m": relief,
        "radius_m": R,
        "node_count": n_nodes,
        "leaf_count": wb.n_leaves,
        "continent_dirs": [list(map(float, d)) for d in continent_dirs],
    }
    meta["params_sha256"] = hashlib.sha256(
        repr(sorted(p.items())).encode("utf-8")).hexdigest()[:16]
    return topo, meta
