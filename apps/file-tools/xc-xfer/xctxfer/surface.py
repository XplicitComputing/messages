"""
xctxfer.surface -- the boundary of a solid, and the invariants that prove it.

Triangle-soup formats (STL, OBJ) carry only *faces*; XC-Messages carries cells
with connectivity from which those faces are derived. This module is the one
place that knows how to go between the two directions, so every surface-format
sibling app inherits identical geometry rather than re-deriving it:

    cells --(cell_faces)--> oriented face loops --(fan)--> triangles

Two ideas do all the work.

*Outward orientation.* Each element type lists its faces as node indices wound
counter-clockwise seen from outside, so a conformal mesh yields each interior
face twice with opposite winding and each boundary face exactly once. The TET4
order is xcompute-server's own ``Element::decomposeTET4`` (0,3,2)(0,2,1)
(1,2,3)(1,3,0); the HEX8 order is VTK's hexahedron face convention, which the
XC node ordering matches one-for-one.

*Unordered identity.* Whether two faces are "the same" must not depend on the
winding a particular exporter happened to choose -- measured server output does
not agree with decomposeTET4 winding (see HANDOFF Issue E). So interior/boundary
classification keys on the *sorted* node tuple, and orientation disagreements are
reported separately instead of being silently folded into the count.

Every quantity below is dimensionally explicit: coordinates arrive in the file's
local length units [L], so areas carry [L^2] and volumes [L^3]. Use
``length_units_of`` to resolve [L] against ``MeshControl.length_units`` and
convert to SI when a physical answer is required.
"""

from __future__ import annotations

import numpy as np

from .core import ElementMapError, xc_name


# --------------------------------------------------------------------------- #
#  element type codes (xcompute-server common/element_types.h)                #
# --------------------------------------------------------------------------- #

NODE1 = 1
LINE2 = 2
TRI3 = 20
QUAD4 = 24
TET4 = 30
PYRAMID5 = 35
PRISM6 = 40
HEX8 = 45

#: names for the extended set. core.XC_ELEMENT_NAMES covers only the linear
#: interchange types, so without this an error message would read "UNKNOWN(35)"
#: instead of naming the element it is complaining about.
NAMES = {NODE1: "NODE1", LINE2: "LINE2", TRI3: "TRI3", QUAD4: "QUAD4",
         TET4: "TET4", PYRAMID5: "PYRAMID5", PRISM6: "PRISM6", HEX8: "HEX8"}


def name(code: int) -> str:
    """Readable element name, preferring the extended set over core's table."""
    code = int(code)
    if code in NAMES:
        return NAMES[code]
    from .core import xc_name          # local import avoids a cycle at module load
    return xc_name(code)


# --------------------------------------------------------------------------- #
#  face tables: node indices wound CCW as seen from outside the element       #
# --------------------------------------------------------------------------- #

#: faces of each supported cell type, in outward winding. A dimension-0 or
#: dimension-1 element bounds nothing, so it contributes no faces at all.
FACE_TABLE: dict[int, list[tuple[int, ...]]] = {
    TRI3:      [(0, 1, 2)],
    QUAD4:     [(0, 1, 2, 3)],
    # Element::decomposeTET4 order -- each triple omits one corner in turn
    TET4:      [(0, 3, 2), (0, 2, 1), (1, 2, 3), (1, 3, 0)],
    # CONFIRMED against xcompute-server. Every entry below matches Element::decompose*
    # at dimensionality 2 exactly -- same node sets *and* same winding, verified by
    # tests/test_element_type_tables.py rather than asserted here:
    #
    #   TET4     decomposeTET4      (0,3,2)(0,2,1)(1,2,3)(1,3,0)
    #   PYRAMID5 decomposePYRAMID5  sides (0,1,4)(1,2,4)(2,3,4)(3,0,4), bottom (0,3,2,1)
    #   PRISM6   decomposePRISM6    tris (0,2,1)(3,4,5), quads (0,1,4,3)(0,3,5,2)(1,2,5,4)
    #   HEX8     decomposeHEX8      six quads
    #
    # The PYRAMID5 and PRISM6 rows are written in a different order from the server's (and
    # the bottom quad as a rotation of it), which is why they look different at a glance:
    # cyclic equivalence is what matters, since a face has no designated starting node.
    #
    # One residual note on VTK output specifically: VTK 9.7 corrected long-standing wedge
    # ordering ("the point ordering in the vtk-examples and the vtk-book was wrong"), so a
    # consumer predating that release may still read wedges inside-out. That is a property
    # of the reader's vintage, not of this table.
    PYRAMID5:  [(3, 2, 1, 0), (1, 4, 0), (2, 4, 1), (3, 4, 2), (0, 4, 3)],
    PRISM6:    [(0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (3, 5, 2, 0)],
    # VTK hexahedron faces; XC HEX8 node order matches it exactly
    HEX8:      [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)],
}

#: node counts, for stride checks against core.XC_NODE_COUNTS
FACE_TABLE_NODES = {TRI3: 3, QUAD4: 4, TET4: 4, PYRAMID5: 5, PRISM6: 6, HEX8: 8}


def faces_of(xc_code: int) -> list[tuple[int, ...]]:
    """Outward-wound face loops of one element type (empty for points/lines)."""
    code = int(xc_code)
    if code in (NODE1, LINE2):
        return []                      # a point or an edge bounds no volume
    try:
        return FACE_TABLE[code]
    except KeyError:
        raise ElementMapError(
            f"element {name(code)} (code {code}) has no face table; "
            f"supported surface extraction set is "
            f"{', '.join(name(c) for c in sorted(FACE_TABLE))}"
        ) from None


# --------------------------------------------------------------------------- #
#  cells -> faces                                                              #
# --------------------------------------------------------------------------- #

def cell_faces(types, conn) -> list[tuple[int, tuple[int, ...]]]:
    """Every face of every cell as (cell_index, outward-wound node tuple).

    Order is deterministic: cells in input order, faces in table order. This is
    the forward direction -- what a solid *is*, expressed as its boundary.
    """
    out: list[tuple[int, tuple[int, ...]]] = []
    for ci, (t, c) in enumerate(zip(types, conn)):
        code = int(t)
        nodes = [int(n) for n in c]
        want = FACE_TABLE_NODES.get(code)
        if want is not None and len(nodes) != want:
            raise ElementMapError(
                f"cell {ci}: {name(code)} declares {want} nodes but connectivity "
                f"carries {len(nodes)}")
        for face in faces_of(code):
            out.append((ci, tuple(nodes[k] for k in face)))
    return out


def boundary_faces(types, conn) -> tuple[list[tuple[int, int, tuple[int, ...]]], dict]:
    """Split a cell set into its boundary and interior faces.

    Returns (boundary, census) where boundary is a list of
    (cell_index, face_ordinal_within_cell, nodes) for every face belonging to
    exactly one cell, and census reports the accounting:

        census["faces"]          total oriented faces emitted
        census["unique"]         distinct unordered node tuples
        census["interior_pairs"] unordered keys seen exactly twice
        census["boundary"]       unordered keys seen exactly once
        census["nonmanifold"]    unordered keys seen more than twice
        census["winding_conflicts"] interior pairs whose two windings agree

    A conformal solid has every face accounted for; nonmanifold keys and winding
    conflicts are defects worth surfacing, not errors to hide.
    """
    oriented = cell_faces(types, conn)
    # key on sorted nodes: identity must not depend on a writer's winding choice
    tally: dict[tuple[int, ...], list[tuple[int, int]]] = {}
    for k, (ci, nodes) in enumerate(oriented):
        tally.setdefault(tuple(sorted(nodes)), []).append((k, ci))

    boundary: list[tuple[int, int, tuple[int, ...]]] = []
    interior_pairs = nonmanifold = winding_conflicts = 0
    for key, owners in tally.items():
        if len(owners) == 1:
            ordinal, ci = owners[0]
            boundary.append((ci, ordinal, oriented[ordinal][1]))
        elif len(owners) == 2:
            interior_pairs += 1
            a, b = oriented[owners[0][0]][1], oriented[owners[1][0]][1]
            # consistent orientation means the shared edge is traversed both ways
            if _directed(a) == _directed(b):
                winding_conflicts += 1
        else:
            nonmanifold += 1

    census = {
        "faces": len(oriented),
        "unique": len(tally),
        "interior_pairs": interior_pairs,
        "boundary": len(boundary),
        "nonmanifold": nonmanifold,
        "winding_conflicts": winding_conflicts,
    }
    return boundary, census


def _directed(nodes: tuple[int, ...]) -> frozenset:
    """The set of directed edges of a loop -- orientation-invariant identity."""
    n = len(nodes)
    return frozenset((nodes[i], nodes[(i + 1) % n]) for i in range(n))


# --------------------------------------------------------------------------- #
#  faces -> triangles                                                          #
# --------------------------------------------------------------------------- #

def fan(nodes) -> list[tuple[int, ...]]:
    """Split one polygonal loop into triangles by a fan from its first node.

    A triangle passes through untouched; an n-gon becomes n-2 triangles sharing
    vertex 0. Fan triangulation is exact for planar convex faces and merely a
    convention for warped ones -- which is why it is recorded, not hidden: a
    reader that needs a different split can re-derive it from the polygons.
    """
    n = len(nodes)
    if n < 3:
        raise ElementMapError(f"face has {n} nodes; need at least 3 to bound an area")
    if n == 3:
        return [tuple(nodes)]
    return [(nodes[0], nodes[k], nodes[k + 1]) for k in range(1, n - 1)]


def fan_triangulate(faces) -> list[tuple[int, tuple[int, ...]]]:
    """Fan-split a list of (cell_index, nodes) loops into triangles."""
    return [(ci, tri) for ci, nodes in faces for tri in fan(nodes)]


def solid_triangles(types, conn):
    """The boundary of a cell set as triangles: (cell_index, face_ordinal, tri).

    This is the whole of "solid to STL": derive faces, keep those bounding
    exactly one cell, fan-split whatever is not already triangular. Each triangle
    stays tied to the face ordinal that produced it -- an n-gon yields several,
    so pairing against a flattened list would silently misattribute regions.
    Region ids travel with the cell index, so a caller that can name regions (OBJ
    groups) need only look up ``types``/``ids`` by cell.

    Returns (triangles, census); census additionally reports "polygons" and
    "triangles", which makes the fan split auditable rather than implicit.
    """
    boundary, census = boundary_faces(types, conn)
    triangles: list[tuple[int, int, tuple[int, ...]]] = []
    n_polygons = 0
    for ci, ordinal, nodes in boundary:
        if len(nodes) == 3:
            triangles.append((ci, ordinal, nodes))
        else:
            n_polygons += 1
            # one face ordinal may yield several triangles; each keeps its origin
            for tri in fan(nodes):
                triangles.append((ci, ordinal, tri))
    census["polygons"] = n_polygons
    census["triangles"] = len(triangles)
    return triangles, census


def boundary_polygons(topo):
    """The surface of a topology as polygonal loops, for formats with no volume concept.

    PLY, STL and OBJ all describe surfaces or points; none can say "inside". So writing one
    from a solid has exactly one honest meaning -- emit the boundary that bounds it -- and
    doing anything else (writing each cell's connectivity as a face) would turn a hexahedron
    into an n-gon and quietly change the geometry.

    Cells are preferred: their interior faces cancel and what remains is the skin. A topology
    carrying only faces is already a surface, so those pass through untouched. Returns
    (loops, census) where each loop is a tuple of node indices.
    """
    from .core import topo_elements

    types, ids, conn = topo_elements(topo, "cells")
    if len(conn):
        tris, census = solid_triangles(types, conn)
        return [tri for _, _, tri in tris], census

    ftypes, fid, fconn = topo_elements(topo, "faces")
    if len(fconn):
        loops = [tuple(int(n) for n in c) for c in fconn]
        census = {"polygons": sum(1 for L in loops if len(L) != 3), "triangles": len(loops)}
        return loops, census

    raise ElementMapError("topology carries neither cells nor faces; nothing to write as a surface")


# --------------------------------------------------------------------------- #
#  length units: local [L] -> SI [m]                                          #
# --------------------------------------------------------------------------- #

#: MeshControl.length_units / GridControl.length_units enum (common/space.h):
#: index -> (name, metres per unit). Dimensionally a pure scale factor.
LENGTH_UNITS = (
    ("m", 1.0), ("cm", 1e-2), ("mm", 1e-3), ("um", 1e-6), ("km", 1e3),
    ("in", 0.0254), ("ft", 0.3048), ("yd", 0.9144), ("mi", 1609.344),
)


def length_units_of(topo) -> tuple[str, float]:
    """Resolve the topology's local length unit to (name, metres per unit).

    MeshControl.length_units is authoritative when set; GridControl is the
    fallback for grid-only topologies. An unset field means proto3 default 0 =
    metres, which is also what an unlabelled interchange file should be read as
    -- but callers must say so rather than assume it silently.
    """
    code = int(getattr(topo.mesh_control, "length_units", 0) or 0)
    if not code and hasattr(topo, "grid_control"):
        code = int(getattr(topo.grid_control, "length_units", 0) or 0)
    if not 0 <= code < len(LENGTH_UNITS):
        raise ElementMapError(f"length_units code {code} is outside the schema enum 0-8")
    return LENGTH_UNITS[code]


# --------------------------------------------------------------------------- #
#  triangle-soup invariants                                                    #
# --------------------------------------------------------------------------- #

def soup_invariants(tri_nodes: np.ndarray) -> dict:
    """Geometric and topological census of a welded triangle soup.

    tri_nodes : (T, 3, ndim) float64 array of triangle vertices [L].

    Everything here is a *diagnostic*: STL and OBJ carry no topology, so these
    numbers are what tell an engineer whether the file they were handed is
    usable at all. Signed volume comes from the divergence theorem and is exact
    for a closed, consistently oriented surface -- [L^3], or [m^3] once scaled by
    (metres per unit)^3. Euler characteristic gives genus for a closed orientable
    surface via chi = 2 - 2g, which catches the handles and voids that make a
    "watertight" mesh still wrong.
    """
    tri = np.asarray(tri_nodes, dtype=np.float64)
    if tri.ndim != 3 or tri.shape[1] != 3:
        raise ElementMapError(f"expected triangle soup of shape (T,3,ndim), got {tri.shape}")
    n_tri = tri.shape[0]

    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    # signed volume by the divergence theorem: V = (1/6) * sum p0 . (p1 x p2)  [L^3]
    if tri.shape[2] == 3:
        cross = np.cross(b - a, c - a)                       # [L^2] parallelogram
        signed_volume = float(np.sum(np.einsum("ij,ij->i", a, cross)) / 6.0)
        areas = 0.5 * np.linalg.norm(cross, axis=1)          # [L^2] per triangle
    else:
        signed_volume = float("nan")                          # undefined outside 3D
        areas = np.zeros(n_tri)

    # degenerate triangles contribute no area and would poison a normal average
    good = areas > 0.0
    out = {
        "triangles": int(n_tri),
        "signed_volume": signed_volume,                       # [L^3]
        "surface_area": float(np.sum(areas)),                 # [L^2]
        "degenerate": int(n_tri - int(good.sum())),
    }

    # topology over welded vertices: chi = V - E + F
    verts = np.unique(tri.reshape(-1, tri.shape[2]), axis=0)
    edges: dict[tuple[int, int], int] = {}
    index = {tuple(v): i for i, v in enumerate(verts)}
    remap = np.array([index[tuple(v)] for v in tri.reshape(-1, tri.shape[2])]).reshape(-1, 3)
    directed: dict[tuple[int, int], int] = {}
    for t in range(remap.shape[0]):
        i0, i1, i2 = remap[t]
        for u, v in ((i0, i1), (i1, i2), (i2, i0)):
            key = (u, v) if u < v else (v, u)
            edges[key] = edges.get(key, 0) + 1
            directed[(u, v)] = directed.get((u, v), 0) + 1

    n_v, n_e, n_f = verts.shape[0], len(edges), int(n_tri)
    counts = np.array(sorted(edges.values()))
    # an edge used once borders the outside; twice is interior; more is nonmanifold
    open_edges = int(np.sum(counts == 1)) if counts.size else 0
    bad_edges = int(np.sum(counts > 2)) if counts.size else 0

    # orientation consistency: each undirected edge should be traversed both ways
    conflicts = 0
    for (u, v), n in directed.items():
        if u < v and directed.get((v, u), 0) != n:
            conflicts += 1

    chi = n_v - n_e + n_f
    # Genus is defined for a *connected* closed orientable surface, where chi = 2 - 2g.
    # A connected one never exceeds chi = 2 (the sphere), so chi > 2 means several disjoint
    # components -- and then genus cannot be recovered from chi alone. Reporting the formula
    # anyway would print a negative "genus" for, say, two separate solids in one file.
    single_component = chi <= 2
    out.update({
        "vertices": int(n_v),
        "edges": int(n_e),
        "euler_characteristic": int(chi),
        "open_edges": open_edges,
        "nonmanifold_edges": bad_edges,
        "watertight": bool(open_edges == 0 and bad_edges == 0 and n_tri > 0),
        "orientation_conflicts": conflicts,
        # genus requires a closed, orientable, single-component surface
        "genus": int((2 - chi) // 2)
                 if (open_edges == 0 and bad_edges == 0 and single_component) else None,
        "multiple_components": not single_component,
    })
    return out
