"""
xcobj.obj -- Wavefront OBJ interchange over the open XC-Messages schema.

OBJ is the one surface format in this ecosystem that can *name* what its geometry
is for. STL is an anonymous soup of triangles; OBJ carries `o`/`g` groups, which is
exactly region identity, and it stores quads as well as triangles. That makes it the
only interchange path on which a CAD round trip can return a mesh whose boundary
conditions are still attached to the right places -- the property xc-stl structurally
cannot offer, because STL has nowhere to put a name.

What is read:

    v  x y z [w]        positions            -> Topology.nodes
    f  v/vt/vn ...      faces (3 or 4 verts) -> TRI3 / QUAD4 cells
    l  v v ...          polylines            -> LINE2 edges
    o / g  name         object or group      -> region ids (by first appearance)
    usemtl name         material assignment  -> recorded, never guessed
    mtllib file.mtl     material library     -> noted, not resolved

What is deliberately not read: `vn` normals and `vt` texture coordinates. Both are
indexed per *vertex corner*, not per node, so they have no home in a schema whose
fields are nodal; forcing them into one would corrupt the meaning of Vector64. They
are reported as absent rather than silently discarded.

Index resolution follows the OBJ specification: positive indices count from 1 over
the whole file, negative indices count back from the most recently defined element.
Faces therefore may reference vertices declared long before them, which is why the
parser keeps running counts instead of assuming a fixed vertex block.

Polygon handling is where fidelity is decided, and the two directions differ:

    OBJ -> XC   a 4-vertex face becomes QUAD4 unchanged (preserved); an n-gon with
                n > 4 must be split, and *which* split is our choice -- recorded as
                an inference, not passed off as a reading.
    XC -> OBJ   TRI3 stays triangular, QUAD4 stays quadrilateral. Nothing is lost.

That asymmetry is the whole argument for this app over pushing quads through STL.
"""

from __future__ import annotations

import json
import os

import numpy as np

import spatial_pb2
import vector_pb2

from xctxfer.core import (XferError, topo_elements, topo_nodes)
from xctxfer import surface as S
from xctxfer.ledger import Ledger

TRI3 = S.TRI3        # element_types.h: linear 3-node triangle
QUAD4 = S.QUAD4      # element_types.h: linear 4-node quad
LINE2 = S.LINE2      # element_types.h: linear 2-node line


# --------------------------------------------------------------------------- #
#  index resolution                                                           #
# --------------------------------------------------------------------------- #

def resolve(token: str, count: int, what: str) -> int:
    """Turn one OBJ index token into a zero-based index.

    ``count`` is how many of that element exist *so far*. Positive tokens are 1-based
    over the whole file; negative ones count back from the end, per spec. Anything
    else -- a bare corner reference like ``f 1//2``, or an out-of-range value -- is
    rejected with the offending token named, because guessing here would silently
    rewire the mesh.
    """
    core = token.split("/")[0]
    if not core:
        raise XferError(f"empty vertex reference in {what} ({token!r})")
    try:
        raw = int(core)
    except ValueError:
        raise XferError(f"non-integer vertex reference {core!r} in {what}") from None
    idx = raw - 1 if raw > 0 else count + raw
    if not (0 <= idx < count):
        raise XferError(f"{what}: index {raw} is out of range ({count} defined)")
    return idx


# --------------------------------------------------------------------------- #
#  reader                                                                     #
# --------------------------------------------------------------------------- #

class _Reader:
    """Accumulates OBJ declarations into a Topology plus its fidelity ledger."""

    def __init__(self, path: str):
        self.path = path
        self.led = Ledger("xc-obj", _version())
        self.topo = spatial_pb2.Topology()
        self.topo.name = os.path.splitext(os.path.basename(path))[0]
        self.topo.ndim = 3

        self.positions: list[list[float]] = []      # v   -> nodes
        self.n_normals = 0                          # vn  (counted, not stored)
        self.n_texcoords = 0                        # vt  (counted, not stored)
        self.region_of_group: dict[str, int] = {}   # group name -> region id
        self.current_region = 0
        # region id -> materials seen on it. A list, not a single name: OBJ lets one
        # object carry several usemtl statements, and collapsing them would invent a
        # simplification the format does not have.
        self.materials: dict[int, list[str]] = {}
        self.mtllib: list[str] = []

        # pending element buffers, flushed when the group changes or at EOF
        self._faces: list[tuple[list[int], int]] = []     # (node indices, region)
        self._lines: list[tuple[list[int], int]] = []
        self._pending_material: str | None = None

    # -- declaration handlers ---------------------------------------------- #

    def vertex(self, words: list[str]) -> None:
        if len(words) < 4:
            raise XferError(f"{self.path}: 'v' needs x y z")
        try:
            self.positions.append([float(words[1]), float(words[2]), float(words[3])])
        except ValueError:
            raise XferError(f"{self.path}: non-numeric position in 'v {words[1]}'") from None

    def normal(self, words: list[str]) -> None:
        self.n_normals += 1              # counted for the ledger; no schema home

    def texcoord(self, words: list[str]) -> None:
        self.n_texcoords += 1

    def group(self, words: list[str], kind: str) -> None:
        """Start a new region. `o` and `g` both name geometry; first use wins."""
        self._flush()
        if not words:
            # a bare 'o'/'g' closes the current group rather than naming one
            self.current_region = 0
            return
        for name in words[1:]:
            if name not in self.region_of_group:
                # region ids are ordinals of first appearance, so they are stable
                # across runs and recoverable from the geometry alone
                self.region_of_group[name] = len(self.region_of_group)
        # an object line resets to its first name; a group line may list several,
        # in which case the last one owns what follows (OBJ convention)
        self.current_region = self.region_of_group.get(words[-1], 0)

    def usemtl(self, words: list[str]) -> None:
        self._pending_material = words[1] if len(words) > 1 else ""

    def handle_mtllib(self, words: list[str]) -> None:
        # the library is *named*, not read: materials have no schema home, and
        # resolving .mtl files would mean inventing paths we cannot verify.
        self.mtllib.extend(words[1:])

    def face(self, words: list[str]) -> None:
        n = len(self.positions)
        nodes = [resolve(t, n, "face") for t in words[1:]]
        if len(nodes) < 3:
            raise XferError(f"{self.path}: face has {len(nodes)} vertices; need at least 3")
        # the material in force *now* belongs to this element, not to whichever group
        # happens to open next -- usemtl persists until changed, per spec
        self._faces.append((nodes, self.current_region, self._pending_material))

    def line(self, words: list[str]) -> None:
        n = len(self.positions)
        nodes = [resolve(t, n, "line") for t in words[1:]]
        if len(nodes) < 2:
            raise XferError(f"{self.path}: line has {len(nodes)} vertices; need at least 2")
        self._lines.append((nodes, self.current_region, self._pending_material))

    # -- emission ----------------------------------------------------------- #

    def _note_material(self, rid: int, material: str | None) -> None:
        if not material:
            return
        seen = self.materials.setdefault(rid, [])
        if material not in seen:
            seen.append(material)

    def _flush(self) -> None:
        """Write buffered faces/edges into the topology under their region ids."""
        for nodes, rid, material in self._faces:
            self._note_material(rid, material)
            code = {3: TRI3, 4: QUAD4}.get(len(nodes))
            if code is None:
                # XC has no general polygon type, so the split is our decision.
                # Fan from the first vertex; recorded as an inference because a
                # different diagonal would be equally defensible.
                for tri in S.fan(tuple(nodes)):
                    self._add_cell(TRI3, tri, rid)
                self.n_polygons += 1
            else:
                self._add_cell(code, nodes, rid)

        for nodes, rid, material in self._lines:
            # a polyline becomes consecutive LINE2 segments; each keeps its region
            self._note_material(rid, material)
            for a, b in zip(nodes[:-1], nodes[1:]):
                self._add_edge(LINE2, [a, b], rid)

        self._faces.clear()
        self._lines.clear()

    def _add_cell(self, code: int, nodes, rid: int) -> None:
        c = self.topo.cells
        c.element_indices.append(len(c.element_indices))
        c.element_types.append(code)
        c.element_ids.append(int(rid))
        c.node_indices.extend(int(n) for n in nodes)

    def _add_edge(self, code: int, nodes, rid: int) -> None:
        e = self.topo.edges
        e.element_indices.append(len(e.element_indices))
        e.element_types.append(code)
        e.element_ids.append(int(rid))
        e.node_indices.extend(int(n) for n in nodes)

    # -- driver ------------------------------------------------------------- #

    def run(self) -> tuple[spatial_pb2.Topology, Ledger]:
        self.n_polygons = 0
        with open(self.path, "r", errors="replace") as fin:
            for lineno, raw in enumerate(fin, start=1):
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                words = line.split()
                key = words[0]
                try:
                    if key == "v":       self.vertex(words)
                    elif key == "vn":    self.normal(words)
                    elif key == "vt":    self.texcoord(words)
                    elif key in ("o", "g"): self.group(words, key)
                    elif key == "usemtl":   self.usemtl(words)
                    elif key == "mtllib":   self.handle_mtllib(words)
                    elif key == "f":     self.face(words)
                    elif key == "l":     self.line(words)
                    # s (smoothing), p (rational params), and comments carry no
                    # geometry XC can hold; ignoring them loses nothing.
                except XferError as e:
                    raise XferError(f"{self.path}:{lineno}: {e}") from None
        self._flush()

        if not self.positions:
            raise XferError(f"{self.path}: no vertices declared")

        pts = np.asarray(self.positions, dtype=np.float64)      # [N,3] in local units [L]
        self.topo.nodes.element_centers.extend(pts.reshape(-1).tolist())
        self.topo.nodes.element_indices.extend(range(len(pts)))

        self.led.inputs["file"] = os.path.basename(self.path)
        # Region *names* have no home in the schema -- element_ids are integers -- so
        # they ride along in the ledger envelope, which serialises and round-trips.
        if self.region_of_group:
            self.led.inputs["region_names"] = dict(
                sorted(self.region_of_group.items(), key=lambda kv: kv[1]))
        if self.materials:
            self.led.inputs["materials"] = {str(k): list(v)
                                            for k, v in sorted(self.materials.items())}
        self.led.preserved("nodes", f"{len(pts)} vertex positions read from 'v' records")

        n_cells = len(self.topo.cells.element_indices)
        n_edges = len(self.topo.edges.element_indices)
        if n_cells:
            types, _, _ = topo_elements(self.topo, "cells")
            kinds = ", ".join(f"{n} {S.name(int(t))}" for t, n in
                              zip(*[list(x) for x in np.unique(types, return_counts=True)]))
            self.led.preserved("faces", f"{n_cells} cell(s): {kinds}")
        if n_edges:
            self.led.preserved("edges", f"{n_edges} LINE2 segment(s) from 'l' records")

        if len(self.region_of_group) > 1:
            self.led.preserved("regions",
                               f"{len(self.region_of_group)} named group(s) mapped to region ids "
                               + ", ".join(f"{k}={v}" for k, v in sorted(
                                   self.region_of_group.items(), key=lambda kv: kv[1])))
        elif len(self.region_of_group) == 1:
            self.led.absent("regions", "a single unnamed group; all elements carry region 0")

        if self.n_polygons:
            self.led.inferred("polygon split",
                              f"{self.n_polygons} face(s) had more than 4 vertices and were "
                              f"fan-split into triangles (XC has no general polygon type)")
        if self.n_normals or self.n_texcoords:
            self.led.absent("corner attributes",
                            f"{self.n_normals} normal(s) and {self.n_texcoords} texture coordinate(s) "
                            f"are indexed per vertex corner; XC fields are nodal, so they have no home")
        if self.mtllib:
            self.led.absent("material library",
                            f"mtllib {', '.join(self.mtllib)} not resolved; materials are names only")
        return self.topo, self.led


def read_obj(path: str) -> tuple[spatial_pb2.Topology, Ledger]:
    """Read an OBJ file into a Topology (cells + edges) plus its fidelity ledger."""
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    return _Reader(path).run()


# --------------------------------------------------------------------------- #
#  writer                                                                     #
# --------------------------------------------------------------------------- #

def write_obj(path: str, topo: spatial_pb2.Topology, fields=None,
              region_names_map: dict[int, str] | None = None,
              boundary: bool = False) -> Ledger:
    """Write a Topology as OBJ, grouping elements by region id.

    This is the direction that earns the app its keep: TRI3 and QUAD4 are written
    back as triangles and quadrilaterals rather than being flattened, and each
    region becomes a named `o` block so identity survives the trip out and back.

    With ``boundary=True`` a solid's *surface* is written instead of its volume:
    interior faces cancel and the boundary keeps each face's originating cell region.
    That is an explicit request rather than a default, because it changes what the
    file means -- and silently substituting one for the other would be worse than
    refusing. Without it, volume elements are rejected with a message that names the
    flag, since OBJ has no way to say "inside".

    Nodal fields are accepted for signature compatibility with xc-xfer's writers and
    reported as dropped -- OBJ has no field storage, and pretending otherwise would
    be its own defect.
    """
    nodes = topo_nodes(topo)
    if nodes.shape[1] not in (2, 3):
        raise XferError(f"OBJ needs 2- or 3-component positions; topology has ndim={nodes.shape[1]}")

    led = Ledger("xc-obj", _version())
    led.inputs["file"] = os.path.basename(path)
    if boundary:
        topo, census = _as_boundary(topo, led)

    names = region_names_map or {}
    lines: list[str] = [f"# written by xc-obj (Xplicit Computing) -- XC-Messages interchange"]
    for row in nodes:                                  # 1-based in the file format
        lines.append("v " + " ".join(_g(v) for v in row))

    def emit(slot: str, prefix: str) -> int:
        types, ids, conn = topo_elements(topo, slot)
        if not len(conn):
            return 0
        # group by region id, preserving first-appearance order for determinism
        order: list[int] = []
        buckets: dict[int, list[tuple[int, np.ndarray]]] = {}
        for t, rid, c in zip(types, ids, conn):
            r = int(rid)
            if r not in buckets:
                buckets[r] = []
                order.append(r)
            buckets[r].append((int(t), c))
        n = 0
        for rid in order:
            label = names.get(rid, f"region_{rid}")
            lines.append(f"o {label}")
            for code, c in buckets[rid]:
                # OBJ indices are 1-based; connectivity is zero-based
                face = " ".join(str(int(k) + 1) for k in c)
                if code == TRI3 and prefix == "f":
                    lines.append(f"f {face}")
                    n += 1
                elif code == QUAD4 and prefix == "f":
                    lines.append(f"f {face}")
                    n += 1
                elif code == LINE2:
                    lines.append("l " + face)
                    n += 1
                else:
                    hint = (" pass boundary=True to write the solid's surface instead"
                            if code in S.FACE_TABLE else "")
                    raise XferError(
                        f"{S.name(code)} cannot be written to OBJ; it holds TRI3, QUAD4 and "
                        f"LINE2 only{hint}")
        return n

    n_faces = emit("cells", "f")
    n_edges = emit("edges", "l")
    if not n_faces and not n_edges:
        raise XferError("topology carries neither cells nor edges; nothing to write as OBJ")

    with open(path, "w") as fout:
        fout.write("\n".join(lines) + "\n")

    led.preserved("nodes", f"{len(nodes)} vertex positions written as 'v' records")
    if n_faces:
        led.preserved("faces", f"{n_faces} face(s) written preserving TRI3/QUAD4 shape")
    if n_edges:
        led.preserved("edges", f"{n_edges} LINE2 segment(s) written as 'l' polylines")
    if len(set(int(i) for i in topo.cells.element_ids)) > 1 or \
       len(set(int(i) for i in topo.edges.element_ids)) > 1:
        led.preserved("regions", "elements grouped into named 'o' blocks by region id")
    else:
        led.absent("regions", "source carries a single region; one unnamed group written")
    if fields:
        led.dropped("nodal fields", f"{len(fields)} field(s) not written: OBJ has no field storage")
    return led


def _as_boundary(topo: spatial_pb2.Topology, led: Ledger):
    """Replace a solid with the surface that bounds it, preserving region ids.

    Returns (surface_topology, census). Each boundary face keeps the region of the
    cell that produced it, which is precisely the information OBJ can carry and STL
    cannot -- so this path is what makes a CAD round trip return to its boundaries.
    """
    types, ids, conn = topo_elements(topo, "cells")
    if not len(conn):
        raise XferError("boundary=True but the topology carries no cells")

    tris, census = S.solid_triangles(types, conn)
    out = spatial_pb2.Topology()
    out.name = topo.name
    out.ndim = topo.ndim or 3
    out.nodes.CopyFrom(topo.nodes)                 # positions are unchanged

    for ci, _ordinal, tri in tris:
        c = out.cells
        c.element_indices.append(len(c.element_indices))
        c.element_types.append(TRI3)
        c.element_ids.append(int(ids[ci]))         # region travels with the cell
        c.node_indices.extend(int(n) for n in tri)

    led.inferred("boundary extraction",
                 f"{len(tris)} triangles bound {len(conn)} cell(s); interior faces cancelled")
    if census.get("polygons"):
        led.absent("polygon faces",
                   f"OBJ stores polygons, but a fan-split boundary yields triangles; "
                   f"{census['polygons']} polygonal face(s) were split")
    return out, census


def _g(x: float) -> str:
    """Full-precision round-trip formatting (17 significant digits)."""
    return f"{x:.17g}"


def _version() -> str:
    from xctxfer import __version__
    return __version__
