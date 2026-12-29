"""SDF excavation: mining as subtraction against the planet's implicit shape field.

The planet is one implicit shape (loaded from an xc-world `.xcg` or a native asset).
A dig is not a counter decrement -- it is a drill-bit primitive placed in space. The net
hole is the *union* of every dig, and the exposed surface is the zero set of the net field:

    net(p) = max(planet(p), -hole_union(p))          # DIFFERENCE(planet, holes)

Inside solid rock net < 0; inside a hole (or air) net > 0. Better tools carry different bit
shapes -- cylinder, capsule, sphere, round cone -- and upgraded designs expand the same bit.
Extracted mass is approximated by displacement: voxels newly exposed by a dig, times a
declared density, so volume, power, time and ledger mass all come from one geometry.
Structures built from waste are added back with min(), the union dual of digging.

The xc-world operator tree is evaluated here with formulas ported literally from
xc-world/xcw_sdf.py (sdfops.h): `mix` is reversed relative to GLSL, and SUBTRACT(a,b) =
max(-a, b) is "b minus a" while DIFFERENCE(a, b) = max(a, -b) is "a minus b". Apps do not
import each other, so the port lives here and its asymmetry is pinned by hand tests.
CYLINDER3 (opcode 80) is supported locally even though xcw_sdf raises on it: params are
radius, half-height about a +Y axis, matching xdb_world's native cylinder.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

import spatial_pb2 as xs  # noqa: E402
from xdb_mine import MINOR_PER_JOULE, mining_cost  # noqa: E402

# -- xc-world opcode table (common/element_types.h + common/sdfops.h) -------------------------
PLANE3, CUBOID2, SPHERE2, CAPSULE4, ELLIPSOID3, CYLINDER3, TORUS3 = 28, 50, 60, 65, 70, 80, 95
NODE1 = 1
NO_OP, INVERT, SHELL, THICKEN, THIN = 0, 130, 132, 134, 135
UNION, SMOOTH_UNION, SUBTRACT, SMOOTH_SUBTRACT = 160, 161, 162, 163
DIFFERENCE, SMOOTH_DIFFERENCE, INTERSECT, SMOOTH_INTERSECT, XOR, MIX = 164, 165, 166, 167, 170, 172
PRIMITIVES = {PLANE3, CUBOID2, SPHERE2, CAPSULE4, ELLIPSOID3, CYLINDER3, TORUS3}
UNARY_OPS = {NO_OP, INVERT, SHELL, THICKEN, THIN}
BINARY_OPS = {UNION, SMOOTH_UNION, SUBTRACT, SMOOTH_SUBTRACT, DIFFERENCE,
              SMOOTH_DIFFERENCE, INTERSECT, SMOOTH_INTERSECT, XOR, MIX}
SMOOTH_FLOOR = 1e-2

DEFAULT_DENSITY_KG_M3 = 2700.0        # [kg/m^3] declared rock density for displacement mass
STRUCTURE_ENERGY_J_PER_KG = 5.0       # [J/kg] energy to set a waste-built structure


class ExcavateError(Exception):
    """A dig, tunnel or build the world cannot honour. Nothing has moved when this raises."""


# -- operator ports (literal sdfops.h) ---------------------------------------------------------
def _mix(v1, v2, h):
    return h * v1 + (1.0 - h) * v2          # reversed vs GLSL mix -- do not "fix"


def _binary_operator(op, a, b, k):
    if op == UNION:
        return np.minimum(a, b)
    if op == SMOOTH_UNION:
        kk = max(k, SMOOTH_FLOOR)
        na, nb = -a / kk, -b / kk
        m = np.maximum(na, nb)
        return -(m + np.log(np.exp(na - m) + np.exp(nb - m))) * kk
    if op == SUBTRACT:
        return np.maximum(-a, b)            # "b minus a": first operand cuts
    if op == SMOOTH_SUBTRACT:
        kk = max(k, SMOOTH_FLOOR)
        h = np.clip(0.5 - 0.5 * (b + a) * kk, 0.0, 1.0)
        return _mix(b, -a, h) + h * (1.0 - h) / kk
    if op == DIFFERENCE:
        return np.maximum(a, -b)            # "a minus b": second operand cuts
    if op == SMOOTH_DIFFERENCE:
        kk = max(k, SMOOTH_FLOOR)
        h = np.clip(0.5 - 0.5 * (b + a) * kk, 0.0, 1.0)
        return _mix(-b, a, h) + h * (1.0 - h) / kk
    if op == INTERSECT:
        return np.maximum(a, b)
    if op == SMOOTH_INTERSECT:
        kk = max(k, SMOOTH_FLOOR)
        h = np.clip(0.5 - 0.5 * (b - a) * kk, 0.0, 1.0)
        return _mix(b, a, h) + h * (1.0 - h) / kk
    if op == XOR:
        return np.maximum(np.minimum(a, b), -np.maximum(a, b))
    if op == MIX:
        return _mix(a, b, k)
    return a


def _unary_operator(op, d, k):
    if op == INVERT:
        return -d
    if op == SHELL:
        return np.abs(d) - k
    if op == THICKEN:
        return d - k
    if op == THIN:
        return d + k
    return d


def _prim_sphere(p, r):
    return np.linalg.norm(p, axis=-1) - r


def _prim_ellipsoid(p, radii):
    r = np.asarray(radii, dtype=np.float64)
    q = p / r
    rr = p / (r * r)
    k0 = np.linalg.norm(q, axis=-1)
    k1 = np.linalg.norm(rr, axis=-1)
    return k0 * (k0 - 1.0) / k1


def _prim_capsule(p, a, b, r):
    pa = p - a
    ba = b - a
    h = np.clip(np.sum(pa * ba, axis=-1) / np.dot(ba, ba), 0.0, 1.0)
    return np.linalg.norm(pa - ba * h[..., None], axis=-1) - r


def _prim_torus(p, axis, major, minor):
    axis = np.asarray(axis, dtype=np.float64)
    axis = axis / np.linalg.norm(axis)
    helper = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(axis, helper); u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    q = np.stack([np.sum(p * u, axis=-1), np.sum(p * v, axis=-1)], axis=-1)
    ring = np.stack([np.linalg.norm(q, axis=-1) - major, np.sum(p * axis, axis=-1)], axis=-1)
    return np.linalg.norm(ring, axis=-1) - minor


def _prim_cuboid(p, b):
    q = np.abs(p) - b
    return np.linalg.norm(np.maximum(q, 0.0), axis=-1) + np.minimum(np.max(q, axis=-1), 0.0)


def _prim_plane(p, n, h):
    return np.sum(p * np.asarray(n, dtype=np.float64), axis=-1) + h


def _prim_cylinder_y(p, radius, half_height):
    radial = np.linalg.norm(p[..., [0, 2]], axis=-1) - radius
    axial = np.abs(p[..., 1]) - half_height
    return (np.minimum(np.maximum(radial, axial), 0.0)
            + np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2))


class _LeafContext:
    def __init__(self, centers=None, params=None):
        self.centers = np.asarray(centers, dtype=np.float64) if centers is not None else None
        self.params = np.asarray(params, dtype=np.float64) if params is not None else None

    def center_of(self, element_index):
        if self.centers is None or element_index >= len(self.centers):
            return np.zeros(3)
        return self.centers[element_index]

    def params_of(self, element_index):
        if self.params is None or element_index >= len(self.params):
            return np.zeros(8)
        return self.params[element_index]


def _leaf_distance(shape, p, ctx) -> np.ndarray:
    op = int(shape.opcode)
    val = float(shape.value)
    c = ctx.center_of(int(shape.element_index))
    q = p - c
    par = ctx.params_of(int(shape.element_index))
    if op == SPHERE2:
        return _prim_sphere(q, val)
    if op == ELLIPSOID3:
        return _prim_ellipsoid(q, par[0:3])
    if op == CAPSULE4:
        return _prim_capsule(q, np.zeros(3), par[0:3], val)
    if op == TORUS3:
        return _prim_torus(q, par[0:3], float(par[3]), val)
    if op == CUBOID2:
        return _prim_cuboid(np.abs(q), np.abs(par[0:3]))
    if op == PLANE3:
        n = par[0:3]
        nn = np.linalg.norm(n)
        return _prim_plane(q, n / nn if nn > 0 else n, val)
    if op == CYLINDER3:
        return _prim_cylinder_y(q, float(par[0]), float(par[1]))
    raise ExcavateError(f"unknown or unsupported primitive opcode {op}")


def _eval_tree(shape, pts: np.ndarray, ctx: _LeafContext) -> np.ndarray:
    op = int(shape.opcode)
    deps = shape.dependencies
    if op in PRIMITIVES and not deps:
        return _leaf_distance(shape, pts, ctx)
    k = float(shape.value)
    if op in UNARY_OPS:
        if len(deps) != 1:
            raise ExcavateError(f"opcode {op} expects 1 dependency, got {len(deps)}")
        return _unary_operator(op, _eval_tree(deps[0], pts, ctx), k)
    if op in BINARY_OPS:
        if len(deps) != 2:
            raise ExcavateError(f"opcode {op} expects 2 dependencies, got {len(deps)}")
        return _binary_operator(op, _eval_tree(deps[0], pts, ctx),
                                _eval_tree(deps[1], pts, ctx), k)
    raise ExcavateError(f"opcode {op} is not a primitive or operator")


def _leaf_context(topology) -> _LeafContext:
    centers = None
    nodes = topology.nodes
    if len(nodes.element_types) > 0:
        n = len(nodes.element_types)
        types = np.asarray(nodes.element_types, dtype=np.int64)
        if np.any(types != NODE1):
            raise ExcavateError("xc-world leaves require NODE1 elements")
        ec = np.asarray(nodes.element_centers, dtype=np.float64)
        if ec.size != 3 * n:
            raise ExcavateError(f"element_centers length {ec.size} != 3 * node count {n}")
        centers = ec.reshape(n, 3)
    params = None
    for vec in topology.data.data:
        if vec.name == "ShapeParams":
            vals = np.asarray(vec.values, dtype=np.float64)
            comp = vec.components or 8
            if vals.size % comp != 0:
                raise ExcavateError("ShapeParams length is not a multiple of components")
            params = vals.reshape(-1, comp)
    return _LeafContext(centers=centers, params=params)


class PlanetField:
    """The planet's implicit shape field: native union assets or xc-world operator trees."""

    def __init__(self, topology, *, encoding: str, prims=None):
        self.topology = topology
        self.encoding = encoding                    # "native" | "xc-world"
        self._prims = prims
        self._ctx = _leaf_context(topology) if encoding == "xc-world" else None

    @classmethod
    def from_topology(cls, topology) -> "PlanetField":
        names = {v.name for v in topology.data.data}
        if any(name.startswith("prim.") and name.endswith(".center") for name in names):
            import xdb_world as world
            prims = world.load_asset_from_bytes(topology.SerializeToString(), "planet")
            return cls(topology, encoding="native", prims=prims)
        if not topology.implicit_shape.dependencies and int(topology.implicit_shape.opcode) >= 128:
            pass                                    # operator root with no deps is invalid; eval raises
        return cls(topology, encoding="xc-world")

    @classmethod
    def from_bytes(cls, data: bytes) -> "PlanetField":
        topology = xs.Topology()
        try:
            parsed = topology.ParseFromString(data)
        except Exception as error:                  # protobuf raises on corrupt wire format
            raise ExcavateError(f"not a parseable Topology ({error})") from None
        if not parsed:
            raise ExcavateError("empty or unparseable Topology")
        return cls.from_topology(topology)

    def evaluate(self, points) -> np.ndarray:
        """Signed distance [m] to the planet surface: negative inside solid rock."""
        pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        if self.encoding == "native":
            import xdb_world as world
            return world.asset_sdf(pts, self._prims)
        return _eval_tree(self.topology.implicit_shape, pts, self._ctx)

    def digest(self) -> str:
        import hashlib
        return hashlib.sha256(self.topology.SerializeToString()).hexdigest()


# -- drill bits -------------------------------------------------------------------------------
def _unit(axis) -> np.ndarray:
    a = np.asarray(axis, dtype=np.float64)
    norm = np.linalg.norm(a)
    if norm == 0:
        raise ExcavateError("drill axis must be non-zero")
    return a / norm


@dataclass(frozen=True)
class DigBit:
    """A drill-bit primitive. `length_m` runs from origin along the dig's axis [m]."""

    kind: str                                       # cylinder | capsule | sphere | cone
    radius_m: float                                 # mouth / body radius [m]
    length_m: float = 0.0                           # axial extent [m]; unused for sphere
    tip_radius_m: float = 0.0                       # cone only: radius at the tip [m]

    def __post_init__(self) -> None:
        if self.kind not in ("cylinder", "capsule", "sphere", "cone"):
            raise ExcavateError(f"unknown drill-bit kind {self.kind!r}")
        if self.radius_m <= 0 or self.length_m < 0 or self.tip_radius_m < 0:
            raise ExcavateError("bit radii must be positive and length non-negative")
        if self.kind != "sphere" and self.length_m <= 0:
            raise ExcavateError(f"{self.kind} bit needs a positive length")
        if self.tip_radius_m >= self.radius_m:
            raise ExcavateError("cone tip radius must be below the mouth radius")

    def scaled(self, factor: float) -> "DigBit":
        """An upgraded design: same shape, expanded by `factor` in every dimension."""
        if factor <= 0:
            raise ExcavateError("upgrade scale must be positive")
        return DigBit(self.kind, self.radius_m * factor,
                      self.length_m * factor, self.tip_radius_m * factor)


STARTER_BIT = DigBit("cylinder", radius_m=0.5, length_m=2.0)
HYDRAULIC_BIT = DigBit("cylinder", radius_m=1.0, length_m=4.0)
PLASMA_BIT = DigBit("cone", radius_m=1.5, length_m=6.0, tip_radius_m=0.2)


def bit_for_equipment(equipment) -> DigBit:
    """The bit a tool carries: tier selects shape and size, not just efficiency."""
    return {0: STARTER_BIT, 1: HYDRAULIC_BIT, 2: PLASMA_BIT}.get(
        getattr(equipment, "tier", 0), PLASMA_BIT)


def _sd_round_cone(p, a, b, r1, r2):
    """IQ's round-cone SDF between endpoints a (radius r1) and b (radius r2)."""
    ba = b - a
    l2 = float(np.dot(ba, ba))
    rr = r1 - r2
    a2 = l2 - rr * rr
    il2 = 1.0 / l2
    pa = p - a
    y = np.sum(pa * ba, axis=-1)
    z = y - l2
    x2 = np.sum((pa * l2 - ba * y[..., None]) ** 2, axis=-1)
    y2 = y * y * l2
    z2 = z * z * l2
    k = math.copysign(rr * rr, rr) * x2 if rr != 0 else np.zeros_like(x2)
    out = np.empty_like(x2)
    mask_z = np.sign(z) * a2 * z2 > k
    mask_y = (~mask_z) & (np.sign(y) * a2 * y2 < k)
    out[mask_z] = np.sqrt(x2[mask_z] + z2[mask_z]) * il2 - r2
    out[mask_y] = np.sqrt(x2[mask_y] + y2[mask_y]) * il2 - r1
    rest = ~(mask_z | mask_y)
    out[rest] = (np.sqrt(x2[rest] * a2 * il2) + y[rest] * rr) * il2 - r1
    return out


def bit_sdf(points, origin, axis, bit: DigBit) -> np.ndarray:
    """Signed distance [m] to one placed drill bit; negative inside the hole volume."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    o = np.asarray(origin, dtype=np.float64)
    a = _unit(axis)
    rel = pts - o
    if bit.kind == "sphere":
        return np.linalg.norm(rel, axis=-1) - bit.radius_m
    along = np.sum(rel * a, axis=-1)
    perp = rel - a * along[..., None]
    radial = np.linalg.norm(perp, axis=-1)
    if bit.kind == "capsule":
        clamped = np.clip(along, 0.0, bit.length_m)
        return np.linalg.norm(rel - a * clamped[..., None], axis=-1) - bit.radius_m
    if bit.kind == "cylinder":
        q_radial = radial - bit.radius_m
        q_axial = np.maximum(-along, along - bit.length_m)
        return (np.minimum(np.maximum(q_radial, q_axial), 0.0)
                + np.linalg.norm(np.maximum(np.stack([q_radial, q_axial], axis=-1), 0.0), axis=-1))
    # cone: mouth at origin (radius_m), tip at origin + axis * length_m (tip_radius_m)
    return _sd_round_cone(pts, o, o + a * bit.length_m, bit.radius_m, bit.tip_radius_m)


@dataclass(frozen=True)
class Dig:
    origin: tuple[float, float, float]              # [m] mouth centre
    axis: tuple[float, float, float]                # unit direction of advance
    bit: DigBit
    tool: str = "starter drill"
    tick: int = 0

    def tip(self) -> np.ndarray:
        return np.asarray(self.origin) + _unit(self.axis) * self.bit.length_m

    def bbox(self, pad: float = 0.0):
        o = np.asarray(self.origin, dtype=np.float64)
        extent = max(self.bit.radius_m, self.bit.tip_radius_m) + pad
        lo = np.minimum(o, o + _unit(self.axis) * self.bit.length_m) - extent
        hi = np.maximum(o, o + _unit(self.axis) * self.bit.length_m) + extent
        return tuple(lo), tuple(hi)


@dataclass(frozen=True)
class Structure:
    """A waste-built solid: an axis-aligned box added back into the net field."""
    center: tuple[float, float, float]              # [m]
    half_extents: tuple[float, float, float]        # [m]


@dataclass
class ExcavationState:
    """All digs and structures over one planet field. The net field is derived, never stored."""
    planet: PlanetField
    holes: list[Dig] = field(default_factory=list)
    structures: list[Structure] = field(default_factory=list)

    def hole_union(self, points) -> np.ndarray | None:
        if not self.holes:
            return None
        return np.min(np.stack([bit_sdf(points, d.origin, d.axis, d.bit)
                                for d in self.holes]), axis=0)

    def net_field(self, points) -> np.ndarray:
        """max(planet, -hole_union), then min with structures: the exposed surface."""
        pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        net = self.planet.evaluate(pts)
        holes = self.hole_union(pts)
        if holes is not None:
            net = np.maximum(net, -holes)
        for structure in self.structures:
            q = np.abs(pts - np.asarray(structure.center)) - np.asarray(structure.half_extents)
            box = (np.linalg.norm(np.maximum(q, 0.0), axis=-1)
                   + np.minimum(np.max(q, axis=-1), 0.0))
            net = np.minimum(net, box)
        return net

    def is_void(self, point) -> bool:
        """True when the net field says air/hole at a point (net > 0)."""
        return float(self.net_field([point])[0]) > 0.0

    def newly_exposed_volume(self, dig: Dig, cell_m: float = 0.25) -> float:
        """Voxel displacement [m^3]: centres solid before this dig and inside it now.

        Deterministic grid over the bit's bounding box; no randomness anywhere, so two
        runs from one seed displace exactly the same volume.
        """
        if cell_m <= 0:
            raise ExcavateError("voxel cell size must be positive")
        lo, hi = dig.bbox()
        # voxel centres, not bbox edges: sampling on the boundary would systematically
        # exclude the surface ring and bias every displacement estimate low by O(cell/r)
        axes = [np.arange(lo[a] + cell_m / 2.0, hi[a] - cell_m / 2.0 + 1e-9, cell_m)
                for a in range(3)]
        grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
        if not len(grid):
            return 0.0
        inside_new = bit_sdf(grid, dig.origin, dig.axis, dig.bit) < 0.0
        solid_before = self.planet.evaluate(grid) < 0.0
        prior = self.hole_union(grid)
        if prior is not None:
            solid_before &= prior >= 0.0
        return float(np.count_nonzero(inside_new & solid_before)) * cell_m ** 3

    def add_hole(self, dig: Dig) -> None:
        self.holes.append(dig)


@dataclass(frozen=True)
class ExcavationReceipt:
    dig: Dig
    depth_m: float                                  # [m] tip depth below the planet surface
    volume_m3: float                                # [m^3] newly exposed rock (displacement)
    mass_grams: int                                 # grams moved ground -> store
    draw_minor: int                                 # milli-joules debited
    delivered_minor: int
    waste_minor: int


def excavate(ledger, state: ExcavationState, *, origin, axis, bit: DigBit,
             equipment, power_account: str = "grid", work_account: str = "plant",
             heat_account: str = "heat", ground_account: str = "ground",
             store_account: str = "store", density_kg_m3: float = DEFAULT_DENSITY_KG_M3,
             density_fn=None, cell_m: float = 0.25) -> ExcavationReceipt:
    """One dig against the ledger and the net field. Atomic: cost and displacement are
    computed before anything moves; an unaffordable or unpayable dig leaves both untouched.

    Depth prices the work through xdb_mine's refinement arithmetic (tip depth below the
    surface); mass comes from displaced volume times declared density, in grams -- the Mass
    minor unit -- so geometry and ledger cannot drift apart.
    """
    dig = Dig(origin=tuple(float(v) for v in origin), axis=tuple(float(v) for v in _unit(axis)),
              bit=bit, tool=getattr(equipment, "name", "drill"), tick=ledger.tick)
    depth_m = max(0.0, -float(state.planet.evaluate([dig.tip()])[0]))
    cost = mining_cost(depth_m, equipment)
    volume = state.newly_exposed_volume(dig, cell_m=cell_m)
    # density_fn(depth) lets a stratified planet price mass by the layer the tip reaches
    rho = density_fn(depth_m) if density_fn is not None else density_kg_m3
    mass_grams = int(round(volume * rho * 1000.0))     # [m^3][kg/m^3] -> kg -> g
    if cost.draw_minor > ledger.balance("Energy", power_account):
        raise ExcavateError(f"{equipment.name} needs {cost.draw_minor / MINOR_PER_JOULE:.3f} J "
                            f"at {depth_m:g} m; {power_account} holds "
                            f"{ledger.balance('Energy', power_account) / MINOR_PER_JOULE:.3f} J")
    if mass_grams > ledger.balance("Mass", ground_account):
        raise ExcavateError(f"dig displaces {mass_grams} g but {ground_account!r} holds "
                            f"{ledger.balance('Mass', ground_account)} g")
    ledger.convert("Energy", power_account, work_account, heat_account,
                   equipment.efficiency_bps, minor_amount=cost.draw_minor)
    if mass_grams:
        ledger.transfer("Mass", ground_account, store_account, mass_grams)
    state.add_hole(dig)
    return ExcavationReceipt(dig=dig, depth_m=depth_m, volume_m3=volume,
                             mass_grams=mass_grams, draw_minor=cost.draw_minor,
                             delivered_minor=cost.delivered_minor, waste_minor=cost.waste_minor)


def tunnel(ledger, state: ExcavationState, start, end, bit: DigBit, equipment, **kwargs):
    """Dig a continuous tunnel along a straight path with overlapping placements.

    Each placement is an atomic excavate(); a failed placement stops the tunnel with earlier
    digs standing -- tunnels are sequences of digs, not one all-or-nothing operation.
    Spacing is half the bit length (diameter for spheres) so consecutive holes overlap and
    the union has no pinch points.
    """
    start = np.asarray(start, dtype=np.float64)
    end = np.asarray(end, dtype=np.float64)
    span = float(np.linalg.norm(end - start))
    if span <= 0:
        raise ExcavateError("tunnel endpoints must differ")
    axis = (end - start) / span
    step = max(2.0 * bit.radius_m if bit.kind == "sphere" else bit.length_m, 1e-9) * 0.5
    receipts = []
    distance = 0.0
    while distance < span:
        origin = start + axis * distance
        receipts.append(excavate(ledger, state, origin=origin, axis=tuple(axis),
                                 bit=bit, equipment=equipment, **kwargs))
        distance += step
    return receipts


def build_structure(ledger, state: ExcavationState, center, half_extents, *, mass_grams: int,
                    source: str = "slag", destination: str = "structures",
                    power_account: str = "grid", joules_per_kg: float = STRUCTURE_ENERGY_J_PER_KG):
    """Build a solid from waste mass. Atomic: slag and energy are checked before either moves.

    The structure enters the net field as min(net, box), so it can fill a hole or stand on
    the surface -- waste becomes terrain again, accounted for in both ledgers.
    """
    if mass_grams <= 0:
        raise ExcavateError(f"building with a non-positive mass: {mass_grams} g")
    energy_draw = math.ceil(mass_grams / 1000.0 * joules_per_kg * MINOR_PER_JOULE)
    if mass_grams > ledger.balance("Mass", source):
        raise ExcavateError(f"{source!r} holds {ledger.balance('Mass', source)} g, "
                            f"asked to build with {mass_grams} g")
    if energy_draw > ledger.balance("Energy", power_account):
        raise ExcavateError(f"build needs {energy_draw / MINOR_PER_JOULE:.3f} J; "
                            f"{power_account} holds {ledger.balance('Energy', power_account) / MINOR_PER_JOULE:.3f} J")
    ledger.transfer("Mass", source, destination, mass_grams)
    ledger.transfer("Energy", power_account, "heat", energy_draw)
    state.structures.append(Structure(center=tuple(float(v) for v in center),
                                      half_extents=tuple(float(v) for v in half_extents)))
    return energy_draw


def run_demo_digs():
    """A scripted excavation session: starter shaft, hydraulic tunnel, plasma cone,
    then a waste-built structure over the shaft. Returns (ledger, state, receipts).

    Shared by the `dig` CLI and the preview generator so what is printed and what is
    rendered are the same digs against the same net field.
    """
    import xdb_world as world
    from xdb_mine import HYDRAULIC_DRILL, PLASMA_EXTRACTOR, STARTER_DRILL
    from xdb_tally import Quantity, Tally

    prims = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,)),
             world.Primitive("cylinder", (3.0, -6.0, 0.0), (1.5, 4.0))]
    planet = PlanetField.from_bytes(world.author_asset("ore_body_a", prims).SerializeToString())
    state = ExcavationState(planet)
    ledger = Tally()
    ledger.declare(Quantity("Mass", "kg", 1_000),
                   accounts=("ground", "store", "slag", "structures"))
    ledger.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE),
                   accounts=("grid", "plant", "heat"))
    # planet-scale stock: the sphere holds ~5.8e6 kg at declared density, digs displace tonnes
    ledger.fund("Mass", "ground", 1_000_000.0)
    ledger.fund("Mass", "slag", 5.0)
    ledger.fund("Energy", "grid", 500.0)
    receipts = [excavate(ledger, state, origin=(0.0, -4.0, 0.0), axis=(0.0, -1.0, 0.0),
                         bit=STARTER_BIT, equipment=STARTER_DRILL)]
    receipts.extend(tunnel(ledger, state, start=(-4.0, -12.0, 0.0), end=(4.0, -12.0, 0.0),
                           bit=DigBit("capsule", radius_m=1.0, length_m=2.0),
                           equipment=HYDRAULIC_DRILL))
    receipts.append(excavate(ledger, state, origin=(3.0, -2.0, 0.0), axis=(0.0, -1.0, 0.0),
                             bit=PLASMA_BIT, equipment=PLASMA_EXTRACTOR))
    build_structure(ledger, state, center=(0.0, -5.0, 0.0), half_extents=(1.0, 1.0, 1.0),
                    mass_grams=1_000)
    return ledger, state, receipts


def _self_test() -> int:
    import xdb_world as world
    from xdb_mine import HYDRAULIC_DRILL, STARTER_DRILL
    from xdb_tally import Quantity, Tally

    # native planet: hand-computed distances, then a hole flips the sign inside it only
    prims = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,))]
    asset = world.author_asset("planet_a", prims)
    planet = PlanetField.from_bytes(asset.SerializeToString())
    if planet.encoding != "native":
        print(f"FAIL native asset detected as {planet.encoding}")
        return 1
    if abs(float(planet.evaluate([[3.0, -12.0, 0.0]])[0]) + 5.0) > 1e-12:
        print("FAIL planet SDF wrong inside")
        return 1
    state = ExcavationState(planet)
    dig = Dig(origin=(0.0, -4.0, 0.0), axis=(0.0, -1.0, 0.0), bit=STARTER_BIT)
    if state.is_void((0.0, -5.0, 0.0)) or not state.is_void((0.0, -3.0, 0.0)):
        print("FAIL solid/void classification wrong before any dig")
        return 1
    state.add_hole(dig)
    if not state.is_void((0.0, -5.0, 0.0)) or state.is_void((3.0, -12.0, 0.0)):
        print("FAIL hole did not carve exactly its own volume")
        return 1
    # xc-world encoding: DIFFERENCE cuts with the second operand; SUBTRACT is its mirror
    topo = xs.Topology()
    topo.name = "planet_xcworld"
    topo.nodes.element_types.extend([NODE1, NODE1])
    topo.nodes.element_centers.extend([0.0, -12.0, 0.0, 3.0, -6.0, 0.0])
    params = topo.data.data.add()
    params.name, params.units, params.components = "ShapeParams", "[ ]", 8
    params.values.extend([0.0] * 16)
    params.size_hint.extend([2, 8])
    root = topo.implicit_shape
    root.opcode = DIFFERENCE
    big = root.dependencies.add(); big.opcode = SPHERE2; big.element_index = 0; big.value = 8.0
    small = root.dependencies.add(); small.opcode = SPHERE2; small.element_index = 1; small.value = 2.0
    xc_planet = PlanetField.from_bytes(topo.SerializeToString())
    if xc_planet.encoding != "xc-world":
        print(f"FAIL xc-world asset detected as {xc_planet.encoding}")
        return 1
    if not float(xc_planet.evaluate([[3.0, -6.0, 0.0]])[0]) > 0:
        print("FAIL DIFFERENCE did not cut the small sphere out of the planet")
        return 1
    if not float(xc_planet.evaluate([[0.0, -12.0, 0.0]])[0]) < 0:
        print("FAIL DIFFERENCE removed rock it should keep")
        return 1
    root.opcode = SUBTRACT                       # mirror: now the first operand cuts
    mirrored = PlanetField.from_bytes(topo.SerializeToString())
    # at the big sphere's centre DIFFERENCE keeps rock (solid) but SUBTRACT removes the
    # first operand entirely, so the same point must read void under the mirror operator
    if not float(mirrored.evaluate([[0.0, -12.0, 0.0]])[0]) > 0:
        print("FAIL SUBTRACT asymmetry not honoured (first operand must cut)")
        return 1
    # bit shapes: hand values for cylinder segment and sphere; cone mouth/tip signs
    if abs(float(bit_sdf([[0.0, -5.0, 0.6]], (0.0, -4.0, 0.0), (0.0, -1.0, 0.0), STARTER_BIT)[0]) - 0.1) > 1e-9:
        print("FAIL cylinder bit SDF wrong at radial offset")
        return 1
    if not float(bit_sdf([[0.0, -4.0, 0.0]], (0.0, -4.0, 0.0), (0.0, -1.0, 0.0), PLASMA_BIT)[0]) < 0:
        print("FAIL cone mouth centre is not inside the bit")
        return 1
    if not float(bit_sdf([[0.0, -11.0, 0.0]], (0.0, -4.0, 0.0), (0.0, -1.0, 0.0), PLASMA_BIT)[0]) > 0:
        print("FAIL cone tip overshoots its length")
        return 1
    if abs(PLASMA_BIT.scaled(2.0).radius_m - 3.0) > 1e-12:
        print("FAIL upgraded bit did not expand")
        return 1
    # excavate: mass comes from displacement, totals conserved, refusal moves nothing
    ledger = Tally()
    ledger.declare(Quantity("Mass", "kg", 1_000), accounts=("ground", "store"))
    ledger.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE),
                   accounts=("grid", "plant", "heat"))
    # ground stock is sized to the planet, not to a toy: one dig displaces tonnes
    ledger.fund("Mass", "ground", 10_000.0)
    ledger.fund("Energy", "grid", 50.0)
    fresh = ExcavationState(planet)
    receipt = excavate(ledger, fresh, origin=(0.0, -4.0, 0.0), axis=(0.0, -1.0, 0.0),
                       bit=STARTER_BIT, equipment=STARTER_DRILL)
    if receipt.mass_grams != int(round(receipt.volume_m3 * DEFAULT_DENSITY_KG_M3 * 1000)):
        print(f"FAIL mass is not displacement x density: {receipt}")
        return 1
    if ledger.balance("Mass", "store") != receipt.mass_grams or \
            ledger.total("Mass") != 10_000_000 or ledger.total("Energy") != 50_000:
        print("FAIL excavation changed a conserved total")
        return 1
    snapshot = (dict(ledger.balances), len(fresh.holes))
    try:
        excavate(ledger, fresh, origin=(0.0, -4.0, 0.0), axis=(0.0, -1.0, 0.0),
                 bit=STARTER_BIT, equipment=STARTER_DRILL, power_account="empty")
        print("FAIL an unaffordable dig was allowed")
        return 1
    except ExcavateError:
        pass
    if (dict(ledger.balances), len(fresh.holes)) != snapshot:
        print("FAIL a refused dig still moved value or recorded a hole")
        return 1
    # tunnel: overlapping capsule placements leave no pinch point along the axis
    ledger2 = Tally()
    ledger2.declare(Quantity("Mass", "kg", 1_000), accounts=("ground", "store"))
    ledger2.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE),
                    accounts=("grid", "plant", "heat"))
    ledger2.fund("Mass", "ground", 1_000_000.0)   # planet-scale stock: tunnels displace tonnes each
    ledger2.fund("Energy", "grid", 200.0)
    tunneled = ExcavationState(planet)
    tunnel(ledger2, tunneled, start=(-4.0, -12.0, 0.0), end=(4.0, -12.0, 0.0),
           bit=DigBit("capsule", radius_m=1.0, length_m=2.0), equipment=HYDRAULIC_DRILL)
    for x in (-3.5, -1.0, 0.0, 1.7, 3.9):
        if not tunneled.is_void((x, -12.0, 0.0)):
            print(f"FAIL tunnel pinched shut at x={x}")
            return 1
    # structures: waste mass becomes solid again over a hole, conserved on both ledgers
    ledger3 = Tally()
    ledger3.declare(Quantity("Mass", "kg", 1_000), accounts=("ground", "store", "slag", "structures"))
    ledger3.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE),
                    accounts=("grid", "plant", "heat"))
    ledger3.fund("Mass", "ground", 10_000.0)
    ledger3.fund("Mass", "slag", 5.0)
    ledger3.fund("Energy", "grid", 50.0)
    built = ExcavationState(planet)
    built.add_hole(Dig(origin=(0.0, -4.0, 0.0), axis=(0.0, -1.0, 0.0), bit=STARTER_BIT))
    if not built.is_void((0.0, -5.0, 0.0)):
        print("FAIL setup hole was not void")
        return 1
    build_structure(ledger3, built, center=(0.0, -5.0, 0.0), half_extents=(1.0, 1.0, 1.0),
                    mass_grams=1_000)
    if built.is_void((0.0, -5.0, 0.0)):
        print("FAIL a waste-built structure did not re-solidify its cell")
        return 1
    if ledger3.total("Mass") != 10_005_000 or ledger3.balance("Mass", "structures") != 1_000:
        print("FAIL building changed total mass")
        return 1
    # the shared demo session audits clean and leaves a structure over the shaft
    demo_ledger, demo_state, demo_receipts = run_demo_digs()
    if len(demo_receipts) < 3 or any(f.severity == "error" for f in demo_ledger.audit()):
        print(f"FAIL demo digs did not audit clean: {demo_ledger.audit()}")
        return 1
    if demo_state.is_void((0.0, -5.0, 0.0)) or not demo_state.is_void((2.0, -12.0, 0.0)):
        print("FAIL demo net field wrong: structure should re-solidify the shaft, tunnel stays void")
        return 1
    print("xdb_excavate: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
