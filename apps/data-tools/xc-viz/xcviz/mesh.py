"""
xclab.mesh -- load XC-Messages Topology (*.xcg) into an analysis-ready Mesh.

Element type codes follow xcompute-server's common/element_types.h (the same
convention referenced by spatial.proto, field 'Elements.element_types').
Only the linear finite-element types are supported by the analysis machinery;
all other codes are recognized by name and reported clearly when encountered.

Spatial-physical consistency policy
-----------------------------------
* node coordinates are retained in the file's *local* length units;
* all derived geometry (areas, volumes, gradients, fluxes) is computed in
  SI meters via the length_units enumeration (0-8: m, cm, mm, um, km, in,
  ft, yd, mi), so global physical quantities stay in SI while geometric
  local units remain user-defined at runtime.

Length-unit resolution order (first hit wins):
  1. explicit argument to load_topology() / --length-units on the CLI;
  2. mesh_control.length_units or grid_control.length_units, when present
     (the enum default is 0 = meters, so an unset field reads as SI);
  3. SI meters, flagged as an assumption in reports.
"""

from __future__ import annotations

import os

import numpy as np

import spatial_pb2  # generated XC-Messages binding (see bindings/python)

from .units import UnitsError, length_unit_name, meters_per_length_unit


class MeshError(ValueError):
    """A Topology file could not be interpreted as an analyzable mesh."""


# --------------------------------------------------------------------------- #
#  element type codes (xcompute-server common/element_types.h)                 #
# --------------------------------------------------------------------------- #

ELEMENT_TYPE_NAMES = {
    0: "UNKNOWN",
    # dimensionality 0
    1: "NODE1",
    # dimensionality 1
    2: "LINE2", 3: "LINE3", 4: "LINE4", 5: "SPLINE",
    8: "DUAL2",
    10: "CIRCLE2", 11: "CENTERPOINT_ARC3", 12: "TANGENT_ARC2", 13: "THREE_POINT_ARC3",
    17: "ELLIPSE3", 18: "PARABOLA3", 19: "HYPERBOLA3",
    # dimensionality 2
    20: "TRI3", 21: "TRI6", 22: "TRI9", 23: "TRI10",
    24: "QUAD4", 25: "QUAD5", 26: "QUAD8", 27: "QUAD9",
    28: "PLANE3", 29: "DISK3",
    # dimensionality 3
    30: "TET4", 31: "TET10", 32: "TET11",
    35: "PYRAMID5", 36: "PYRAMID13", 37: "PYRAMID14",
    40: "PRISM6", 41: "PRISM15", 42: "PRISM18",
    45: "HEX8", 46: "HEX20", 47: "HEX27",
    50: "CUBOID2", 51: "CUBOID_ROUNDED3", 52: "CUBOID_FRAME3",
    53: "OCTAHEDRON2", 54: "RHOMBUS5",
    60: "SPHERE2", 61: "SPHERE_HOLLOW3", 62: "SPHERE_CUT3", 63: "SPHERE_CUT_HOLLOW4",
    64: "DEATH_STAR4", 65: "CAPSULE4", 66: "VERTICAL_CAPSULE3", 67: "SOLID_ANGLE3",
    70: "ELLIPSOID3", 71: "PARABOLOID3", 72: "HYPERBOLOID3",
    80: "CYLINDER3", 81: "CYLINDER_INFINITE3", 82: "CYLINDER_ROUNDED3", 85: "VESICA_SEGMENT4",
    90: "CONE3", 91: "CONE_ROUND4", 92: "CONE_CAPPED4",
    95: "TORUS3", 96: "TORUS_CAPPED4", 97: "TORUS_LINK4",
    100: "GYROID2", 101: "NEOVIUS1", 102: "LIDINOID1", 103: "SCHWARZ_PRIMITIVE1",
    104: "SCHWARZ_DIAMOND1", 105: "FISCHER_KOCH2", 106: "FISCHER2", 107: "SPLIT_P2",
    108: "LATTICE_P1",
    # 128-999 reserved for implicit (SDF) operators; 1000+ schematic elements
}

# linear element types supported by the analysis machinery, with node counts
SUPPORTED_NODE_COUNTS = {
    1: 1,   # NODE1
    2: 2,   # LINE2
    20: 3,  # TRI3
    24: 4,  # QUAD4
    30: 4,  # TET4
    45: 8,  # HEX8
}

# candidate node-counts used to auto-infer a connectivity stride when the
# element_types array is absent (see _parse_elements)
_INFER_STRIDES = (1, 2, 3, 4, 5, 6, 8, 10, 11, 13, 14, 15, 18, 20, 27)

# edge masks: true element edges (HEX8 has 12 of its 28 vertex pairs)
_TET4_EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
_HEX8_EDGES = ((0, 1), (1, 2), (2, 3), (3, 0),
               (4, 5), (5, 6), (6, 7), (7, 4),
               (0, 4), (1, 5), (2, 6), (3, 7))
_TRI3_EDGES = ((0, 1), (1, 2), (2, 0))
_QUAD4_EDGES = ((0, 1), (1, 2), (2, 3), (3, 0))

# face masks: each entry lists the vertex positions forming one face of the cell
_TET4_FACES = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))
_HEX8_FACES = (
    (0, 3, 2, 1),  # -z
    (4, 5, 6, 7),  # +z
    (0, 4, 7, 3),  # -x
    (1, 2, 6, 5),  # +x
    (0, 1, 5, 4),  # -y
    (2, 3, 7, 6),  # +y
)


def type_name(code: int) -> str:
    return ELEMENT_TYPE_NAMES.get(int(code), f"UNKNOWN({int(code)})")


# --------------------------------------------------------------------------- #
#  Mesh container                                                              #
# --------------------------------------------------------------------------- #


class Mesh:
    """An analysis-ready mesh parsed from a Messages::Topology.

    nodes_local : (N, ndim) float array in the file's local length units
    cell_conn   : list of int arrays, one per cell (vertex indices)
    face_conn   : explicit faces when the topology carries them (else None)
    """

    def __init__(self):
        self.name: str = ""
        self.ndim: int = 3
        self.basis: int = 0
        self.length_units: int = 0          # enum 0-8 (default: SI meters)
        self.m_per_unit: float = 1.0        # [m per local unit]
        self.length_units_source: str = "default_SI"
        self.nodes_local: np.ndarray = np.zeros((0, 3))
        self.cell_types: np.ndarray = np.zeros(0, dtype=np.int32)
        self.cell_ids: np.ndarray = np.zeros(0, dtype=np.int32)
        self.cell_conn: list[np.ndarray] = []
        self.face_types: np.ndarray | None = None
        self.face_ids: np.ndarray | None = None
        self.face_conn: list[np.ndarray] | None = None
        self.bounds_local: tuple[np.ndarray, np.ndarray] = (np.zeros(3), np.zeros(3))
        self.notes: list[str] = []

    # -- derived geometry ---------------------------------------------------- #

    @property
    def n_nodes(self) -> int:
        return int(self.nodes_local.shape[0])

    @property
    def n_cells(self) -> int:
        return len(self.cell_conn)

    @property
    def n_faces_explicit(self) -> int:
        return len(self.face_conn) if self.face_conn is not None else 0

    @property
    def nodes_si(self) -> np.ndarray:
        """Node coordinates in SI meters [m]."""
        return self.nodes_local * self.m_per_unit

    @property
    def bounds_si(self) -> tuple[np.ndarray, np.ndarray]:
        lo, hi = self.bounds_local
        return lo * self.m_per_unit, hi * self.m_per_unit

    def volume_si(self) -> float:
        """Enclosed volume of the cell set, via the divergence theorem [m^3].

        V = (1/3) sum_faces dot(centroid_face, area_vector_face)
        -- exact for any closed polyhedral surface.
        """
        faces, areas = self.boundary_faces()
        if not faces:
            return 0.0
        x = self.nodes_si
        v = 0.0
        for f, a in zip(faces, areas):
            c = x[f].mean(axis=0)
            v += float(np.dot(c, a))
        return abs(v) / 3.0

    def boundary_faces(self, region_id: int | None = None,
                       with_owner: bool = False):
        """External surface of the mesh.

        Returns (faces, area_vecs_si[, owner_ids]):
          faces      -- list of vertex-index arrays (triangles or quads)
          area_vecs  -- outward vector area per face [m^2] (magnitude = area)
          owner_ids  -- with_owner: element id owning each face (-1 unknown);
                        explicit face sets carry their stored ids, cell-derived
                        boundaries the owning cell's id. The web renderer feeds
                        these to the GPU region filter / crinkle clip.

        For cell meshes (TET4/HEX8) interior faces cancel in pairs and are
        dropped; the remainder is the closed external boundary. For explicit
        face sets, all faces are returned with their stored orientation.

        region_id : when given, only faces whose owning element carries that
                    region id are returned (XCOMPUTE regions of interest).
        """
        x = self.nodes_si
        if self.cell_conn:
            seen: dict[tuple, tuple] = {}
            for ci, conn in enumerate(self.cell_conn):
                code = int(self.cell_types[ci])
                masks = _TET4_FACES if code == 30 else _HEX8_FACES if code == 45 else None
                if masks is None:
                    raise MeshError(f"boundary face extraction supports TET4/HEX8, got {type_name(code)}")
                cell_centroid = x[conn].mean(axis=0)
                for mask in masks:
                    verts = conn[list(mask)]
                    key = tuple(sorted(verts.tolist()))
                    if key in seen:
                        del seen[key]  # interior face: paired with a neighbor
                    else:
                        seen[key] = (verts, cell_centroid, int(self.cell_ids[ci]))
            faces, areas, owners = [], [], []
            for verts, cell_centroid, rid in seen.values():
                if region_id is not None and rid != int(region_id):
                    continue
                a = _shoelace_area_vec(x[verts])
                c_face = x[verts].mean(axis=0)
                if np.dot(a, c_face - cell_centroid) < 0.0:
                    a = -a  # enforce outward orientation
                faces.append(verts)
                areas.append(a)
                owners.append(int(rid))
            return (faces, areas, owners) if with_owner else (faces, areas)
        if self.face_conn is not None:
            sel = [i for i in range(len(self.face_conn))
                   if region_id is None or int(self.face_ids[i]) == int(region_id)]
            faces = [np.asarray(self.face_conn[i], dtype=np.int64) for i in sel]
            areas = [_shoelace_area_vec(x[f]) for f in faces]
            owners = [int(self.face_ids[i]) for i in sel] if self.face_ids is not None \
                else [-1] * len(sel)
            return (faces, areas, owners) if with_owner else (faces, areas)
        raise MeshError("mesh has neither cells nor explicit faces; no surface to extract")

    def edges(self) -> set[tuple[int, int]]:
        """Unique undirected node pairs forming true element edges.

        TET4 and TRI3 are complete graphs on their vertices; HEX8 and QUAD4
        contribute only their 12 / 4 canonical edges (face and body diagonals
        are not edges -- slicing must not intersect them).
        """
        out: set[tuple[int, int]] = set()

        def add(a: int, b: int):
            out.add((a, b) if a < b else (b, a))

        for ci, conn in enumerate(self.cell_conn):
            code = int(self.cell_types[ci])
            masks = _TET4_EDGES if code == 30 else _HEX8_EDGES if code == 45 else None
            if masks is None:  # unknown type: fall back to all pairs
                for i in range(len(conn)):
                    for j in range(i + 1, len(conn)):
                        add(int(conn[i]), int(conn[j]))
            else:
                for i, j in masks:
                    add(int(conn[i]), int(conn[j]))
        if self.face_conn is not None:
            for fi, conn in enumerate(self.face_conn):
                code = int(self.face_types[fi])
                masks = _TRI3_EDGES if code == 20 else _QUAD4_EDGES if code == 24 else None
                if masks is None:
                    for i in range(len(conn)):
                        for j in range(i + 1, len(conn)):
                            add(int(conn[i]), int(conn[j]))
                else:
                    for i, j in masks:
                        add(int(conn[i]), int(conn[j]))
        return out

    def summary(self) -> dict:
        lo, hi = self.bounds_local
        lo_si, hi_si = self.bounds_si
        return {
            "name": self.name,
            "ndim": self.ndim,
            "basis": self.basis,
            "length_units_enum": self.length_units,
            "length_units": length_unit_name(self.length_units),
            "m_per_unit": self.m_per_unit,
            "length_units_source": self.length_units_source,
            "nodes": self.n_nodes,
            "cells": self.n_cells,
            "explicit_faces": self.n_faces_explicit,
            "cell_types": {type_name(int(t)): int(np.sum(self.cell_types == t))
                           for t in np.unique(self.cell_types)} if self.n_cells else {},
            "bounds_local": {"min": lo.tolist(), "max": hi.tolist()},
            "bounds_si_m": {"min": lo_si.tolist(), "max": hi_si.tolist()},
            "volume_si_m3": self.volume_si() if self.n_cells else None,
            "notes": list(self.notes),
        }


def _shoelace_area_vec(pts: np.ndarray) -> np.ndarray:
    """Vector area of a planar polygon, A = 1/2 sum_i (p_i x p_{i+1}) [m^2].

    Exact for triangles and planar quads; magnitude equals the area. If the
    stored vertex order self-intersects (a bowtie), the vector area collapses
    to ~zero; in that case the vertices are re-ordered by polar angle about
    the centroid and the area recomputed (the caller's outward-orientation
    correction then restores the sign).
    """
    def raw(order) -> np.ndarray:
        a = np.zeros(3)
        n = len(order)
        for i in range(n):
            a += np.cross(pts[order[i]], pts[order[(i + 1) % n]])
        return 0.5 * a

    order = list(range(len(pts)))
    a = raw(order)
    scale = max(1.0, float(np.max(np.ptp(pts, axis=0))) ** 2)
    if np.linalg.norm(a) < 1e-12 * scale and len(pts) > 3:
        c = pts.mean(axis=0)
        d = pts - c
        _, _, vt = np.linalg.svd(d, full_matrices=False)
        ang = np.arctan2(d @ vt[1], d @ vt[0])
        order = list(np.argsort(ang))
        a = raw(order)
    return a


# --------------------------------------------------------------------------- #
#  loader                                                                      #
# --------------------------------------------------------------------------- #


def _parse_elements(elem, ndim: int, n_nodes: int, what: str,
                    require_types: bool,
                    notes: list[str] | None = None) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """Parse an Elements sub-message into (types, ids, conn-list).

    The flat node_indices array is split per element using the node count of
    each element type. When element_types is absent, a single stride is
    auto-inferred when unambiguous.
    """
    n_conn = len(elem.node_indices)
    if n_conn == 0:
        return np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int32), []

    types = np.asarray(elem.element_types, dtype=np.int32) if len(elem.element_types) else None
    ids = np.asarray(elem.element_ids, dtype=np.int32) if len(elem.element_ids) else None
    n_idx = len(elem.element_indices)

    # determine per-element node counts
    if types is not None:
        if n_idx and len(types) != n_idx:
            raise MeshError(f"{what}: element_types count {len(types)} != element_indices count {n_idx}")
        strides = np.empty(len(types), dtype=np.int64)
        for i, t in enumerate(types):
            if int(t) not in SUPPORTED_NODE_COUNTS:
                raise MeshError(
                    f"{what}: element type {type_name(int(t))} (code {int(t)}) is not supported "
                    f"by the analysis machinery (supported: "
                    + ", ".join(f"{type_name(c)}={c}" for c in sorted(SUPPORTED_NODE_COUNTS))
                    + ")"
                )
            strides[i] = SUPPORTED_NODE_COUNTS[int(t)]
        if int(np.sum(strides)) != n_conn:
            raise MeshError(
                f"{what}: connectivity length {n_conn} is not consistent with element types "
                f"(expected {int(np.sum(strides))})"
            )
    else:
        # auto-infer a single stride when unambiguous
        candidates = [s for s in _INFER_STRIDES if n_conn % s == 0]
        if n_idx:
            candidates = [s for s in candidates if n_conn // s == n_idx]
        if len(candidates) != 1:
            raise MeshError(
                f"{what}: element_types array is absent and the connectivity stride is "
                f"ambiguous (candidates: {candidates}); pass an explicit type table or "
                f"regenerate the file with element_types set"
            )
        strides = np.full(n_conn // candidates[0], candidates[0], dtype=np.int64)
        types = np.zeros(len(strides), dtype=np.int32)  # UNKNOWN; stride was inferred

    conn: list[np.ndarray] = []
    flat = np.asarray(elem.node_indices, dtype=np.int64)
    pos = 0
    for s in strides:
        conn.append(flat[pos:pos + int(s)].copy())
        pos += int(s)
    # Region ids are advisory: real client output frequently ships a short or
    # absent element_ids array beside full connectivity, so a length mismatch
    # degrades to "one unnamed region" with a note rather than failing the load.
    if ids is None:
        ids = np.zeros(len(conn), dtype=np.int32)
    elif len(ids) != len(conn):
        if notes is not None:
            notes.append(
                f"{what}: element_ids count {len(ids)} != element count {len(conn)}; "
                f"all elements assigned to region 0")
        ids = np.zeros(len(conn), dtype=np.int32)

    # validate node indices
    if conn and int(np.max(np.concatenate([c for c in conn]))) >= n_nodes:
        raise MeshError(f"{what}: node index out of range (n_nodes={n_nodes})")
    return types, ids, conn


def load_topology(path: str, length_units: int | None = None) -> Mesh:
    """Load a Messages::Topology from an *.xcg file into a Mesh.

    length_units : optional explicit enum 0-8 (m, cm, mm, um, km, in, ft,
                   yd, mi). See the module docstring for the resolution order.
    """
    if not os.path.isfile(path):
        raise MeshError(f"no such file: {path}")
    with open(path, "rb") as fin:
        topo = spatial_pb2.Topology()
        topo.ParseFromString(fin.read())

    m = Mesh()
    m.name = topo.name or os.path.basename(path)
    m.ndim = int(topo.ndim) if topo.ndim else 3
    m.basis = int(topo.basis)

    # -- nodes: positions live in Elements.element_centers (barycenters),
    #    which for a node set are the node coordinates themselves.
    centers = np.asarray(topo.nodes.element_centers, dtype=np.float64)
    if centers.size == 0 or centers.size % m.ndim != 0:
        raise MeshError(
            f"{path}: no node positions found (Elements.element_centers is empty or "
            f"inconsistent with ndim={m.ndim})"
        )
    m.nodes_local = centers.reshape(-1, m.ndim)
    n_nodes = m.n_nodes
    if len(topo.nodes.element_indices) and len(topo.nodes.element_indices) != n_nodes:
        m.notes.append(
            f"node element_indices count {len(topo.nodes.element_indices)} != "
            f"position count {n_nodes}; positions taken as authoritative"
        )

    # -- cells (3D)
    if len(topo.cells.node_indices):
        t, i, conn = _parse_elements(topo.cells, m.ndim, n_nodes, "cells",
                                     require_types=True, notes=m.notes)
        m.cell_types, m.cell_ids, m.cell_conn = t, i, conn

    # -- explicit faces (2D surface meshes)
    if len(topo.faces.node_indices):
        t, i, conn = _parse_elements(topo.faces, m.ndim, n_nodes, "faces",
                                     require_types=True, notes=m.notes)
        m.face_types, m.face_ids, m.face_conn = t, i, conn

    # -- edges (1D), retained for completeness of the edge set
    if len(topo.edges.node_indices):
        t, i, conn = _parse_elements(topo.edges, m.ndim, n_nodes, "edges",
                                     require_types=True, notes=m.notes)
        if not m.cell_conn and m.face_conn is None:
            # pure 1D mesh: treat edges as the element set for incidence
            m.cell_types, m.cell_ids, m.cell_conn = t, i, conn
            m.notes.append("pure 1D topology: edges treated as elements")

    if m.n_nodes == 0:
        raise MeshError(f"{path}: topology contains no nodes")

    # -- length units (see module docstring for the resolution order)
    if length_units is not None:
        m.length_units = int(length_units)
        m.length_units_source = "argument"
    elif topo.HasField("mesh_control"):
        # enum default 0 == meters: an unset field reads as SI, no ambiguity
        m.length_units = int(topo.mesh_control.length_units)
        m.length_units_source = "mesh_control"
    elif topo.HasField("grid_control"):
        m.length_units = int(topo.grid_control.length_units)
        m.length_units_source = "grid_control"
    else:
        m.length_units = 0  # SI meters
        m.length_units_source = "default_SI"
    m.m_per_unit = meters_per_length_unit(m.length_units)

    # -- bounds
    m.bounds_local = (m.nodes_local.min(axis=0), m.nodes_local.max(axis=0))
    return m