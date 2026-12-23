"""
xctxfer.core -- XC-Messages side of the interchange.

The protobuf messages themselves are the interchange representation: a mesh
is a Messages::Topology (spatial.proto) and a nodal field is a
Messages::Vector64 (vector.proto). This module holds the shared machinery all
format converters build on:

* the element-type mapping table between XC codes (xcompute-server's
  common/element_types.h), VTK cell type ids, and Gmsh t-codes;
* flat-array views of a Topology (node positions, per-element connectivity);
* Vector64 value access in the schema's per-node interleaved convention.

Element types supported by the interchange (the linear finite-element set,
matching xc-fieldlab's analysis machinery):

    XC code  name    VTK id   Gmsh tcode   nodes
    -------  ------  -------  ----------   ----
         1   NODE1      10         0        1
         2   LINE2       3         1        2
        20   TRI3        5         2        3
        24   QUAD4       8         3        4
        30   TET4        9         8        4
        45   HEX8       13         9        8

Everything else is recognized by name and rejected with a clear message.
"""

from __future__ import annotations

import os
import numpy as np

import spatial_pb2  # generated XC-Messages binding (see bindings/python)
import vector_pb2   # generated XC-Messages binding (see bindings/python)


class XferError(ValueError):
    """A file could not be converted between formats."""


class ElementMapError(XferError):
    """An element type has no counterpart in the target format."""


# --------------------------------------------------------------------------- #
#  element type mapping                                                        #
# --------------------------------------------------------------------------- #

XC_ELEMENT_NAMES = {
    1: "NODE1", 2: "LINE2",
    20: "TRI3", 24: "QUAD4",
    30: "TET4", 35: "PYRAMID5", 40: "PRISM6", 45: "HEX8",
}

# node count per supported XC element type (connectivity stride). PYRAMID5 and PRISM6
# were added once Element::decomposePYRAMID5/decomposePRISM6 confirmed their face orderings.
XC_NODE_COUNTS = {1: 1, 2: 2, 20: 3, 24: 4, 30: 4, 35: 5, 40: 6, 45: 8}

# Topological dimension of each supported type, from the "Dimensionality = N" section
# comments in xcompute-server's common/element_types.h. This lives here rather than in a
# reader because it is an intrinsic property of the element: msh.py used to keep its own
# copy, and that copy silently lacked PYRAMID5/PRISM6 -- the third instance of one fact
# stored in several places, which is how these tables drift apart.
XC_DIMENSIONS = {1: 0, 2: 1, 20: 2, 24: 2, 30: 3, 35: 3, 40: 3, 45: 3}

# VTK cell type ids, pinned to vtkCellType.h (Kitware/VTK master):
#
#   VTK_VERTEX=1  VTK_LINE=3  VTK_TRIANGLE=5  VTK_PIXEL=8  VTK_QUAD=9
#   VTK_TETRA=10  VTK_VOXEL=11  VTK_HEXAHEDRON=12  VTK_WEDGE=13  VTK_PYRAMID=14
#
# Note VTK_PIXEL: it sits between triangle and quad, so a table written from memory
# tends to omit it and shift every later id down by one. That is not cosmetic --
# emitting 13 for a hexahedron tells ParaView it received a wedge, and 9 for a tet
# tells it a quad. The values below are the ones VTK actually defines.
#   PYRAMID5=14 (VTK_PYRAMID) and PRISM6=13 (VTK_WEDGE) are confirmed by
#   export_vtk.cpp :: to_vtk_element.
VTK_TYPE_IDS = {1: 1, 2: 3, 20: 5, 24: 9, 30: 10, 35: 14, 40: 13, 45: 12}

# Gmsh element t-codes, pinned to xcompute-server's own writer
# (Geometry/export_msh.cpp :: ElementType_to_gmsh), which is stronger evidence than the
# manual because it is what the platform emits *and* reads back:
#
#   NODE1=15  LINE2=1  LINE3=8  LINE4=26  TRI3=2  TRI6=9  TRI10=21
#   QUAD4=3   QUAD8=16 QUAD9=10 TET4=4    TET10=11 HEX8=5 HEX20=17 HEX27=12
#   PRISM6=6  PYRAMID5=7
#
# The values previously here (TET4->8, HEX8->9, NODE1->0) were wrong in a way that is
# easy to miss: 8 is LINE3 and 9 is TRI6, so a hexahedron was being written as a
# mid-side-node triangle. Only LINE2/TRI3/QUAD4 happened to be right.
#   PYRAMID5=7 and PRISM6=6 likewise come from that same function.
GMSH_TCODES = {1: 15, 2: 1, 20: 2, 24: 3, 30: 4, 35: 7, 40: 6, 45: 5}

_VTK_TO_XC = {v: k for k, v in VTK_TYPE_IDS.items()}
_GMSH_TO_XC = {v: k for k, v in GMSH_TCODES.items()}


def vtk_to_xc(vtk_id: int) -> int:
    """Map a VTK cell type id to an XC element code (raises if unmapped)."""
    try:
        return _VTK_TO_XC[int(vtk_id)]
    except KeyError:
        raise ElementMapError(f"VTK cell type {vtk_id!r} has no XC counterpart") from None


def gmsht_to_xc(tcode: int) -> int:
    """Map a Gmsh element t-code to an XC element code (raises if unmapped)."""
    try:
        return _GMSH_TO_XC[int(tcode)]
    except KeyError:
        raise ElementMapError(f"Gmsh t-code {tcode!r} has no XC counterpart") from None


def xc_to_vtk(xc_code: int) -> int:
    try:
        return VTK_TYPE_IDS[int(xc_code)]
    except KeyError:
        raise ElementMapError(f"XC element {xc_name(xc_code)} (code {int(xc_code)}) cannot be written to VTK") from None


def xc_to_gmsh(xc_code: int) -> int:
    try:
        return GMSH_TCODES[int(xc_code)]
    except KeyError:
        raise ElementMapError(f"XC element {xc_name(xc_code)} (code {int(xc_code)}) cannot be written to Gmsh") from None


def xc_name(code: int) -> str:
    return XC_ELEMENT_NAMES.get(int(code), f"UNKNOWN({int(code)})")


# --------------------------------------------------------------------------- #
#  Topology views                                                              #
# --------------------------------------------------------------------------- #

def topo_ndim(topo: "spatial_pb2.Topology") -> int:
    """Coordinate dimensionality of a topology (proto3 default is 0; assume 3)."""
    return int(topo.ndim) if topo.ndim else 3


def topo_nodes(topo: "spatial_pb2.Topology") -> np.ndarray:
    """Node positions as an (N, ndim) float64 array.

    Node coordinates live in Topology.nodes.element_centers (barycenters),
    which for a node set are the node coordinates themselves -- the same
    convention xc-fieldlab's loader uses. Coordinates are returned in the
    file's local length units (the schema carries no unit here; see README).
    """
    ndim = topo_ndim(topo)
    flat = np.asarray(topo.nodes.element_centers, dtype=np.float64)
    if flat.size == 0:
        raise XferError("topology has no node positions (nodes.element_centers is empty)")
    if flat.size % ndim != 0:
        raise XferError(
            f"node position count {flat.size} is not a multiple of ndim={ndim}")
    return flat.reshape(-1, ndim)


def topo_elements(topo: "spatial_pb2.Topology", what: str = "cells",
                  notes: list[str] | None = None) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """Parse an Elements sub-message into (types, ids, conn-list).

    The flat node_indices array is split per element using the node count of
    each element's type. 'what' names the slot (nodes/edges/faces/cells) for
    error messages. Returns empty results when the slot carries no elements.

    notes : optional list receiving provenance notes (e.g. degraded region ids)
    """
    elem = getattr(topo, what)
    n_conn = len(elem.node_indices)
    if n_conn == 0:
        return np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int32), []

    types = np.asarray(elem.element_types, dtype=np.int32) if len(elem.element_types) else None
    ids = np.asarray(elem.element_ids, dtype=np.int32) if len(elem.element_ids) else None
    n_idx = len(elem.element_indices)

    if types is not None:
        if n_idx and len(types) != n_idx:
            raise XferError(f"{what}: element_types count {len(types)} != element_indices count {n_idx}")
        for i, t in enumerate(types):
            if int(t) not in XC_NODE_COUNTS:
                raise ElementMapError(
                    f"{what}: element type {xc_name(int(t))} (code {int(t)}) is outside the "
                    f"interchange set ({', '.join(xc_name(c) for c in sorted(XC_NODE_COUNTS))})"
                )
        strides = np.array([XC_NODE_COUNTS[int(t)] for t in types], dtype=np.int64)
        if int(strides.sum()) != n_conn:
            raise XferError(
                f"{what}: connectivity length {n_conn} is inconsistent with element types "
                f"(expected {int(strides.sum())})"
            )
    else:
        # no type table: infer a single stride when unambiguous
        candidates = [s for s in sorted(set(XC_NODE_COUNTS.values())) if n_conn % s == 0]
        if n_idx:
            candidates = [s for s in candidates if n_conn // s == n_idx]
        if len(candidates) != 1:
            raise XferError(
                f"{what}: element_types is absent and the connectivity stride is ambiguous "
                f"(candidates: {candidates}); write the file with element_types set"
            )
        types = np.full(n_conn // candidates[0], _stride_to_xc(candidates[0]), dtype=np.int32)
        strides = np.full(len(types), candidates[0], dtype=np.int64)

    flat = np.asarray(elem.node_indices, dtype=np.int64)
    conn: list[np.ndarray] = []
    pos = 0
    for s in strides:
        conn.append(flat[pos:pos + int(s)].copy())
        pos += int(s)
    # Region ids are advisory: real client output often ships a short or absent
    # element_ids array beside full connectivity, so a length mismatch degrades
    # to "one unnamed region" with a note instead of failing the conversion.
    if ids is None:
        ids = np.zeros(len(conn), dtype=np.int32)
    elif len(ids) != len(conn):
        if notes is not None:
            notes.append(
                f"{what}: element_ids count {len(ids)} != element count {len(conn)}; "
                f"all elements assigned to region 0")
        ids = np.zeros(len(conn), dtype=np.int32)

    n_nodes = topo_nodes(topo).shape[0]
    if conn and int(np.max(flat)) >= n_nodes:
        raise XferError(f"{what}: node index out of range (n_nodes={n_nodes})")
    return types, ids, conn


# A bare stride names the canonical type with that node count. Stride 4 is genuinely
# ambiguous -- QUAD4 and TET4 both carry four nodes -- and this table has always resolved
# it to QUAD4; that behaviour is preserved here rather than changed as a side effect of
# adding PYRAMID5/PRISM6, but it remains a guess and element_types should be written.
# Strides 5 and 6 are unambiguous now that those two types are in the set.
_STRIDE_TO_XC = {1: 1, 2: 2, 3: 20, 4: 24, 5: 35, 6: 40, 8: 45}


def _stride_to_xc(stride: int) -> int:
    # a bare stride names the canonical linear type with that node count
    return _STRIDE_TO_XC[stride]


# --------------------------------------------------------------------------- #
#  Vector64 field access                                                       #
# --------------------------------------------------------------------------- #

def field_values(field: "vector_pb2.Vector64") -> np.ndarray:
    """Field values as an (N, C) float64 array, per-node interleaved.

    The schema's de-facto convention (demonstrated by the messages repo's own
    examples/hello_vector) is [c0_n0, c1_n0, ..., c0_n1, ...]; this view
    reshapes to that layout. C defaults to 1 when unset.
    """
    c = int(field.components) if field.components else 1
    flat = np.asarray(field.values, dtype=np.float64)
    if flat.size == 0:
        return np.zeros((0, c))
    if flat.size % c != 0:
        raise XferError(
            f"field '{field.name}': value count {flat.size} is not a multiple of components={c}")
    return flat.reshape(-1, c)


# --------------------------------------------------------------------------- #
#  summary (for the info command)                                              #
# --------------------------------------------------------------------------- #

class MeshSummary:
    """Format-agnostic census of a mesh + fields, for reporting."""

    def __init__(self):
        self.source: str = ""
        self.name: str = ""
        self.ndim: int = 3
        self.n_nodes: int = 0
        self.cell_counts: dict[str, int] = {}
        self.face_counts: dict[str, int] = {}
        self.region_ids: list[int] = []
        self.bounds_min: list[float] = []
        self.bounds_max: list[float] = []
        self.fields: list[dict] = []
        self.notes: list[str] = []

    def as_dict(self) -> dict:
        return {
            "source": self.source,
            "name": self.name,
            "ndim": self.ndim,
            "nodes": self.n_nodes,
            "cells": self.cell_counts,
            "faces": self.face_counts,
            "region_ids": self.region_ids,
            "bounds_min": self.bounds_min,
            "bounds_max": self.bounds_max,
            "fields": self.fields,
            "notes": self.notes,
        }


def summarize_topology(topo: "spatial_pb2.Topology", fields: list["vector_pb2.Vector64"] | None = None,
                       source: str = "") -> MeshSummary:
    s = MeshSummary()
    s.source = source
    s.name = topo.name or "(unnamed)"
    s.ndim = topo_ndim(topo)
    nodes = topo_nodes(topo)
    s.n_nodes = nodes.shape[0]
    s.bounds_min = nodes.min(axis=0).tolist()
    s.bounds_max = nodes.max(axis=0).tolist()

    for what, slot in (("cells", s.cell_counts), ("faces", s.face_counts)):
        types, ids, conn = topo_elements(topo, what, notes=s.notes)
        if len(types):
            for t in np.unique(types):
                slot[xc_name(int(t))] = int(np.sum(types == t))
            s.region_ids = sorted(set(s.region_ids) | set(int(i) for i in ids))

    for f in fields or []:
        v = field_values(f)
        s.fields.append({
            "name": f.name or "(unnamed)",
            "units": f.units,
            "components": int(f.components) if f.components else 1,
            "nodes": int(v.shape[0]),
            "min": float(v.min()) if v.size else None,
            "max": float(v.max()) if v.size else None,
        })
    return s

# --------------------------------------------------------------------------- #
# file I/O for the native XC-Messages formats (.xcg / .xco)
# --------------------------------------------------------------------------- #
def write_xcg(path: str, topo: spatial_pb2.Topology) -> None:
    """Serialize a Topology to a .xcg file (protobuf wire format)."""
    with open(path, "wb") as f:
        f.write(topo.SerializeToString())


def read_xcg(path: str) -> spatial_pb2.Topology:
    """Load a Topology from a .xcg file."""
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    topo = spatial_pb2.Topology()
    with open(path, "rb") as f:
        topo.ParseFromString(f.read())
    return topo


def write_xco(path: str, msg: vector_pb2.Vector64) -> None:
    """Serialize a Vector64 to a .xco file (protobuf wire format)."""
    with open(path, "wb") as f:
        f.write(msg.SerializeToString())


def read_xco(path: str) -> vector_pb2.Vector64:
    """Load a Vector64 from a .xco file."""
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    msg = vector_pb2.Vector64()
    with open(path, "rb") as f:
        msg.ParseFromString(f.read())
    return msg
