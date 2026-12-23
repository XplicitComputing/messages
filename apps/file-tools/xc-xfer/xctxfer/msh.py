"""
xctxfer.msh -- Gmsh mesh format (*.msh, version 2.2 ASCII) reader and writer.

Gmsh is the de-facto standard open mesher; its physical groups map naturally
onto XC-Messages region ids:

* nodes               <-> $Nodes (1-based in msh, 0-based in XC -- converted)
* elements            <-> $Elements (t-code mapped through core.GMSH_TCODES)
* physical group tag  <-> element region id (first listed group wins on read;
                          one group per distinct region id is written back)
* nodal fields        <-> $NodeData sections (one per Vector64 field)

ASCII only; unknown sections are skipped generically. Node coordinates may be
2-D or 3-D; the topology's ndim follows the file.
"""

from __future__ import annotations

import os

import numpy as np

import spatial_pb2
import vector_pb2

from .core import (GMSH_TCODES, XC_DIMENSIONS, XC_NODE_COUNTS, XferError, field_values,
                   gmsht_to_xc, topo_elements, xc_name, xc_to_gmsh)


# Node count per Gmsh t-code -- DERIVED, never duplicated. This used to be a private
# literal ({0:1, 1:2, 2:3, 3:4, 8:4, 9:8}) keyed by the old t-codes, which is how the
# reader came to reject the very codes core.py now writes: two copies of one fact, and
# only one of them got fixed. Deriving it makes drift impossible.
_GMSH_NODE_COUNTS = {tcode: XC_NODE_COUNTS[xc] for xc, tcode in GMSH_TCODES.items()}


def _fmt(x: float) -> str:
    return f"{x:.17g}"


# --------------------------------------------------------------------------- #
#  reader                                                                      #
# --------------------------------------------------------------------------- #

class _Sections:
    """Cursor over $Name ... $EndName blocks."""

    def __init__(self, path: str):
        self.path = path
        with open(path) as fin:
            self.lines = [ln.rstrip("\n") for ln in fin]
        self.i = 0

    def fail(self, msg: str):
        raise XferError(f"{self.path}: {msg} (line {self.i + 1})")

    def peek(self) -> str:
        while self.i < len(self.lines) and not self.lines[self.i].strip():
            self.i += 1
        if self.i >= len(self.lines):
            return ""
        return self.lines[self.i].strip()

    def next(self) -> str:
        ln = self.peek()
        if ln == "":
            self.fail("unexpected end of file")
        self.i += 1
        return ln

    def values(self, n: int) -> list[float]:
        out = []
        while len(out) < n:
            out.extend(float(t) for t in self.next().split())
        if len(out) > n:
            self.fail(f"expected {n} values, got {len(out)}")
        return out

    def section(self, name: str):
        """Yield the body lines of $name (None when absent), skipping others."""
        while True:
            ln = self.peek()
            if ln == "":
                return None
            if not ln.startswith("$"):
                self.fail(f"expected a $section header, got {ln!r}")
            tag = ln[1:]
            if tag == name:
                self.next()  # consume $name
                body = []
                while True:
                    line = self.peek()
                    if line == f"$End{name}":
                        self.next()
                        return body
                    body.append(self.next())
            elif tag.startswith("End"):
                self.fail(f"stray {ln!r} without matching section header")
            else:
                # skip an unrelated section entirely
                self.next()
                while True:
                    line = self.next()
                    if line == f"$End{tag}":
                        break


def read_msh(path: str) -> tuple[spatial_pb2.Topology, list[vector_pb2.Vector64]]:
    """Read a Gmsh 2.x/4.x ASCII file into (Topology, [Vector64 nodal fields])."""
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    s = _Sections(path)

    # $MeshFormat: version sub-version precision
    fmt = s.section("MeshFormat")
    if fmt is None:
        raise XferError(f"{path}: missing $MeshFormat section")
    # the header line holds all three numbers: version sub-version precision
    head = fmt[0].split()
    if len(head) < 3:
        s.fail("$MeshFormat header must carry version sub-version precision")
    ver, sub, prec = (float(t) for t in head[:3])
    # 2.x is the classic layout; 4.x adds $NodeData/$ElementData on top of it
    if not (2.0 <= ver < 3.0 or 4.0 <= ver < 5.0):
        raise XferError(f"{path}: mesh format {ver} unsupported (need 2.x or 4.x)")

    topo = spatial_pb2.Topology()
    topo.name = os.path.splitext(os.path.basename(path))[0]
    fields: list[vector_pb2.Vector64] = []

    # $Nodes: id x [y z]   (1-based ids)
    nodes_sec = s.section("Nodes")
    if nodes_sec is None:
        raise XferError(f"{path}: missing $Nodes section")
    n_nodes = int(nodes_sec[0])
    coords: list[list[float]] = []
    for i in range(n_nodes):
        parts = nodes_sec[1 + i].split()
        nid = int(float(parts[0]))
        if nid != i + 1:
            s.fail(f"node ids must be sequential 1..N (got {nid} at position {i + 1})")
        coords.append([float(t) for t in parts[1:]])
    ndim = len(coords[0]) if coords else 3
    if ndim not in (2, 3):
        s.fail(f"node dimensionality {ndim} not supported (need 2 or 3)")
    for i, row in enumerate(coords):
        if len(row) != ndim:
            s.fail(f"inconsistent node coordinate count at node {i + 1}")
        topo.nodes.element_centers.extend(row)
        topo.nodes.element_indices.append(i)
    topo.ndim = ndim

    # $Elements: tag tcode nphys p1..pn node1..nodek   (1-based node ids)
    elem_sec = s.section("Elements")
    if elem_sec is None:
        raise XferError(f"{path}: missing $Elements section")
    n_elems = int(elem_sec[0])
    for i in range(n_elems):
        parts = [float(t) for t in elem_sec[1 + i].split()]
        _tag, tcode, nphys = int(parts[0]), int(parts[1]), int(parts[2])
        phys = [int(t) for t in parts[3:3 + nphys]]
        node_ids = [int(t) for t in parts[3 + nphys:]]
        if tcode not in _GMSH_NODE_COUNTS:
            s.fail(f"element {i + 1}: t-code {tcode} outside the interchange set")
        if len(node_ids) != _GMSH_NODE_COUNTS[tcode]:
            s.fail(f"element {i + 1}: expected {_GMSH_NODE_COUNTS[tcode]} nodes, got {len(node_ids)}")
        xc_code = gmsht_to_xc(tcode)
        topo.cells.element_indices.append(i)
        topo.cells.element_types.append(xc_code)
        topo.cells.element_ids.append(phys[0] if phys else 0)  # first group wins
        for k in node_ids:
            if not (1 <= k <= n_nodes):
                s.fail(f"element {i + 1} references node {k} out of range")
            topo.cells.node_indices.append(k - 1)

    # $NodeData: one section per nodal field (4.x extension)
    #   count, then per block: name(quoted) time numdata type, then id v [v ...]
    while True:
        nd_sec = s.section("NodeData")
        if nd_sec is None:
            break
        pos = 0
        n_blocks = int(nd_sec[pos]); pos += 1
        for _b in range(n_blocks):
            name = nd_sec[pos].strip().strip('"'); pos += 1
            _time, numdata, _typ = (float(t) for t in nd_sec[pos].split()); pos += 1
            vals = []
            for i in range(int(numdata)):
                parts = nd_sec[pos].split(); pos += 1
                if int(float(parts[0])) != i + 1:
                    s.fail(f"NodeData '{name}': ids must be sequential 1..N")
                vals.extend(float(t) for t in parts[1:])
            msg = vector_pb2.Vector64()
            msg.name = name
            msg.components = len(vals) // int(numdata) if numdata else 1
            msg.interleaved = True
            msg.values.extend(vals)
            fields.append(msg)

    return topo, fields


# --------------------------------------------------------------------------- #
#  writer                                                                      #
# --------------------------------------------------------------------------- #

def write_msh(path: str, topo: spatial_pb2.Topology,
              fields: list[vector_pb2.Vector64] | None = None) -> None:
    """Write a Topology (+ optional nodal Vector64 fields) as Gmsh ASCII (2.2, or 4.1 with $NodeData)."""
    from .core import topo_nodes
    nodes = topo_nodes(topo)
    types, ids, conn = topo_elements(topo, "cells")
    n_pts, ndim = nodes.shape
    n_cells = len(conn)

    # physical groups: one per distinct region id (tag == region id)
    region_ids = sorted(set(int(i) for i in ids))

    lines: list[str] = []
    ap = lines.append
    ap("$MeshFormat")
    # 2.2 is the classic layout; $NodeData (nodal fields) is a 4.x extension
    ap("4.1 0 8" if fields else "2.2 0 8")
    ap("$EndMeshFormat")

    if region_ids:
        ap("$PhysicalNames")
        ap(str(len(region_ids)))
        for rid in region_ids:  # group dimensionality from its elements
            dim = max(int(_dim_of(int(t))) for t, i in zip(types, ids) if int(i) == rid)
            ap(f'{dim} {rid} "Region{rid}"')
        ap("$EndPhysicalNames")

    ap("$Nodes")
    ap(str(n_pts))
    for i, row in enumerate(nodes):
        ap(f"{i + 1} " + " ".join(_fmt(v) for v in row))
    ap("$EndNodes")

    ap("$Elements")
    ap(str(n_cells))
    ids_arr = np.asarray(ids)
    for c, (conn_c, t, rid) in enumerate(zip(conn, types, ids_arr)):
        phys = [int(rid)] if int(rid) != 0 else []
        ap(f"{c + 1} {xc_to_gmsh(int(t))} {len(phys)} "
           + (" ".join(str(p) for p in phys) + " " if phys else "")
           + " ".join(str(int(k) + 1) for k in conn_c))
    ap("$EndElements")

    for f in fields or []:
        vals = field_values(f)
        c = int(f.components) if f.components else 1
        if vals.shape[0] != n_pts:
            raise XferError(
                f"field '{f.name}' has {vals.shape[0]} nodes; topology has {n_pts}")
        ap("$NodeData")
        ap("1")
        ap(f'"{f.name}"')
        ap(f"0.0 {n_pts} {c}")
        for i in range(n_pts):
            ap(f"{i + 1} " + " ".join(_fmt(v) for v in vals[i]))
        ap("$EndNodeData")

    with open(path, "w") as fout:
        fout.write("\n".join(lines) + "\n")


def _dim_of(xc_code: int) -> int:
    """Topological dimension of an element type, from core.XC_DIMENSIONS.

    This was a private literal here ({1:0, 2:1, 20:2, 24:2, 30:3, 45:3}) and raised a bare
    KeyError the moment PYRAMID5 or PRISM6 entered the interchange set -- one fact stored in
    two places, only one of them updated. Deriving it makes that class of drift impossible.
    """
    try:
        return XC_DIMENSIONS[int(xc_code)]
    except KeyError:
        raise XferError(f"element {xc_name(int(xc_code))} has no known dimensionality") from None