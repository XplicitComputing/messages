"""
xcmeshqa.mesh -- load an XC-Messages Topology (*.xcg) into a QA-ready Mesh.

Element type codes follow xcompute-server's common/element_types.h (the same
convention referenced by spatial.proto, field 'Elements.element_types').
Only the linear element types are audited geometrically; all other codes are
recognized by name and reported clearly when encountered.

Spatial-physical consistency policy
-----------------------------------
* node coordinates are retained in the file's *local* length units;
* all derived measures (areas, volumes, angles) are computed in SI meters
  via the length_units enumeration (0-7: mm, cm, m, km, in, ft, yd, mi),
  so global physical quantities stay in SI while geometric local units
  remain user-defined at runtime.

Length-unit resolution order (first hit wins):
  1. explicit argument to load_topology() / --length-units on the CLI;
  2. mesh_control.length_units or grid_control.length_units, when present
     and nonzero (proto3 cannot distinguish 'unset' from 0);
  3. SI meters, flagged as an assumption in reports.

QA leniency
-----------
A quality-assurance tool must *report* a broken mesh, not crash on one.
Unlike the analysis loaders, this loader never raises on out-of-range node
indices or repeated indices within an element; such defects are retained and
surfaced by the topology audit. Only file-format errors (no nodes,
inconsistent strides) raise MeshError.
"""

from __future__ import annotations

import os

import numpy as np

import spatial_pb2  # generated XC-Messages binding (see bindings/python)


class MeshError(ValueError):
    """A Topology file could not be interpreted at all."""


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
    95: "TORUS3", 96: "TORUS_CAPPED3", 97: "TORUS_LINK4",
    100: "GYROID2", 101: "NEOVIUS1", 102: "LIDINOID3", 103: "SCHWARZ_PRIMITIVE1",
    104: "SCHWARZ_DIAMOND1", 105: "FISCHER_KOCH2", 106: "FISCHER2", 107: "SPLIT_P2",
    108: "LATTICE_P1",
    # 128-999 reserved for implicit (SDF) operators; 1000+ schematic elements
}

# linear element types audited by the quality machinery, with node counts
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

# length_units enumeration (common/space.hpp): mm, cm, m, km, in, ft, yd, mi
LENGTH_UNIT_FACTORS = {
    0: 1e-3,   # mm -> m
    1: 1e-2,   # cm -> m
    2: 1.0,    # m  -> m (SI)
    3: 1e3,    # km -> m
    4: 25.4e-3,   # in -> m
    5: 0.3048,    # ft -> m
    6: 0.9144,    # yd -> m
    7: 1609.344,  # mi -> m
}


def type_name(code: int) -> str:
    return ELEMENT_TYPE_NAMES.get(int(code), f"UNKNOWN({int(code)})")


def length_unit_name(enum: int) -> str:
    return {0: "mm", 1: "cm", 2: "m", 3: "km",
            4: "in", 5: "ft", 6: "yd", 7: "mi"}.get(int(enum), f"?({int(enum)})")


# --------------------------------------------------------------------------- #
#  Mesh container                                                              #
# --------------------------------------------------------------------------- #

class Mesh:
    """A QA-ready mesh parsed from a Messages::Topology.

    nodes_local : (N, ndim) float array in the file's local length units
    cell_conn   : list of int arrays, one per cell (vertex indices)
    face_conn   : explicit faces when the topology carries them (else None)
    edge_conn   : explicit edges when the topology carries them (else None)
    """

    def __init__(self):
        self.name: str = ""
        self.ndim: int = 3
        self.basis: int = 0
        self.length_units: int = 2          # enum 0-7 (default: SI meters)
        self.m_per_unit: float = 1.0        # [m per local unit]
        self.length_units_source: str = "default_SI"
        self.nodes_local: np.ndarray = np.zeros((0, 3))
        self.cell_types: np.ndarray = np.zeros(0, dtype=np.int32)
        self.cell_ids: np.ndarray = np.zeros(0, dtype=np.int32)
        self.cell_conn: list[np.ndarray] = []
        self.face_types: np.ndarray | None = None
        self.face_ids: np.ndarray | None = None
        self.face_conn: list[np.ndarray] | None = None
        self.edge_types: np.ndarray | None = None
        self.edge_ids: np.ndarray | None = None
        self.edge_conn: list[np.ndarray] | None = None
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
    def n_edges_explicit(self) -> int:
        return len(self.edge_conn) if self.edge_conn is not None else 0

    @property
    def nodes_si(self) -> np.ndarray:
        """Node coordinates in SI meters [m]."""
        return self.nodes_local * self.m_per_unit

    @property
    def bounds_si(self) -> tuple[np.ndarray, np.ndarray]:
        lo, hi = self.bounds_local
        return lo * self.m_per_unit, hi * self.m_per_unit

    def summary(self) -> dict:
        """Mesh census for reports and the `info` command."""
        lo, hi = self.bounds_local
        lo_si, hi_si = self.bounds_si

        def census(types: np.ndarray | None, conn: list[np.ndarray] | None) -> dict:
            if conn is None or not conn:
                return {}
            return {type_name(int(t)): int(np.sum(types == t))
                    for t in np.unique(types)}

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
            "cell_types": census(self.cell_types, self.cell_conn),
            "explicit_faces": self.n_faces_explicit,
            "face_types": census(self.face_types, self.face_conn),
            "explicit_edges": self.n_edges_explicit,
            "edge_types": census(self.edge_types, self.edge_conn),
            "bounds_local": {"min": lo.tolist(), "max": hi.tolist()},
            "bounds_si_m": {"min": lo_si.tolist(), "max": hi_si.tolist()},
            "notes": list(self.notes),
        }


# --------------------------------------------------------------------------- #
#  loader                                                                      #
# --------------------------------------------------------------------------- #

def _parse_elements(elem, ndim: int, what: str) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """Parse an Elements sub-message into (types, ids, conn-list).

    The flat node_indices array is split per element using the node count of
    each element type. When element_types is absent, a single stride is
    auto-inferred when unambiguous. Node indices are *not* range-checked here;
    the topology audit reports out-of-range references.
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
                    f"by the QA machinery (supported: "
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
    if ids is None:
        ids = np.zeros(len(conn), dtype=np.int32)
    elif len(ids) != len(conn):
        raise MeshError(f"{what}: element_ids count {len(ids)} != element count {len(conn)}")

    # NOTE: out-of-range node indices are deliberately NOT raised here -- a QA
    # tool must load and report broken meshes, not crash on them. The topology
    # audit flags the offending elements; geometric metrics skip them.
    return types, ids, conn


def load_topology(path: str, length_units: int | None = None) -> Mesh:
    """Load a Messages::Topology from an *.xcg file into a Mesh.

    length_units : optional explicit enum 0-7 (mm, cm, m, km, in, ft, yd, mi).
                   See the module docstring for the resolution order.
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
    if centers.size == 0:
        raise MeshError(f"{path}: no node positions found (Elements.element_centers is empty)")
    n_idx = len(topo.nodes.element_indices)
    # coordinate stride: element_indices fixes the node count when present, so a
    # 2D mesh stored in an ndim=3 file (x,y per node) is read correctly; without
    # it the house convention of one row per ndim applies.
    if n_idx and centers.size % n_idx == 0 and (centers.size // n_idx) in (2, 3):
        stride = centers.size // n_idx
    elif centers.size % m.ndim == 0:
        stride = m.ndim
    else:
        raise MeshError(
            f"{path}: node positions ({centers.size} values) are inconsistent with "
            f"ndim={m.ndim}" + (f" and {n_idx} element_indices" if n_idx else "")
        )
    coords = centers.reshape(-1, stride)
    m.nodes_local = np.zeros((len(coords), 3))
    m.nodes_local[:, :stride] = coords
    n_nodes = m.n_nodes
    if n_idx and n_idx != n_nodes:
        m.notes.append(
            f"node element_indices count {n_idx} != position count {n_nodes}; "
            f"positions taken as authoritative"
        )
    if n_nodes > 0:
        m.bounds_local = (m.nodes_local.min(axis=0), m.nodes_local.max(axis=0))

    # -- cells (3D)
    if len(topo.cells.node_indices):
        t, i, conn = _parse_elements(topo.cells, m.ndim, "cells")
        m.cell_types, m.cell_ids, m.cell_conn = t, i, conn

    # -- explicit faces (2D surface meshes)
    if len(topo.faces.node_indices):
        t, i, conn = _parse_elements(topo.faces, m.ndim, "faces")
        m.face_types, m.face_ids, m.face_conn = t, i, conn

    # -- edges (1D), retained for completeness of the element set
    if len(topo.edges.node_indices):
        t, i, conn = _parse_elements(topo.edges, m.ndim, "edges")
        m.edge_types, m.edge_ids, m.edge_conn = t, i, conn

    if m.n_nodes == 0:
        raise MeshError(f"{path}: topology contains no nodes")

    # -- length units (see module docstring for the resolution order)
    if length_units is not None:
        if int(length_units) not in LENGTH_UNIT_FACTORS:
            raise MeshError(f"length_units must be 0-7, got {int(length_units)}")
        m.length_units = int(length_units)
        m.m_per_unit = LENGTH_UNIT_FACTORS[m.length_units]
        m.length_units_source = "argument"
    elif topo.HasField("mesh_control") and topo.mesh_control.length_units != 0:
        m.length_units = int(topo.mesh_control.length_units)
        m.m_per_unit = LENGTH_UNIT_FACTORS[m.length_units]
        m.length_units_source = "mesh_control"
    elif topo.HasField("grid_control") and topo.grid_control.length_units != 0:
        m.length_units = int(topo.grid_control.length_units)
        m.m_per_unit = LENGTH_UNIT_FACTORS[m.length_units]
        m.length_units_source = "grid_control"
    else:
        m.length_units = 2  # SI meters
        m.m_per_unit = 1.0
        m.length_units_source = "default_SI"
        if topo.HasField("mesh_control") or topo.HasField("grid_control"):
            m.notes.append(
                "length_units enum is 0 (mm) or unset in the control block; "
                "SI meters assumed -- pass --length-units to override"
            )
    return m
