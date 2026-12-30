"""Demo planet for xc-deepbarron, in xc-world's encoding -- plus the game layers on top.

The generator emits an xc-world-compatible Topology (NODE1 centres + ShapeParams arena,
operator tree of SMOOTH_UNION / DIFFERENCE) with **19 leaves** -- under the 20-primitive
budget -- at a diameter of 6e6 m. Mountain chains peak at 10,000 m above sea level and
three ocean basins cut the sea floor to a deepest point of 11,000 m (see `sea_stats`).
It is deliberately planet-scale only: continents and mountains are kilometres tall,
which is what xc-world's tree expresses well.
Terrain down to 100 m lives in `SiteField`, a tangent-plane heightfield evaluated locally
at one anchor site; the two scales meet at the surface, not in one primitive tree.

On top of geometry sit the game rules:

* **Strata** -- regolith (0-5 m, inside the 1-10 m top layer), then rock and mineral
  layers at tens and hundreds of metres. Pressure is the lithostatic integral over layer
  densities; temperature follows a declared geothermal gradient.
* **Water** -- xc-world's sea-level sphere is kept as an analytic water surface (up = 0 in
  site coordinates). Drilling is allowed from above the waterline, or anywhere with a rig:
  `can_dig` refuses submerged mouths without one. Deep seas are therefore drillable, but
  only after hauling a rig out -- logistics, not a ban.
"""
from __future__ import annotations

import hashlib
import math
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

import spatial_pb2 as xs  # noqa: E402
from xdb_excavate import (CYLINDER3, DIFFERENCE, NODE1, SMOOTH_UNION, SPHERE2, TORUS3)  # noqa: E402

DEMO_RADIUS_M = 3.0e6                       # diameter 6e6 m, per the design note
GENERATOR_VERSION = "deepbarron-planet/1.0"


def _seed_int(seed_str: str) -> int:
    return int.from_bytes(hashlib.sha256(f"xc-deepbarron|{seed_str}".encode()).digest()[:8], "big")


# -- small vector helpers (pure python, deterministic) -----------------------------------------
def _unit(v) -> np.ndarray:
    a = np.asarray(v, dtype=np.float64)
    return a / np.linalg.norm(a)


def _tangent_basis(d: np.ndarray):
    helper = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    t1 = _unit(np.cross(d, helper))
    return t1, np.cross(d, t1)


def _jitter(rng: random.Random, d: np.ndarray, max_angle: float) -> np.ndarray:
    t1, t2 = _tangent_basis(d)
    ang = rng.uniform(0.0, max_angle)
    phi = rng.uniform(0.0, 2.0 * math.pi)
    return _unit(d + (math.cos(phi) * math.tan(ang)) * t1 + (math.sin(phi) * math.tan(ang)) * t2)


class _Builder:
    """Accumulates NODE1 centres + ShapeParams rows alongside the shape tree."""

    def __init__(self):
        self.centers: list[float] = []
        self.params_rows: list[list[float]] = []
        self.n_leaves = 0

    def add_leaf(self, opcode, center, value=0.0, params8=None):
        ei = len(self.centers) // 3
        self.centers.extend(float(v) for v in center)
        row = [0.0] * 8
        if params8:
            for i, v in enumerate(params8[:8]):
                row[i] = float(v)
        self.params_rows.append(row)
        shape = xs.Shape()
        shape.opcode, shape.value, shape.element_index = opcode, float(value), ei
        self.n_leaves += 1
        return shape

    def op(self, opcode, deps, value=0.0):
        shape = xs.Shape()
        shape.opcode, shape.value = opcode, float(value)
        for dep in deps:
            shape.dependencies.add().CopyFrom(dep)
        return shape

    def sphere_at(self, center, radius):
        return self.add_leaf(SPHERE2, center, value=radius)


def generate_demo_planet(seed: str = "deepbarron-demo", radius_m: float = DEMO_RADIUS_M):
    """Build the demo planet Topology. Returns (topology, meta).

    19 leaves total: base sphere, 4 continent blobs, 6 mountain spheres, crater cutter +
    torus rim, 2-cutter canyon, 3 ocean-basin cutters, 1 boulder. Deterministic in `seed`.
    """
    rng = random.Random(_seed_int(seed))
    R = float(radius_m)
    wb = _Builder()
    # Sea floor: the base sphere sits MEAN_SEA_DEPTH_M below the sea level (R), so open
    # ocean is a flat shelf at that depth; continents and mountains rise from it, and
    # ocean basins cut deeper still. Sea level itself stays analytic (radius R).
    MEAN_SEA_DEPTH_M = 3200.0
    world = wb.sphere_at([0.0, 0.0, 0.0], R - MEAN_SEA_DEPTH_M)   # sea-floor reference
    continent_dirs: list[np.ndarray] = []

    def blob_cap(direction, radius, elevation):
        """Sphere sunk so its cap tops out `elevation` metres above the base sphere."""
        return wb.sphere_at(direction * (R + elevation - radius), radius)

    # large scale: two continent clusters of two blobs each
    for _ in range(2):
        d_c = _unit([rng.gauss(0, 1) for _ in range(3)])
        continent_dirs.append(d_c)
        sub = None
        for j in range(2):
            d_b = d_c if j == 0 else _jitter(rng, d_c, 0.20)
            leaf = blob_cap(d_b, R * rng.uniform(0.05, 0.09), rng.uniform(1200.0, 2500.0))
            sub = leaf if sub is None else wb.op(SMOOTH_UNION, [sub, leaf], value=800.0)
        world = wb.op(SMOOTH_UNION, [world, sub], value=1500.0)

    # medium scale: two mountain chains of three spheres each; the middle sphere's cap
    # tops out at exactly 10,000 m above sea level (envelope normalised so its peak is 1.0;
    # SMOOTH_UNION swelling only adds height on top of that).
    PEAK_M = 10_000.0
    mountain_dirs: list[np.ndarray] = []
    for _ in range(2):
        d0 = _jitter(rng, continent_dirs[rng.randrange(len(continent_dirs))], 0.15)
        u1, u2 = _tangent_basis(d0)
        heading = rng.uniform(0.0, 2.0 * math.pi)
        sub = None
        for j in range(3):
            ang = 0.06 * (j + 1)
            direction = _unit(np.cos(ang) * d0
                              + np.sin(ang) * (math.cos(heading) * u1 + math.sin(heading) * u2))
            envelope = math.sin(math.pi * (j + 0.5) / 3.0) ** 0.7 / 0.904
            if j == 1:
                mountain_dirs.append(direction)
            leaf = blob_cap(direction, R * rng.uniform(0.008, 0.014),
                            PEAK_M * envelope)
            sub = leaf if sub is None else wb.op(SMOOTH_UNION, [sub, leaf], value=1200.0)
        world = wb.op(SMOOTH_UNION, [world, sub], value=2000.0)

    # small scale (planet tree): one crater with a torus rim
    d_k = _jitter(rng, continent_dirs[0], 0.25)
    rc = R * 0.02
    cutter = wb.sphere_at(d_k * (R + rc * 0.35), rc)
    world = wb.op(DIFFERENCE, [world, cutter])
    rim = wb.add_leaf(TORUS3, d_k * (R + 60.0), value=rc * 0.04,
                      params8=[float(d_k[0]), float(d_k[1]), float(d_k[2]), rc * 0.9])
    world = wb.op(SMOOTH_UNION, [world, rim], value=rc * 0.02)

    # one canyon: two cutters unioned, then DIFFERENCE against the planet
    d0 = _jitter(rng, continent_dirs[-1], 0.12)
    u1, u2 = _tangent_basis(d0)
    sub = None
    for j in range(2):
        ang = 0.05 * (j + 1)
        direction = _unit(np.cos(ang) * d0 + np.sin(ang) * u1)
        leaf = wb.sphere_at(direction * R, R * rng.uniform(0.006, 0.009))
        sub = leaf if sub is None else wb.op(SMOOTH_UNION, [sub, leaf], value=800.0)
    world = wb.op(DIFFERENCE, [world, sub])

    # ocean basins: three cutter spheres sunk below sea level (DIFFERENCE). A cutter of
    # radius rc centred at radial distance R - depth + rc leaves its near cap at R - depth,
    # so the basin floor sits `depth` metres under the sea-level sphere. Placed away from
    # continents so land and ocean stay distinct.
    BASINS = ((3500.0, 0.10), (4200.0, 0.09), (11000.0, 0.07))   # (depth [m], radius / R)
    basin_dirs: list[np.ndarray] = []
    for depth_m, radius_frac in BASINS:
        rc = radius_frac * R
        direction = None
        for _attempt in range(60):
            candidate = _unit([rng.gauss(0, 1) for _ in range(3)])
            if all(np.dot(candidate, d) < math.cos(0.9) for d in continent_dirs) and \
                    all(np.dot(candidate, d) < math.cos(0.8) for d in basin_dirs):
                direction = candidate
                break
        if direction is None:
            raise ValueError("could not place an ocean basin away from continents")
        basin_dirs.append(direction)
        world = wb.op(DIFFERENCE, [world,
                                   wb.sphere_at(direction * (R - depth_m + rc), rc)])

    # one boulder on the surface
    for _ in range(1):
        d_b = _unit([rng.gauss(0, 1) for _ in range(3)])
        rb = R * rng.uniform(0.0015, 0.003)
        world = wb.op(SMOOTH_UNION, [world, wb.sphere_at(d_b * (R + 0.4 * rb), rb)],
                      value=0.25 * rb)

    topo = xs.Topology()
    topo.implicit_shape.CopyFrom(world)
    topo.name = f"planet_{seed}"
    topo.ndim = 3
    topo.revision.major_rev, topo.revision.minor_rev = 1, 0
    topo.info = (f"xc-deepbarron demo planet; seed={seed}; {GENERATOR_VERSION}; "
                 f"diameter {2 * R:g} m; length units: metres (enum 0)")
    n_nodes = len(wb.centers) // 3
    topo.nodes.element_types.extend([NODE1] * n_nodes)
    topo.nodes.element_ids.extend([0] * n_nodes)
    topo.nodes.element_centers.extend(wb.centers)
    if wb.params_rows:
        import vector_pb2
        rec = vector_pb2.Record64(name="planet_shape_params", length_units=0)
        vec = rec.data.add()
        vec.name, vec.units, vec.components = "ShapeParams", "[ ]", 8
        for row in wb.params_rows:
            vec.values.extend(row)
        vec.size_hint.extend([len(wb.params_rows), 8])
        topo.data.CopyFrom(rec)
    lim = R * 1.6
    for control in (topo.grid_control, topo.mesh_control):
        control.bounds.dims, control.bounds.is_set = 3, True
        control.bounds.min.extend([-lim] * 3)
        control.bounds.max.extend([lim] * 3)
        control.length_units = 0
    meta = {"generator": GENERATOR_VERSION, "seed": seed, "radius_m": R,
            "diameter_m": 2.0 * R, "leaf_count": wb.n_leaves,
            "continent_dirs": [list(map(float, d)) for d in continent_dirs],
            "mountain_dirs": [list(map(float, d)) for d in mountain_dirs],
            "basin_dirs": [list(map(float, d)) for d in basin_dirs],
            "basin_depths_m": [depth for depth, _ in BASINS],
            "sea_level_radius_m": R,
            "mean_sea_depth_m": MEAN_SEA_DEPTH_M}
    return topo, meta


def surface_radius(planet, direction, radius_m: float, iterations: int = 40) -> float:
    """Radial distance [m] of the planet surface along a unit direction (bisection)."""
    d = _unit(direction)
    lo, hi = 0.5 * radius_m, 1.3 * radius_m
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        if float(planet.evaluate([d * mid])[0]) < 0.0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def sea_stats(planet, radius_m: float, samples: int = 2048, probe_dirs=None):
    """Ocean statistics from a Fibonacci sampling of directions.

    Returns (ocean_fraction, mean_depth_m, deepest_m) where depth is measured below the
    sea-level sphere (radius_m). Vectorised bisection over all sample directions at once;
    `probe_dirs` (e.g. basin centres) are evaluated exactly so narrow deep features are
    not missed by sampling spacing.
    """
    golden = math.pi * (3.0 - math.sqrt(5.0))
    dirs = []
    for i in range(samples):
        y = 1.0 - 2.0 * ((i + 0.5) / samples)
        r = math.sqrt(max(0.0, 1.0 - y * y))
        theta = golden * i
        dirs.append(np.array([math.cos(theta) * r, y, math.sin(theta) * r]))
    lo = np.full(samples, 0.5 * radius_m)
    hi = np.full(samples, 1.3 * radius_m)
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        values = planet.evaluate(np.stack(dirs) * mid[:, None])
        inside = values < 0.0
        lo = np.where(inside, mid, lo)
        hi = np.where(inside, hi, mid)
    surface = 0.5 * (lo + hi)
    depths = radius_m - surface                       # > 0 under the sea, < 0 on land
    ocean = depths[depths > 0.0]
    if not len(ocean):
        return 0.0, 0.0, 0.0
    deepest = float(np.max(depths))
    for direction in probe_dirs or []:
        deepest = max(deepest, radius_m - surface_radius(planet, direction, radius_m))
    return float(len(ocean) / samples), float(np.mean(ocean)), deepest




def write_planet_package(seed: str = "deepbarron-demo", out_dir: Path | None = None):
    """Write the demo planet as a single .xcg plus JSON provenance. Returns (path, meta)."""
    import json
    topo, meta = generate_demo_planet(seed)
    out_dir = Path(out_dir) if out_dir is not None else HERE / "planets" / seed
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"planet_{seed}.xcg"
    path.write_bytes(topo.SerializeToString())
    (out_dir / f"planet_{seed}_meta.json").write_text(json.dumps(meta, indent=2))
    return path, meta


def flatten_tree(topology):
    """Flatten implicit_shape into post-order node rows for the web kernel.

    Each row is [opcode, value, dep0, dep1, element_index] with deps as indices into the
    flattened list (-1 for leaves); the last row is the root. Leaf centres and ShapeParams
    ride alongside, keyed by element_index -- the same encoding xc-world's shader.js consumes.
    """
    nodes: list[list[float]] = []

    def visit(shape):
        deps = [visit(dep) for dep in shape.dependencies]
        row = [float(shape.opcode), float(shape.value),
               float(deps[0]) if len(deps) > 0 else -1.0,
               float(deps[1]) if len(deps) > 1 else -1.0,
               float(shape.element_index)]
        nodes.append(row)
        return len(nodes) - 1

    visit(topology.implicit_shape)
    centers = []
    for i in range(len(topology.nodes.element_types)):
        centers.append([float(v) for v in topology.nodes.element_centers[3 * i:3 * i + 3]])
    params = []
    for vec in topology.data.data:
        if vec.name == "ShapeParams":
            comp = vec.components or 8
            for start in range(0, len(vec.values), comp):
                params.append([float(v) for v in vec.values[start:start + comp]])
    return nodes, centers, params


def export_planet_js(seed: str = "deepbarron-demo", out_path: Path | None = None) -> Path:
    """Write web/xdb_planet_data.js: the demo planet as a JS literal for both web views.

    Both viewers load this file (a plain <script>, so file:// works); the Python generator
    stays the single source of truth, and tests/planet_js_parity_test.py pins the JS
    evaluator against PlanetField.evaluate. Regenerate after changing the generator.
    """
    import json
    topo, meta = generate_demo_planet(seed)
    nodes, centers, params = flatten_tree(topo)
    payload = {
        "seed": seed,
        "generator": GENERATOR_VERSION,
        "radius_m": float(meta["radius_m"]),
        "sea_level_radius_m": float(meta["sea_level_radius_m"]),
        "nodes": nodes,
        "centers": centers,
        "params": params,
        "continent_dirs": meta["continent_dirs"],
        "mountain_dirs": meta["mountain_dirs"],
    }
    out_path = Path(out_path) if out_path is not None else HERE / "web" / "xdb_planet_data.js"
    out_path.write_text(
        "// Generated by xdb_planet.export_planet_js -- do not edit by hand.\n"
        f"// Regenerate with: python3 xc-deepbarron.py planet-data --seed {seed}\n"
        "const XdbPlanetData = " + json.dumps(payload) + ";\n")
    return out_path


# -- strata: temperature and pressure as functions of depth -------------------------------------
@dataclass(frozen=True)
class Layer:
    name: str
    top_m: float                       # [m] below surface; first layer starts at 0
    bottom_m: float | None             # [m]; None = unbounded
    density_kg_m3: float               # [kg/m^3]
    grade_fraction: float              # dimensionless ore grade of the layer


DEFAULT_STRATA = (
    Layer("regolith", 0.0, 5.0, 1600.0, 0.02),        # top layer: inside the 1-10 m band
    Layer("weathered rock", 5.0, 40.0, 2400.0, 0.08),
    Layer("ore-bearing", 40.0, 120.0, 2700.0, 0.35),
    Layer("deep basalt", 120.0, 400.0, 2900.0, 0.12),
    Layer("mantle", 400.0, None, 3300.0, 0.05),
)


@dataclass(frozen=True)
class PlanetProfile:
    """Declared thermal/pressure constants for one planet; data, not code."""
    radius_m: float = DEMO_RADIUS_M
    surface_temp_k: float = 300.0                  # [K] at the surface (~300 K per design)
    geothermal_gradient_k_per_m: float = 0.40      # [K/m] game-world: >450 K by ~400 m depth
    gravity_m_s2: float = 9.80665                  # [m/s^2]
    strata: tuple[Layer, ...] = DEFAULT_STRATA

    def layer_at(self, depth_m: float) -> Layer:
        if depth_m < 0:
            raise ValueError(f"depth cannot be negative: {depth_m}")
        for layer in self.strata:
            if layer.bottom_m is None or depth_m < layer.bottom_m:
                return layer
        return self.strata[-1]

    def density_at(self, depth_m: float) -> float:
        """[kg/m^3] of the layer containing `depth_m` -- feed to excavate(density_fn=...)."""
        return self.layer_at(depth_m).density_kg_m3

    def temperature_k(self, depth_m: float) -> float:
        """Geothermal gradient [K]: T = surface + gradient x depth."""
        if depth_m < 0:
            raise ValueError(f"depth cannot be negative: {depth_m}")
        return self.surface_temp_k + self.geothermal_gradient_k_per_m * depth_m

    def pressure_pa(self, depth_m: float) -> float:
        """Lithostatic integral [Pa]: g x sum(rho_i x thickness_i) over layers above."""
        if depth_m < 0:
            raise ValueError(f"depth cannot be negative: {depth_m}")
        column = 0.0
        for layer in self.strata:
            bottom = depth_m if layer.bottom_m is None else min(depth_m, layer.bottom_m)
            if bottom > layer.top_m:
                column += layer.density_kg_m3 * (bottom - layer.top_m)
            if layer.bottom_m is not None and depth_m <= layer.bottom_m:
                break
        return self.gravity_m_s2 * column

    def conditions_at(self, depth_m: float):
        """(temperature [K], pressure [Pa], layer) at a depth -- the envelope inputs."""
        return (self.temperature_k(depth_m), self.pressure_pa(depth_m),
                self.layer_at(depth_m))


# -- local site field: terrain down to 100 m, in tangent-plane coordinates -----------------------
@dataclass
class SiteField:
    """Heightfield at one anchor site. Local axes: east [m], up [m] (sea level = 0), north [m].

    Height is a sum of closed-form patterns at three scales -- large hills (~4 km wavelength,
    ~90 m), medium ridges (~800 m, ~22 m) and small undulation (~150 m, ~4 m) -- so terrain
    detail reaches the 100 m scale without adding primitives to the planet tree. Two distant
    ridge lines (north at ~1.8 km, east at ~2.2 km, up to ~900 m) give first-person views
    visible hills nearby and mounts on the horizon. The flat tangent approximation is honest
    within a few kilometres of the anchor; depth below the surface is measured against this
    heightfield.
    """
    anchor_dir: np.ndarray = field(default_factory=lambda: np.array([0.0, 1.0, 0.0]))
    radius_m: float = DEMO_RADIUS_M
    base_elevation_m: float = 60.0                 # [m] above sea level at the anchor
    detail_amplitude_m: float = 0.0                # [m] fbm ground detail; 0 keeps gameplay pure

    def __post_init__(self):
        self.anchor_dir = _unit(self.anchor_dir)
        self.t1, self.t2 = _tangent_basis(self.anchor_dir)   # east, north

    def height(self, east, north) -> np.ndarray:
        """Surface elevation [m] above sea level at (east, north). Vectorised."""
        e = np.asarray(east, dtype=np.float64)
        n = np.asarray(north, dtype=np.float64)
        large = 90.0 * np.sin(e / 4000.0) * np.cos(n / 3500.0 - 0.7)
        medium = 22.0 * np.abs(np.sin(e / 800.0 + 0.4)) * np.cos(n / 900.0 + 1.9)
        small = 4.0 * np.sin(e / 150.0) * np.cos(n / 170.0 + 2.1)
        # distant ridge lines: gaussian walls far enough away to read as mountains
        north_ridge = 900.0 * np.exp(-((n - 1800.0) / 600.0) ** 2) * (0.7 + 0.3 * np.sin(e / 900.0))
        east_ridge = 700.0 * np.exp(-((e - 2200.0) / 550.0) ** 2) * (0.7 + 0.3 * np.cos(n / 800.0))
        height = self.base_elevation_m + large + medium + small + north_ridge + east_ridge
        if self.detail_amplitude_m > 0.0:
            height += self._fbm(e, n)
        return height

    @staticmethod
    def _value_noise(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Deterministic value noise on an integer lattice (exact uint32 hashing).

        Smoothstep-interpolated between corner hashes in [-1, 1]; no float sin tricks,
        so the same coordinates give bit-identical results everywhere.
        """
        ix = np.floor(x).astype(np.int64)
        iy = np.floor(y).astype(np.int64)
        fx = x - ix
        fy = y - iy
        def corner(dx, dy):
            h = ((ix + dx) * 73856093) ^ ((iy + dy) * 19349663)
            h = (h ^ (h >> 13)) * 1274126177
            masked = (h & 0x7FFFFFFF).astype(np.float64)
            return masked / float(2 ** 30) - 1.0
        ux = fx * fx * (3.0 - 2.0 * fx)
        uy = fy * fy * (3.0 - 2.0 * fy)
        return ((corner(0, 0) * (1 - ux) + corner(1, 0) * ux) * (1 - uy)
                + (corner(0, 1) * (1 - ux) + corner(1, 1) * ux) * uy)

    def _fbm(self, e: np.ndarray, n: np.ndarray) -> np.ndarray:
        """Four octaves of value noise at 96/48/24/12 m wavelengths -- ground texture
        visible from eye height without breaking the smooth large-scale terrain."""
        total = np.zeros_like(np.asarray(e, dtype=np.float64))
        amplitude = 1.0
        for scale in (96.0, 48.0, 24.0, 12.0):
            total += amplitude * self._value_noise(e / scale + 37.1, n / scale - 11.7)
            amplitude *= 0.5
        return self.detail_amplitude_m * total / 1.875

    def surface_sdf(self, local) -> np.ndarray:
        """Heightfield SDF [m] at local (east, up, north): negative below the surface.

        Vertical distance is a conservative approximation for steep slopes; renderers
        should march with a safety factor (the preview renderer uses 0.8)."""
        pts = np.asarray(local, dtype=np.float64).reshape(-1, 3)
        return pts[:, 1] - self.height(pts[:, 0], pts[:, 2])

    def depth_below_surface(self, local) -> float:
        """[m] below the terrain surface at a local point; 0 above ground."""
        e, up, n = (float(v) for v in local)
        return max(0.0, float(self.height(e, n)) - up)

    def water_depth(self, east: float, north: float) -> float:
        """[m] of sea above the seabed at (east, north); 0 on land. Sea level is up = 0."""
        return max(0.0, -float(self.height(east, north)))

    def to_world(self, local) -> np.ndarray:
        """Local (east, up, north) [m] -> planet-centred world coordinates [m]."""
        e, up, n = (float(v) for v in local)
        return self.anchor_dir * (self.radius_m + up) + self.t1 * e + self.t2 * n

    def can_dig(self, origin_local, has_rig: bool = False):
        """Water rule. Returns (allowed, reason).

        A dig mouth at or above sea level needs no rig -- the equipment stands on land.
        A submerged mouth is allowed only with a rig platform hauled out first; deep seas
        are drillable, but logistics gates them rather than banning them outright.
        """
        up = float(origin_local[1])
        if up >= 0.0:
            return True, "mouth above sea level: equipment stands on land"
        if has_rig:
            return True, "submerged mouth with rig platform in place"
        return False, (f"mouth {up:g} m below sea level: haul a rig out before drilling "
                       f"underwater")


def _self_test() -> int:
    topo, meta = generate_demo_planet()
    if meta["leaf_count"] >= 20:
        print(f"FAIL demo planet has {meta['leaf_count']} leaves, budget is under 20")
        return 1
    from xdb_excavate import PlanetField
    planet = PlanetField.from_bytes(topo.SerializeToString())
    if planet.encoding != "xc-world":
        print(f"FAIL demo planet detected as {planet.encoding}")
        return 1
    R = meta["radius_m"]
    # DIFFERENCE reports max(a, -b), so deep interior points read the cutter's distance
    # rather than exactly -R; the invariant is inside and bounded by the planet radius.
    centre_d = float(planet.evaluate([[0.0, 0.0, 0.0]])[0])
    if not (-1.05 * R < centre_d < 0.0):
        print(f"FAIL planet centre should be inside and bounded: {centre_d}")
        return 1
    d = np.asarray(meta["continent_dirs"][0])
    if not float(planet.evaluate([d * (R + 500.0)])[0]) < 0:
        print("FAIL continent cap does not protrude above sea level")
        return 1
    if not float(planet.evaluate([d * (R + 40000.0)])[0]) > 0:
        print("FAIL planet surface is unbounded along a continent direction")
        return 1
    # mountains peak at 10,000 m above sea level; seas average 3-4 km deep, deepest 11 km
    for direction in meta["mountain_dirs"]:
        peak = surface_radius(planet, np.asarray(direction), R) - R
        if not (10_000.0 <= peak < 13_000.0):
            print(f"FAIL mountain peak {peak:.1f} m is outside [10000, 13000)")
            return 1
    fraction, mean_depth, deepest = sea_stats(
        planet, R, probe_dirs=[np.asarray(d) for d in meta["basin_dirs"]])
    # continents cover only a few percent of the sphere, so most samples are ocean
    if not (0.5 < fraction <= 1.0):
        print(f"FAIL ocean fraction implausible: {fraction}")
        return 1
    if not (3000.0 <= mean_depth <= 4000.0):
        print(f"FAIL mean sea depth {mean_depth:.1f} m is outside [3000, 4000]")
        return 1
    if deepest < 10_500.0:
        print(f"FAIL deepest point {deepest:.1f} m is below the 11 km design")
        return 1
    # determinism: same seed, byte-identical topology
    again, _ = generate_demo_planet()
    if again.SerializeToString() != topo.SerializeToString():
        print("FAIL demo planet is not deterministic in its seed")
        return 1

    profile = PlanetProfile()
    if profile.layer_at(3.0).name != "regolith" or profile.layer_at(60.0).name != "ore-bearing":
        print(f"FAIL strata lookup wrong: {profile.layer_at(3.0)}, {profile.layer_at(60.0)}")
        return 1
    if abs(profile.temperature_k(100.0) - (300.0 + 40.0)) > 1e-9:
        print("FAIL geothermal gradient does not follow surface + gradient x depth")
        return 1
    expected_p = profile.gravity_m_s2 * 1600.0 * 5.0          # only regolith above 5 m
    if abs(profile.pressure_pa(5.0) - expected_p) > 1e-6:
        print(f"FAIL lithostatic integral at 5 m: {profile.pressure_pa(5.0)} vs {expected_p}")
        return 1
    if not (profile.pressure_pa(400.0) > profile.pressure_pa(40.0) > 0):
        print("FAIL pressure does not increase with depth")
        return 1

    site = SiteField()
    h0 = float(site.height(0.0, 0.0))
    if not (20.0 < h0 < 200.0):
        print(f"FAIL anchor elevation implausible: {h0}")
        return 1
    grid_h = site.height(np.arange(-3000.0, 3001.0, 250.0), np.zeros(25))
    if not (grid_h.max() - grid_h.min() > 50.0):
        print("FAIL site terrain is flat -- the three scales are not present")
        return 1
    submerged = any(site.water_depth(float(e), float(n)) > 0.0
                    for e in range(-4000, 4001, 500) for n in range(-4000, 4001, 500))
    if not submerged:
        print("FAIL no submerged terrain anywhere near the site -- water rule untestable")
        return 1
    allowed, _ = site.can_dig((0.0, float(h0), 0.0))
    if not allowed:
        print("FAIL a land dig was refused")
        return 1
    allowed, reason = site.can_dig((0.0, -10.0, 0.0))
    if allowed or "rig" not in reason:
        print(f"FAIL submerged dig without rig: {allowed} {reason}")
        return 1
    allowed, _ = site.can_dig((0.0, -10.0, 0.0), has_rig=True)
    if not allowed:
        print("FAIL a rigged submerged dig was refused")
        return 1
    world_point = site.to_world((0.0, float(h0), 0.0))
    if abs(np.linalg.norm(world_point) - (R + h0)) > 1e-6 * R:
        print("FAIL local->world conversion does not preserve radius")
        return 1
    # strata density feeds excavation through density_fn
    import xdb_excavate as ex
    from xdb_mine import STARTER_DRILL
    from xdb_tally import Quantity, Tally
    prims_planet = PlanetField.from_bytes(
        __import__("xdb_world", fromlist=["author_asset"]).author_asset(
            "density_probe", [__import__("xdb_world", fromlist=["Primitive"]).Primitive(
                "sphere", (0.0, -12.0, 0.0), (8.0,))]).SerializeToString())
    ledger = Tally()
    ledger.declare(Quantity("Mass", "kg", 1_000), accounts=("ground", "store"))
    ledger.declare(Quantity("Energy", "kg m^2/s^2", ex.MINOR_PER_JOULE),
                   accounts=("grid", "plant", "heat"))
    ledger.fund("Mass", "ground", 1_000_000.0)
    ledger.fund("Energy", "grid", 50.0)
    receipt = ex.excavate(ledger, ex.ExcavationState(prims_planet),
                          origin=(0.0, -4.0, 0.0), axis=(0.0, -1.0, 0.0),
                          bit=ex.STARTER_BIT, equipment=STARTER_DRILL,
                          density_fn=lambda depth: 2000.0)
    if receipt.mass_grams != int(round(receipt.volume_m3 * 2000.0 * 1000)):
        print(f"FAIL density_fn was not used: {receipt}")
        return 1
    print("xdb_planet: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
