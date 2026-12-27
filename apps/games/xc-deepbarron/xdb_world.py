"""World assets: analytic geometry authored and loaded as XCG (Messages.Topology).

One asset per .xcg, encoded the way xc-testbed already encodes a scene map, so a deepbarron asset is
readable by anything else in the deck rather than by this app alone:

    Topology.implicit_shape   Shape tree -- group node opcode 0, one dependency per primitive whose
                              opcode is xcompute-server's element type code (HEX8=45 box,
                              SPHERE2=60 sphere, CYLINDER3=80 cylinder along +Y)
    Topology.data             Record64 channels carrying parameters in metres: prim.<i>.kind [-],
                              prim.<i>.center [m] (3), prim.<i>.size [m] (1-3)

Shape.value is one double, so it cannot hold a centre plus extents; parameters ride in data. Primitive
names are not encoded -- Vector64 holds doubles only and Topology has no per-primitive string slot --
so primitives are selected by kind or order.

The SDF here is the same field the future ray marcher will draw, which is the point: geometry that
exists only in render code drifts from what physics collides with.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "bindings" / "python"))

import spatial_pb2 as xs                                       # noqa: E402  Messages.Topology / Shape

OP_BOX = 45            # HEX8      -> axis-aligned box; size = three half-extents [m]
OP_SPHERE = 60         # SPHERE2   -> sphere;          size = radius [m]
OP_CYLINDER = 80       # CYLINDER3 -> capped cylinder along +Y; size = radius, half-height [m]

KIND_BY_OPCODE = {OP_BOX: "box", OP_SPHERE: "sphere", OP_CYLINDER: "cylinder"}
OPCODE_BY_KIND = {v: k for k, v in KIND_BY_OPCODE.items()}
GROUP_OPCODE = 0       # a group node owns no primitive of its own


class WorldError(Exception):
    """A file that cannot be read as an asset."""


@dataclass(frozen=True)
class Primitive:
    kind: str                                  # "box" | "sphere" | "cylinder"
    center: tuple[float, float, float]         # [m], world space
    size: tuple[float, ...]                    # box 3 half-extents; sphere radius; cylinder r, half-height


def primitive_sdf(points: np.ndarray, prim: Primitive) -> np.ndarray:
    """Signed distance to one primitive: negative inside, zero on the surface, positive outside."""
    d = np.asarray(points, dtype=float) - np.asarray(prim.center, dtype=float)
    if prim.kind == "sphere":
        return np.linalg.norm(d, axis=-1) - float(prim.size[0])
    if prim.kind == "box":
        h = np.asarray(prim.size[:3], dtype=float)
        outside = np.linalg.norm(np.maximum(np.abs(d) - h, 0.0), axis=-1)
        inside = np.minimum(np.max(np.abs(d) - h, axis=-1), 0.0)
        return outside + inside
    if prim.kind == "cylinder":
        radius, half_height = float(prim.size[0]), float(prim.size[1])
        radial = np.linalg.norm(d[..., [0, 2]], axis=-1) - radius      # axis is world +Y
        axial = np.abs(d[..., 1]) - half_height
        # written out rather than as norm(a, b): numpy reads the second argument as `ord`, not a vector
        outside_radial = np.maximum(radial, 0.0)
        outside_axial = np.maximum(axial, 0.0)
        return (np.minimum(np.maximum(radial, axial), 0.0)
                + np.sqrt(outside_radial ** 2 + outside_axial ** 2))
    raise WorldError(f"unknown primitive kind {prim.kind!r}")


def primitive_aabb(prim: Primitive) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Axis-aligned bounds of one primitive as (min, max) in metres.

    Analytic rather than sampled, so a zone partition over these bounds is exact instead of nearly right.
    """
    centre = np.asarray(prim.center, dtype=float)
    if prim.kind == "sphere":
        half = np.full(3, float(prim.size[0]))
    elif prim.kind == "box":
        half = np.asarray(prim.size[:3], dtype=float)
    elif prim.kind == "cylinder":
        radius, half_height = float(prim.size[0]), float(prim.size[1])
        half = np.array([radius, half_height, radius])      # axis is world +Y
    else:
        raise WorldError(f"unknown primitive kind {prim.kind!r}")
    return tuple(centre - half), tuple(centre + half)


def asset_bounds(prims) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    """Bounds enclosing every primitive in an asset; None for an empty asset."""
    boxes = [primitive_aabb(prim) for prim in prims]
    if not boxes:
        return None
    low = np.min(np.array([b[0] for b in boxes]), axis=0)
    high = np.max(np.array([b[1] for b in boxes]), axis=0)
    return tuple(low), tuple(high)


def asset_sdf(points: np.ndarray, prims) -> np.ndarray:
    """Union of the asset's primitives -- the composition xc-testbed's loader also assumes."""
    distances = [primitive_sdf(np.asarray(points, dtype=float), prim) for prim in prims]
    return np.min(np.stack(distances, axis=0), axis=0) if len(distances) else \
        np.zeros(np.shape(np.asarray(points))[:-1])


def author_asset(name: str, prims) -> xs.Topology:
    """Build a Topology for one asset: shape tree plus parameter channels."""
    topology = xs.Topology()
    topology.name = name
    topology.ndim = 3
    topology.tree_control.max_depth = 0               # assets ship unrefined; refinement is a runtime choice
    topology.data.name = f"{name} primitives"

    tree = topology.implicit_shape
    tree.opcode = GROUP_OPCODE
    for index, prim in enumerate(prims):
        node = tree.dependencies.add()
        node.opcode = OPCODE_BY_KIND[prim.kind]
        # every channel says what it is and what indexes it: a consumer should never have to infer
        # association from array length, which proves nothing (HANDOFF Issue C)
        channel(topology.data, f"prim.{index}.kind", [float(node.opcode)], "[ ]",
                comment=f"element type code for primitive {index}; indexed by implicit_shape order")
        channel(topology.data, f"prim.{index}.center", list(prim.center), "[m]",
                comment=f"world-space centre of primitive {index} ({prim.kind}); 3 components [m]")
        channel(topology.data, f"prim.{index}.size", list(prim.size), "[m]",
                comment=(f"{SIZE_MEANING[prim.kind]} for primitive {index}; "
                         f"{len(prim.size)} component(s) [m]"))
    return topology


# what each kind's size components mean, so a channel can say so instead of leaving it to be guessed
SIZE_MEANING = {"box": "half-extents (x,y,z)", "sphere": "radius", "cylinder": "radius, half-height"}


def channel(record, name: str, values, units: str, comment: str = ""):
    """Append one Vector64 to a Record64, declaring components and the size_hint discriminator."""
    vector = record.data.add()
    vector.name = name
    vector.units = units
    vector.components = len(values)
    if comment:
        vector.comment = comment
    vector.values.extend(float(v) for v in values)
    vector.size_hint.extend([1, len(values)])         # consumers need this to tell FP64 from FP32
    return vector


def load_asset(path: str | Path) -> list[Primitive]:
    """Read an asset back into primitives; refuse anything whose opcodes are not understood."""
    return load_asset_from_bytes(Path(path).read_bytes(), str(path))


def load_asset_from_bytes(data: bytes, origin: str) -> list[Primitive]:
    """The parsing half of load_asset, so tests can exercise it without touching the filesystem."""
    topology = xs.Topology()
    try:
        parsed = topology.ParseFromString(data)
    except Exception as error:                    # protobuf raises on corrupt wire format, not False
        raise WorldError(f"{origin}: not a parseable Topology ({error})") from None
    if not parsed:
        raise WorldError(f"{origin}: not a parseable Topology")

    channels = {vector.name: list(vector.values) for vector in topology.data.data}
    prims: list[Primitive] = []
    for index, node in enumerate(topology.implicit_shape.dependencies):
        kind = KIND_BY_OPCODE.get(int(node.opcode))
        if kind is None:
            raise WorldError(f"{origin}: primitive {index} has unknown opcode {node.opcode}")
        centre = channels.get(f"prim.{index}.center")
        size = channels.get(f"prim.{index}.size")
        if centre is None or size is None:
            raise WorldError(f"{origin}: primitive {index} has no parameter channels")
        prims.append(Primitive(kind, tuple(centre), tuple(size)))
    return prims


# Findings for assets this app did not author. Codes follow the house pattern: A1xx is an error that makes
# the file unusable, A2xx a warning where the file still loads but something is undeclared or ambiguous.
ASSET_FINDINGS = {"A101": "error", "A102": "error", "A103": "error",
                  "A104": "warn", "A105": "warn", "A106": "warn", "A204": "warn"}


def severity_of(finding: str) -> str:
    return ASSET_FINDINGS.get(finding.split(" ", 1)[0], "warn")


def validate_asset(data: bytes, origin: str = "asset") -> list[str]:
    """Check a foreign .xcg against what this app can actually use, reporting rather than guessing.

    Written for assets produced elsewhere -- a world generator, another game, an export from the server.
    The rule throughout is HANDOFF Issue C's: directory placement and array length prove nothing about
    association, so anything undeclared comes back as a warning instead of being silently assumed.
    """
    findings: list[str] = []
    topology = xs.Topology()
    try:
        parsed = topology.ParseFromString(data)
    except Exception as error:                    # a truncated or foreign file raises rather than returning False
        return [f"A101 {origin}: not a parseable Topology ({error})"]
    if not parsed:
        return [f"A101 {origin}: empty or unparseable Topology"]

    channels = {vector.name: vector for vector in topology.data.data}
    tree = topology.implicit_shape
    if not tree.dependencies:
        findings.append(f"A204 {origin}: implicit_shape declares no primitives")

    for index, node in enumerate(tree.dependencies):
        kind = KIND_BY_OPCODE.get(int(node.opcode))
        if kind is None:
            findings.append(f"A102 {origin}: primitive {index} has unknown opcode {node.opcode}")
            continue
        centre, size = channels.get(f"prim.{index}.center"), channels.get(f"prim.{index}.size")
        if centre is None or size is None:
            findings.append(
                f"A103 {origin}: primitive {index} ({kind}) has no parameter channel"
                + ("" if centre is not None else " [center missing]")
                + ("" if size is not None else " [size missing]"))
            continue
        for label, vector in (("center", centre), ("size", size)):
            expected = 3 if label == "center" else prim_size_kinds[kind]
            if len(vector.values) != expected:
                findings.append(f"A105 {origin}: prim.{index}.{label} carries "
                                f"{len(vector.values)} values, {kind} needs {expected}")
            if not vector.units:
                findings.append(f"A104 {origin}: prim.{index}.{label} declares no units")
            if not vector.size_hint:
                findings.append(f"A204 {origin}: prim.{index}.{label} has no size_hint, "
                                "so a consumer cannot tell FP64 from FP32")
        declared = channels.get(f"prim.{index}.kind")
        if declared is None or float(declared.values[0]) != float(node.opcode):
            findings.append(f"A106 {origin}: prim.{index}.kind channel disagrees with the opcode")

    for name, vector in channels.items():
        if not vector.comment:
            findings.append(f"A204 {origin}: channel {name!r} does not declare what it is indexed by")
    return findings


# how many size components each primitive kind expects, so a malformed asset is reported not absorbed
prim_size_kinds = {"box": 3, "sphere": 1, "cylinder": 2}


def _self_test() -> int:
    ore = [Primitive("sphere", (0.0, -12.0, 0.0), (8.0,)),          # an ore body below the surface
           Primitive("cylinder", (3.0, -6.0, 0.0), (1.5, 4.0))]     # a shaft standing in it
    asset = author_asset("ore_body_a", ore)

    # round trip must be byte-identical and lossless: geometry is an asset, not a cache
    again = xs.Topology()
    again.ParseFromString(asset.SerializeToString())
    if again.SerializeToString() != asset.SerializeToString():
        print("FAIL authored asset did not serialise deterministically")
        return 1
    restored = load_asset_from_bytes(asset.SerializeToString(), "memory")
    if restored != ore:
        print(f"FAIL primitives changed on the round trip: {restored}")
        return 1

    # hand-computed distances, because a field nobody has checked by hand is just noise
    sphere = ore[0]
    if abs(float(primitive_sdf(np.array([[3.0, -12.0, 0.0]]), sphere)[0]) - (-5.0)) > 1e-12:
        print("FAIL sphere SDF is wrong inside")
        return 1
    # (20,-12,0) sits 20 m from a centre at y=-12, so 20 - radius(8) = 12 m of air
    if abs(float(primitive_sdf(np.array([[20.0, -12.0, 0.0]]), sphere)[0]) - 12.0) > 1e-12:
        print("FAIL sphere SDF is wrong outside")
        return 1
    box = Primitive("box", (0.0, 0.0, 0.0), (1.0, 2.0, 3.0))
    if abs(float(primitive_sdf(np.array([[4.0, 0.0, 0.0]]), box)[0]) - 3.0) > 1e-12:
        print("FAIL box SDF is wrong outside")
        return 1
    cylinder = ore[1]
    if abs(float(primitive_sdf(np.array([[6.0, -6.0, 0.0]]), cylinder)[0]) - 1.5) > 1e-9:
        print("FAIL cylinder SDF is wrong radially")
        return 1

    # the union must be no deeper than its shallowest member
    points = np.array([[3.0, -6.0, 0.0], [50.0, 50.0, 50.0]])
    union = asset_sdf(points, ore)
    if float(union[1]) <= 0:
        print("FAIL a point far from every primitive reported as inside")
        return 1

    # an unknown opcode must be refused rather than guessed at
    broken = xs.Topology()
    broken.implicit_shape.dependencies.add().opcode = 7
    try:
        load_asset_from_bytes(broken.SerializeToString(), "broken.xcg")
        print("FAIL an unknown opcode was accepted")
        return 1
    except WorldError:
        pass

    # an asset on disk must read back identically: files are the interchange, not a cache
    scratch = HERE / "_selftest.xcg"
    try:
        scratch.write_bytes(asset.SerializeToString())
        if load_asset(scratch) != ore:
            print("FAIL an asset did not survive writing to and reading from disk")
            return 1
    finally:
        scratch.unlink(missing_ok=True)

    low, high = asset_bounds(ore)
    if abs(float(low[1]) - (-20.0)) > 1e-12 or abs(float(high[1]) - (-2.0)) > 1e-12:
        print(f"FAIL asset bounds are wrong: {low} .. {high}")
        return 1
    if asset_bounds([]) is not None:
        print("FAIL an empty asset must have no bounds")
        return 1

    # every channel must declare units and a size_hint, or no consumer can trust it
    for vector in asset.data.data:
        if not vector.units or list(vector.size_hint) != [1, len(vector.values)]:
            print(f"FAIL channel {vector.name!r} is undeclared")
            return 1

    # this app holds itself to the standard it enforces: an authored asset must validate clean
    good = validate_asset(asset.SerializeToString(), "good.xcg")
    if good:
        print(f"FAIL our own asset did not validate clean: {good}")
        return 1

    orphan = xs.Topology()
    orphan.implicit_shape.dependencies.add().opcode = OP_SPHERE      # no parameter channels at all
    findings = validate_asset(orphan.SerializeToString(), "orphan.xcg")
    if not any(f.startswith("A103") for f in findings):
        print(f"FAIL a primitive without parameters was accepted: {findings}")
        return 1

    bogus = xs.Topology()
    bogus.implicit_shape.dependencies.add().opcode = 999
    if not any(f.startswith("A102") for f in validate_asset(bogus.SerializeToString(), "bogus.xcg")):
        print("FAIL an unknown opcode was accepted by the validator")
        return 1

    truncated = asset.SerializeToString()[: len(asset.SerializeToString()) // 2]
    if not any(f.startswith("A101") for f in validate_asset(truncated, "truncated.xcg")):
        print("FAIL a truncated file was accepted by the validator")
        return 1

    print("xdb_world: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())