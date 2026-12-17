"""xc-testbed scene maps: environment geometry authored and loaded as XCG (Messages.Topology).

Every preview scenario's map is a real .xcg file, not a hardcoded dict in the renderer. That matters for
the same reason the artifact split does -- one source of truth. A shape that exists only inside render
code can drift from what physics collides with; a shape in an XCG can be loaded by both, inspected by any
XC tool, and hashed for provenance like any other asset.

Encoding uses slots the schema already provides:

    Topology.implicit_shape  Shape tree -- opcode per primitive, matching the element type codes the
                              renderer already ray-marches (HEX8=45 box, SPHERE2=60 sphere, CYLINDER3=80)
    Topology.data            Record64 of named Vector64 channels carrying the parameters in metres:
                              prim.<i>.kind [-], prim.<i>.center [m] (3), prim.<i>.size [m] (1-3)

Shape.value is a single double, which cannot hold a centre plus extents, so parameters ride in data --
the same approach used for environment zone bounds. Units are SI throughout and every channel says so.

One thing deliberately NOT encoded: `Primitive.name`. Vector64 holds doubles only and Topology has no
per-primitive string slot, so a label would be silently dropped on write. Names are an authoring-time
convenience; select loaded primitives structurally (by kind or order), never by name.

Cylinder convention: axis along world +Y (a pillar or bollard standing on the ground). Wheels are NOT
scene primitives -- they belong to the vehicle artifact and carry their own lateral spin axis.
"""
from __future__ import annotations
import os
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
import xctb_bindings              # noqa: E402  puts canonical bindings on sys.path
xctb_bindings.runtime_version()

import spatial_pb2 as xs          # noqa: E402  Messages.Topology / Shape
                                        # vector_pb2 (Record64/Vector64) is reached through Topology.data

# Element type codes from xcompute-server common/element_types.h -- the same codes web/index.html's
# ray marcher already understands, so a scene file can drive both paths without translation.
OP_BOX      = 45                  # HEX8   -> axis-aligned box, size = three half-extents [m]
OP_SPHERE   = 60                  # SPHERE2-> sphere,        size = radius [m]
OP_CYLINDER = 80                  # CYLINDER3 -> capped cylinder along +Y, size = radius, half-height [m]

KIND_BY_OPCODE = {OP_BOX: "box", OP_SPHERE: "sphere", OP_CYLINDER: "cylinder"}
OPCODE_BY_KIND  = {v: k for k, v in KIND_BY_OPCODE.items()}


class SceneError(Exception):
    """Raised when a file cannot be read as a scene map."""


@dataclass
class Primitive:
    """One analytic shape in a scene map. All lengths metres; centre is world-space."""
    kind: str                     # "box" | "sphere" | "cylinder"
    center: tuple                 # [m]
    size: tuple                   # [m] box: half-extents (3); sphere: radius (1); cylinder: r, half-height (2)
    name: str = ""                # optional label


# --------------------------------------------------------------------------- #
#  SDF evaluation -- shared by renderer and any physics that collides with them #
# --------------------------------------------------------------------------- #
def primitive_sdf(p: "np.ndarray", prim: Primitive) -> "np.ndarray":
    """Signed distance [m] from points p to one primitive. Negative inside."""
    import numpy as np
    q = p - np.asarray(prim.center, dtype=float)              # [m] offset from centre
    if prim.kind == "sphere":
        return np.linalg.norm(q, axis=-1) - float(prim.size[0])            # [m]
    if prim.kind == "cylinder":
        r, hh = float(prim.size[0]), float(prim.size[1])       # [m] radius, half-height (axis +Y)
        radial = np.linalg.norm(q[..., [0, 2]], axis=-1) - r                # [m] outside the wall
        axial  = np.abs(q[..., 1]) - hh                                    # [m] beyond a cap
        return (np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2)
                + np.minimum(np.maximum(radial, axial), 0.0))               # [m]
    if prim.kind == "box":                                       # axis-aligned box
        h = np.asarray(prim.size[:3], dtype=float)              # [m] half-extents
        aq = np.abs(q) - h[None, :]
        return (np.linalg.norm(np.maximum(aq, 0.0), axis=-1)
                + np.minimum(np.max(aq, axis=-1), 0.0))         # [m]
    raise SceneError(f"unknown primitive kind '{prim.kind}'")


def scene_sdf(p: "np.ndarray", prims: Sequence[Primitive]) -> "np.ndarray":
    """Signed distance to the nearest primitive; +inf for an empty scene."""
    import numpy as np
    if not prims:
        return np.full(np.shape(p)[:-1], np.inf)
    d = None
    for prim in prims:
        di = primitive_sdf(p, prim)
        d = di if d is None else np.minimum(d, di)
    return d


# --------------------------------------------------------------------------- #
#  authoring / loading                                                        #
# --------------------------------------------------------------------------- #
def author_scene(name: str, prims: Sequence[Primitive]) -> xs.Topology:
    """Write scene primitives into a Messages.Topology -- an .xcg map file."""
    topo = xs.Topology()
    topo.name = name                        # identity lives here, as in every XC asset
    topo.ndim = 3                           # [-] metres throughout

    tree = topo.implicit_shape              # Shape root; children carry one primitive each
    tree.opcode = 0                         # [-] group node: no single primitive of its own
    rec = topo.data                         # parameters in SI channels
    rec.length_units = 0                    # enum 0 == metres (common/space.h)

    for i, prim in enumerate(prims):
        if prim.kind not in OPCODE_BY_KIND:
            raise SceneError(f"primitive {i}: unknown kind '{prim.kind}'")
        node = tree.dependencies.add()      # [-] one child per primitive
        node.opcode = OPCODE_BY_KIND[prim.kind]
        node.element_index = i

        def channel(suffix, values, units):
            ch = rec.data.add()
            ch.name = f"prim.{i}.{suffix}"
            ch.units = units
            ch.components = len(values)
            ch.values.extend(float(v) for v in values)

        channel("kind",   [OPCODE_BY_KIND[prim.kind]], "-")                 # [-] opcode
        channel("center", list(prim.center), "m")                           # [m]
        channel("size",   list(prim.size), "m")                             # [m]

    return topo


def load_scene(path: str) -> List[Primitive]:
    """Read a scene map back, raising SceneError if it is not an .xcg carrying primitives."""
    with open(path, "rb") as fh:
        data = fh.read()
    topo = xs.Topology()
    try:
        consumed = topo.ParseFromString(data)
    except Exception as exc:                                   # noqa: BLE001  malformed wire data
        raise SceneError(f"{os.path.basename(path)} is not a parseable Messages.Topology: {exc}")
    if consumed != len(data):
        raise SceneError(f"{os.path.basename(path)} does not fully parse as a Messages.Topology")

    kinds, centres, sizes = {}, {}, {}
    for ch in topo.data.data:
        parts = ch.name.split(".")
        if len(parts) != 3 or parts[0] != "prim" or not len(ch.values):
            continue
        try:
            idx = int(parts[1])
        except ValueError:
            continue
        {"kind": kinds, "center": centres, "size": sizes}[parts[2]][idx] = list(ch.values)

    prims: List[Primitive] = []
    for i in sorted(kinds):
        opcode = int(kinds[i][0])
        kind = KIND_BY_OPCODE.get(opcode)
        if kind is None:
            raise SceneError(f"{os.path.basename(path)}: primitive {i} has unknown opcode {opcode}")
        if i not in centres or len(centres[i]) < 3 or i not in sizes:
            raise SceneError(f"{os.path.basename(path)}: primitive {i} is missing centre/size channels")
        prims.append(Primitive(kind=kind, center=tuple(centres[i][:3]), size=tuple(sizes[i])))
    return prims


def write_scene(prims: Sequence[Primitive], path: str, name: Optional[str] = None) -> str:
    """Author and write a scene map; returns the path written."""
    topo = author_scene(name or os.path.splitext(os.path.basename(path))[0], prims)
    with open(path, "wb") as fh:
        fh.write(topo.SerializeToString())
    return path


# --------------------------------------------------------------------------- #
#  self-checks                                                                #
# --------------------------------------------------------------------------- #
def _check_roundtrip_preserves_geometry() -> bool:
    """Author -> write -> load must reproduce every primitive exactly (bytes are the contract)."""
    import tempfile
    prims = [Primitive("box",     (1.0, 2.0, -3.0), (0.5, 2.4, 3.0), "wall"),      # [m] half-extents
             Primitive("sphere",  (0.0, 0.5,  0.0), (0.5,),          "ball"),      # [m] radius
             Primitive("cylinder",(2.0, 1.0,  2.0), (0.3, 1.0),      "pillar")]    # [m] r, half-height
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "map.xcg")
        write_scene(prims, path)
        back = load_scene(path)

    if len(back) != len(prims):
        return False
    for a, b in zip(prims, back):
        if a.kind != b.kind or tuple(a.center) != tuple(b.center) or tuple(a.size) != tuple(b.size):
            return False
    return True


def _check_sdf_matches_hand_computed_values() -> bool:
    """Distances must equal values computed by hand, not merely be self-consistent."""
    import numpy as np
    box = Primitive("box", (0.0, 0.0, 0.0), (1.0, 1.0, 1.0))            # [m] half-extents
    sph = Primitive("sphere", (0.0, 0.0, 0.0), (2.0,))                  # [m] radius
    cyl = Primitive("cylinder", (0.0, 0.0, 0.0), (1.0, 2.0))            # [m] r=1, half-height=2

    cases = [
        (box, (3.0, 0.0, 0.0), 2.0),          # [m] 1 m beyond the +x face: 3 - 1
        (box, (0.5, 0.5, 0.5), -0.5),         # [m] corner region inside: negative
        (sph, (0.0, 0.0, 5.0), 3.0),          # [m] radius 2 -> 5 - 2
        (cyl, (0.0, 5.0, 0.0), 3.0),          # [m] above the top cap: 5 - 2
        (cyl, (4.0, 0.0, 0.0), 3.0),          # [m] outside the wall radially: 4 - 1
    ]
    for prim, point, expected in cases:
        got = float(primitive_sdf(np.array([point], dtype=float), prim)[0])     # [m]
        if abs(got - expected) > 1e-12:
            return False

    # the union must be the minimum over primitives, and an empty scene infinitely far away
    p = np.array([[3.0, 0.0, 0.0]])                                           # [m]
    if abs(float(scene_sdf(p, [box, sph])[0]) - min(2.0, 1.0)) > 1e-12:       # [m] sphere is nearer
        return False
    return bool(np.isinf(scene_sdf(p, [])))


def _check_scene_file_is_rejectable_and_deterministic() -> bool:
    """A non-map file must be refused, and identical scenes must serialise identically."""
    import tempfile
    a = author_scene("dup", [Primitive("sphere", (0.0, 1.0, 0.0), (1.0,))])   # [m]
    b = author_scene("dup", [Primitive("sphere", (0.0, 1.0, 0.0), (1.0,))])
    if a.SerializeToString() != b.SerializeToString():
        return False                                       # provenance hashing depends on this

    with tempfile.TemporaryDirectory() as tmp:
        good = os.path.join(tmp, "map.xcg")
        write_scene([Primitive("sphere", (0.0, 1.0, 0.0), (1.0,))], good)      # [m]
        try:
            load_scene(os.path.join(_HERE, "xctb_physics.py"))                 # a .py is not a map
            return False
        except SceneError:
            pass
        junk = os.path.join(tmp, "junk.xcg")
        with open(junk, "wb") as fh:
            fh.write(b"\x00\x01\x02not-a-topology")
        try:
            load_scene(junk)
            return False
        except SceneError:
            pass
    return True


def _check_opcode_matches_renderer_codes() -> bool:
    """Opcodes must be the element type codes the ray marcher already uses -- not invented ones."""
    if (OP_BOX, OP_SPHERE, OP_CYLINDER) != (45, 60, 80):
        return False
    topo = author_scene("codes", [Primitive(k, (0.0, 0.0, 0.0), (1.0,) * n) for k, n in
                                  (("box", 3), ("sphere", 1), ("cylinder", 2))])
    ops = sorted(int(d.opcode) for d in topo.implicit_shape.dependencies)
    return ops == [OP_BOX, OP_SPHERE, OP_CYLINDER]


if __name__ == "__main__":
    checks = (("scene round trip preserves geometry exactly",     _check_roundtrip_preserves_geometry),
              ("SDF matches hand-computed distances",             _check_sdf_matches_hand_computed_values),
              ("non-map files refused; serialisation deterministic", _check_scene_file_is_rejectable_and_deterministic),
              ("opcodes are the renderer's element type codes",   _check_opcode_matches_renderer_codes))
    failed = 0
    for name, fn in checks:
        ok = fn()
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        failed += not ok
    print("xc-testbed scene: " + ("ALL CHECKS PASSED" if not failed else f"{failed} FAILED"))
    raise SystemExit(1 if failed else 0)
