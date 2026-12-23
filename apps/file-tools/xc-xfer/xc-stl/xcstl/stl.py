"""
xcstl.stl -- STL interchange over the open XC-Messages schema.

STL is the most widely read geometry format in engineering and the least
informative: a soup of triangles, each with a normal that may or may not agree
with its own winding, and no statement anywhere about which vertices are the same
point. Everything xc-stl does beyond copying bytes is therefore an *assumption*,
and every assumption is recorded in a fidelity ledger (xctxfer.ledger) so that a
downstream gate can see it.

Two encodings are handled:

    ASCII   "solid <name>" / facet normal .. outer loop / 3 vertex lines
    binary  80-byte header, uint32 triangle count, then 50 bytes per triangle
            (12 B normal + 36 B vertices as float32 + 2 B attribute)

Detection cannot rest on the leading word alone -- a binary file's 80-byte header
is free text and frequently begins with "solid" -- so the byte-count identity
``size == 84 + 50 * count`` is tried first and text parsing is the fallback.

Precision is not symmetric between the two, and that matters:

    ASCII written at %.17g round-trips float64 exactly;
    binary stores float32, so coordinates lose precision on write by construction.

A binary STL is therefore never claimed to be lossless. The ledger says so, and
the tests compare with a tolerance rather than asserting equality.

Direction of travel:

    Topology --cells--> boundary faces --> fan triangles --> STL   (write_stl)
    STL      --weld----> nodes + TRI3 cells                      -> (read_stl)

Boundary extraction lives in xctxfer.surface so that every surface-format sibling
shares one geometry rather than re-deriving it.
"""

from __future__ import annotations

import os
import struct

import numpy as np

import spatial_pb2
import vector_pb2

from xctxfer.core import (XferError, topo_elements, topo_nodes, xc_name)
from xctxfer import surface as S
from xctxfer.ledger import Ledger

TRI3 = S.TRI3                      # element_types.h: linear 3-node triangle
HEADER_BYTES = 80                  # binary STL header is free text
RECORD_BYTES = 50                  # normal(12) + 3 vertices*12 + attribute(2)


# --------------------------------------------------------------------------- #
#  format detection                                                           #
# --------------------------------------------------------------------------- #

def detect(path: str) -> str:
    """Classify an STL file as 'ascii' or 'binary' without trusting its name.

    The byte-count identity is decisive when it holds, because a random ASCII
    file almost never satisfies ``size == 84 + 50 * uint32@80``. When it does not
    hold we fall back to text: a file that parses as facets is ASCII, and one that
    neither is rejected rather than guessed at.
    """
    size = os.path.getsize(path)
    with open(path, "rb") as fin:
        head = fin.read(HEADER_BYTES + 4)
    if len(head) == HEADER_BYTES + 4:
        (count,) = struct.unpack("<I", head[HEADER_BYTES:HEADER_BYTES + 4])
        if size == HEADER_BYTES + 4 + RECORD_BYTES * count and count > 0:
            return "binary"
    # text fallback: look for a facet keyword in the first kilobyte
    with open(path, "rb") as fin:
        probe = fin.read(1024).decode("ascii", errors="replace").lower()
    if "facet" in probe or "solid" in probe:
        return "ascii"
    raise XferError(f"{path}: not recognisable as STL (neither binary layout nor ASCII facets)")


# --------------------------------------------------------------------------- #
#  reader                                                                     #
# --------------------------------------------------------------------------- #

def _read_ascii(path: str) -> tuple[np.ndarray, np.ndarray | None]:
    """Parse an ASCII STL into (triangles [T,3,3] metres-in-local-units, normals)."""
    tris: list[list[list[float]]] = []
    norms: list[list[float]] = []
    current: list[list[float]] = []
    with open(path, "r", errors="replace") as fin:
        for lineno, raw in enumerate(fin, start=1):
            word = raw.strip().split()
            if not word:
                continue
            key = word[0].lower()
            if key == "vertex":
                if len(word) < 4:
                    raise XferError(f"{path}:{lineno}: vertex line needs 3 coordinates")
                try:
                    current.append([float(word[1]), float(word[2]), float(word[3])])
                except ValueError:
                    raise XferError(f"{path}:{lineno}: non-numeric coordinate in vertex line") from None
            elif key == "facet":
                # normals are optional in practice; tolerate their absence
                try:
                    norms.append([float(word[2]), float(word[3]), float(word[4])])
                except (ValueError, IndexError):
                    norms.append([])
                current = []
            elif key == "endfacet":
                if len(current) != 3:
                    raise XferError(f"{path}:{lineno}: facet closed with {len(current)} vertices, need 3")
                tris.append(current)
    if not tris:
        raise XferError(f"{path}: no facets found")
    arr = np.asarray(tris, dtype=np.float64)              # [T,3,3] in local length units [L]
    nrm = np.asarray([n for n in norms if len(n) == 3], dtype=np.float64) if norms else None
    return arr, nrm


def _read_binary(path: str) -> tuple[np.ndarray, np.ndarray]:
    """Parse a binary STL into (triangles float64, normals float64).

    Values arrive as IEEE-754 single precision and are widened here; the precision
    lost is in the file, not in this reader.
    """
    size = os.path.getsize(path)
    with open(path, "rb") as fin:
        blob = fin.read()
    (count,) = struct.unpack("<I", blob[HEADER_BYTES:HEADER_BYTES + 4])
    need = HEADER_BYTES + 4 + RECORD_BYTES * count
    if size != need:
        raise XferError(f"{path}: binary STL declares {count} triangles "
                        f"({need} bytes) but file is {size} bytes")
    view = np.frombuffer(blob, dtype=np.uint8, offset=HEADER_BYTES + 4, count=RECORD_BYTES * count)
    rec = view.reshape(count, RECORD_BYTES)
    # first 12 bytes normal (3 x float32), next 36 vertices (9 x float32), last 2 unused
    normals = np.ascontiguousarray(rec[:, 0:12]).view("<f4").reshape(count, 3).astype(np.float64)
    verts = np.ascontiguousarray(rec[:, 12:48]).view("<f4").reshape(count, 3, 3).astype(np.float64)
    return verts, normals


def weld(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Collapse bit-identical coordinates into unique nodes.

    STL states no node identity, so this is where the mesh's topology is decided.
    Only exactly equal coordinates merge, which is lossless for any tessellator
    that emits shared vertices identically -- the common case, and the one a
    certification path can rely on. Nothing near-coincident is touched: merging by
    guesswork would silently change connectivity, so that is a separate, explicitly
    requested operation (see ``weld_tolerance``).

    Returns (unique_points [N,3], inverse map [T*3] -> node index). Ordering is
    deterministic: np.unique sorts lexicographically by coordinate.
    """
    flat = points.reshape(-1, points.shape[-1])
    unique, inverse = np.unique(flat, axis=0, return_inverse=True)
    return unique, np.asarray(inverse).reshape(-1)


class _UnionFind:
    """Disjoint-set forest with path compression; identity by integer index."""

    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        root = i
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[i] != root:          # compress the whole path
            self.parent[i], i = root, self.parent[i]
        return root

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)   # keep the smaller index as root


def weld_tolerance(points: np.ndarray, tol: float) -> tuple[np.ndarray, np.ndarray]:
    """Merge points closer than ``tol`` [L], returning (unique, inverse).

    This is an inference about intent, not a reading of the file: two vertices that
    differ by less than the tolerance are declared to be one node. It exists because
    meshes assembled from several sources rarely share bit-identical coordinates,
    and without it a stitched surface reads as nonmanifold.

    Implementation: points are bucketed into a uniform grid of cell size ``tol``,
    and each point is unioned with the points in its 27 neighbouring cells that lie
    within ``tol``. Bucketing keeps this near-linear instead of O(N^2). The result
    depends on the grid origin, so it is deterministic for a given input but not
    invariant under translation -- acceptable for welding, and stated here rather
    than discovered later.

    Representative coordinates are cluster means, which keep the welded node as
    close as possible to the source geometry instead of snapping to a bucket corner.
    """
    if tol <= 0.0:
        raise XferError(f"weld tolerance must be positive, got {tol!r}")
    flat = np.asarray(points, dtype=np.float64).reshape(-1, points.shape[-1])
    n = flat.shape[0]

    cell = np.floor(flat / tol).astype(np.int64)             # bucket index per point [cells]
    buckets: dict[tuple[int, ...], list[int]] = {}
    for i in range(n):
        buckets.setdefault(tuple(cell[i]), []).append(i)

    uf = _UnionFind(n)
    offsets = [(dx, dy, dz) for dx in (-1, 0, 1)
               for dy in (-1, 0, 1) for dz in (-1, 0, 1)] if flat.shape[1] == 3 else \
              [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
    for key, members in buckets.items():
        for off in offsets:
            neighbour = tuple(k + o for k, o in zip(key, off))
            others = buckets.get(neighbour)
            if not others:
                continue
            for i in members:
                for j in others:
                    if j <= i:
                        continue
                    if float(np.linalg.norm(flat[i] - flat[j])) <= tol:
                        uf.union(i, j)

    roots = np.array([uf.find(i) for i in range(n)], dtype=np.int64)
    # canonical node index per cluster: smallest member index, so ordering is stable
    order = np.argsort(roots, kind="stable")
    canon_roots, first_at = np.unique(roots[order], return_index=True)
    inverse_of_root = {int(r): k for k, r in enumerate(canon_roots)}
    inverse = np.array([inverse_of_root[int(r)] for r in roots], dtype=np.int64)

    # cluster mean as the representative position [L]
    sums = np.zeros((len(canon_roots), flat.shape[1]))
    counts = np.zeros(len(canon_roots))
    np.add.at(sums, inverse, flat)
    np.add.at(counts, inverse, 1.0)
    unique = sums / counts[:, None]
    return unique, inverse


def read_stl(path: str, name: str | None = None,
             weld_tol: float = 0.0) -> tuple[spatial_pb2.Topology, Ledger]:
    """Read an STL file into a Topology of TRI3 cells plus its fidelity ledger.

    Triangles become cells (not faces), matching xc-xfer's existing readers so
    that vtu/vtk/msh/stl all land in the same schema slot and downstream apps see
    one convention. Region ids are absent from STL by construction: every cell is
    assigned region 0 and the ledger records that as an inference, not a fact.

    ``weld_tol`` > 0 additionally merges vertices closer than that distance [L];
    the default 0 welds only bit-identical coordinates and changes no topology.
    """
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    kind = detect(path)
    led = Ledger("xc-stl", _version())
    led.inputs["file"] = os.path.basename(path)
    led.inputs["encoding"] = kind

    if kind == "binary":
        tris, normals = _read_binary(path)
        led.inferred("precision",
                     "binary STL stores float32; coordinates were widened to float64 on read")
    else:
        tris, normals = _read_ascii(path)
        if normals is None:
            led.inferred("normals", "ASCII file carried no facet normals; none recovered")

    topo = spatial_pb2.Topology()
    topo.name = name or os.path.splitext(os.path.basename(path))[0]
    topo.ndim = 3                                     # STL is a 3D format by definition

    if weld_tol > 0.0:
        unique, inverse = weld_tolerance(tris.reshape(-1, 3), weld_tol)
        led.inferred("weld tolerance",
                     f"vertices within {weld_tol:g} local length units merged; "
                     f"{unique.shape[0]} nodes from {tris.size // 3} corners")
    else:
        unique, inverse = weld(tris)
        led.preserved("nodes", f"{unique.shape[0]} unique node positions welded from "
                               f"{tris.size // 3} triangle corners (exact-coordinate match)")

    # nodes first: cells below reference these indices, so order is not cosmetic
    n_nodes = unique.shape[0]
    topo.nodes.element_centers.extend(unique.reshape(-1).tolist())
    topo.nodes.element_indices.extend(range(n_nodes))

    # each triangle becomes one TRI3 cell, referencing welded node indices
    conn = inverse.reshape(tris.shape[0], 3)
    topo.cells.element_indices.extend(range(tris.shape[0]))
    topo.cells.element_types.extend([TRI3] * tris.shape[0])
    topo.cells.element_ids.extend([0] * tris.shape[0])
    topo.cells.node_indices.extend(conn.reshape(-1).tolist())
    # STL defines no regions at all, so assigning 0 loses nothing: this is absence,
    # not inference, and must not trip the Warning status.
    led.absent("regions", "STL defines no region identity; all cells carry region 0 by convention")

    # facet normals: measured against winding, then reported -- not stored. XC-Messages
    # has no per-facet normal slot, and inventing one would corrupt the schema's meaning.
    if normals is not None and len(normals) == tris.shape[0]:
        agree, bad = _normal_agreement(tris, normals)
        # measured here, reported, then discarded: XC-Messages has no per-facet
        # normal slot, and inventing one would corrupt the schema's meaning. The
        # counts are the useful part -- disagreement is a CAD-exporter defect signal.
        led.absent("facet normals",
                   f"{agree}/{tris.shape[0]} agree with vertex winding, {bad} disagree; "
                   f"not representable in XC-Messages (diagnostic only)")
    return topo, led


def _normal_agreement(tris: np.ndarray, normals: np.ndarray) -> tuple[int, int]:
    """Count facets whose stored normal agrees with the right-hand-rule winding.

    A disagreement is a real defect signal: CAD exporters routinely emit unit or
    zero normals, and renderers that trust them shade inside-out surfaces.
    """
    v0, v1, v2 = tris[:, 0], tris[:, 1], tris[:, 2]
    computed = np.cross(v1 - v0, v2 - v0)               # [L^2], outward by right-hand rule
    norms = np.linalg.norm(computed, axis=1)
    stored = np.linalg.norm(normals, axis=1)
    usable = (norms > 0.0) & (stored > 0.0)
    if not np.any(usable):
        return 0, 0
    dot = np.einsum("ij,ij->i", computed[usable], normals[usable])
    agree = int(np.sum(dot > 0.0))
    bad = int(np.sum(usable)) - agree
    return agree, bad


# --------------------------------------------------------------------------- #
#  writer                                                                     #
# --------------------------------------------------------------------------- #

def _version() -> str:
    from xctxfer import __version__
    return __version__


def surface_triangles(topo: spatial_pb2.Topology):
    """The triangles that bound a Topology, as (cell_index, node_triple).

    Cells are preferred: their boundary is derived by cancelling interior faces.
    When a topology carries only faces -- a shell with no volume -- those faces are
    the surface already and are used directly. Mixing both would double-count the
    shared interface, so cells win and the choice is reported.
    """
    types, ids, conn = topo_elements(topo, "cells")
    if len(conn):
        tris, census = S.solid_triangles(types, conn)
        return [(ci, tri) for ci, _, tri in tris], census, "cells"

    ftypes, fid, fconn = topo_elements(topo, "faces")
    if len(fconn):
        from xctxfer.surface import fan_triangulate
        flat = fan_triangulate([(i, tuple(int(n) for n in c)) for i, c in enumerate(fconn)])
        census = {"triangles": len(flat), "polygons": sum(1 for _, c in zip(range(len(fconn)), fconn) if len(c) != 3)}
        return flat, census, "faces"

    raise XferError("topology carries neither cells nor faces; nothing to write as STL")


def write_stl(path: str, topo: spatial_pb2.Topology, fields=None,
              encoding: str = "ascii", header: str | None = None) -> Ledger:
    """Write a Topology's boundary surface as an STL file.

    ``encoding`` selects 'ascii' (float64-exact at %.17g) or 'binary' (float32,
    the format most CAD tools expect by default). Nodal fields are accepted for
    signature compatibility with xc-xfer's writers and deliberately ignored: an STL
    has nowhere to put them, and dropping them silently would be its own defect.
    """
    if encoding not in ("ascii", "binary"):
        raise XferError(f"unknown STL encoding {encoding!r} (want 'ascii' or 'binary')")
    nodes = topo_nodes(topo)
    if nodes.shape[1] != 3:
        raise XferError(f"STL is a 3D format; topology has ndim={nodes.shape[1]}")

    tris, census, source = surface_triangles(topo)
    led = Ledger("xc-stl", _version())
    led.inputs["file"] = os.path.basename(path)
    led.inputs["encoding"] = encoding
    tri_pts = nodes[list(np.array([t for _, t in tris], dtype=np.int64))]   # [T,3,3] [L]

    if not len(tris):
        raise XferError("boundary extraction produced no triangles; "
                        "the topology may be a point or line set")

    if encoding == "binary":
        _write_binary(path, tri_pts, header)
        led.dropped("precision",
                    "binary STL stores float32; coordinates were rounded on write")
    else:
        _write_ascii(path, tri_pts, header)
        led.preserved("precision", "ASCII written at %.17g; float64 round-trips exactly")

    # Boundary derivation is exact and deterministic -- it is the requested
    # operation, not a guess -- so it is recorded as preserved.
    led.preserved("boundary",
                  f"{census.get('triangles', len(tris))} triangles derived from {source}; "
                  f"interior faces cancelled, boundary kept")
    if census.get("polygons"):
        # STL stores triangles only: the format cannot express a polygon, so this is
        # absence rather than an invented convention.
        led.absent("polygon faces",
                   f"STL stores triangles only; {census['polygons']} polygonal face(s) "
                   f"were fan-split")

    # Region ids are the one thing a solid genuinely carries that STL cannot: if the
    # source had them, losing them is real and must warn.
    _, ids, conn = topo_elements(topo, "cells")
    if len(ids) and len(set(int(i) for i in ids)) > 1:
        led.dropped("region ids",
                    f"source carries {len(set(int(i) for i in ids))} distinct cell regions; "
                    f"STL has no region storage")

    if fields:
        led.dropped("nodal fields",
                    f"{len(fields)} field(s) not written: STL has no field storage")
    return led


def _write_ascii(path: str, tri_pts: np.ndarray, header: str | None) -> None:
    name = header or "xc-stl"
    lines = [f"solid {name}"]
    for t in tri_pts:
        # a zero-area facet has no defined normal; emit the axis-aligned fallback
        n = np.cross(t[1] - t[0], t[2] - t[0])           # [L^2]
        norm = float(np.linalg.norm(n))
        unit = (n / norm).tolist() if norm > 0.0 else [0.0, 0.0, 0.0]
        lines.append(f"  facet normal {_g(unit[0])} {_g(unit[1])} {_g(unit[2])}")
        lines.append("    outer loop")
        for v in t:
            lines.append(f"      vertex {_g(v[0])} {_g(v[1])} {_g(v[2])}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {name}")
    with open(path, "w") as fout:
        fout.write("\n".join(lines) + "\n")


def _write_binary(path: str, tri_pts: np.ndarray, header: str | None) -> None:
    text = (header or "Written by xc-stl (Xplicit Computing) -- XC-Messages interchange")
    blob = bytearray(HEADER_BYTES)
    pad = text.encode("ascii", errors="replace")[:HEADER_BYTES - 1]
    blob[:len(pad)] = pad
    out = bytearray(blob)
    out += struct.pack("<I", len(tri_pts))
    v0, v1, v2 = tri_pts[:, 0], tri_pts[:, 1], tri_pts[:, 2]
    normals = np.cross(v1 - v0, v2 - v0)                 # [L^2] before normalising
    norms = np.linalg.norm(normals, axis=1)
    safe = np.where(norms > 0.0, norms, 1.0)
    unit = normals / safe[:, None]                       # [dimensionless]
    for i in range(len(tri_pts)):
        out += struct.pack("<12f", *unit[i].tolist(), *tri_pts[i].reshape(-1).tolist())
        out += struct.pack("<H", 0)                      # attribute byte count: unused
    with open(path, "wb") as fout:
        fout.write(bytes(out))


def _g(x: float) -> str:
    """Full-precision round-trip formatting (17 significant digits)."""
    return f"{x:.17g}"


# --------------------------------------------------------------------------- #
#  quality report                                                             #
# --------------------------------------------------------------------------- #

def inspect(path: str) -> dict:
    """Census + geometric invariants of an STL file, for the ``check`` command.

    This is where xc-stl earns its place beyond conversion: a triangle soup can be
    read without ever revealing that it is open, inverted, or nonmanifold. The
    numbers here are what tell an engineer whether the file can be trusted as a
    solid at all. Volumes and areas are in the file's local length units cubed and
    squared; ``length_units_of`` resolves those to SI when a physical answer is needed.
    """
    topo, led = read_stl(path)
    nodes = topo_nodes(topo)
    types, ids, conn = topo_elements(topo, "cells")
    tri_pts = np.array([[nodes[a], nodes[b], nodes[c]] for a, b, c in conn])  # [T,3,3] [L]
    inv = S.soup_invariants(tri_pts)
    unit_name, scale = S.length_units_of(topo)
    inv["length_unit"] = unit_name
    if "signed_volume" in inv and inv["signed_volume"] == inv["signed_volume"]:   # not NaN
        inv["signed_volume_m3"] = inv["signed_volume"] * scale ** 3               # [m^3]
        inv["surface_area_m2"] = inv["surface_area"] * scale ** 2                 # [m^2]
    inv["ledger"] = led.as_dict()
    return inv
