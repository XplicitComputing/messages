"""
xctxfer.vtk -- VTK legacy ASCII UnstructuredGrid (*.vtk) reader and writer.

The legacy text format ("# vtk DataFile Version 3.0") is still widely used by
older tools and is trivially diffable in source control. Same mapping as the
VTU module: node positions, cells with types, region ids via a cell data
array ('RegionId'), nodal fields via POINT_DATA scalars/vectors.

Only ASCII files are supported (binary legacy .vtk is a roadmap item).
"""

from __future__ import annotations

import os

import numpy as np

import spatial_pb2
import vector_pb2

from .core import (XferError, field_values, topo_elements, xc_to_vtk, vtk_to_xc)

REGION_ARRAY = "RegionId"

_TOP_KEYWORDS = ("POINTS", "CELLS", "CELL_TYPES", "POINT_DATA", "CELL_DATA",
                 "DIMENSIONS", "FIELD", "END")


def _fmt(x: float) -> str:
    return f"{x:.17g}"


# --------------------------------------------------------------------------- #
#  reader                                                                      #
# --------------------------------------------------------------------------- #

class _Reader:
    """Line-oriented cursor over the legacy format's keyword blocks."""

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

    def expect(self, keyword: str):
        ln = self.next()
        if ln != keyword:
            self.fail(f"expected {keyword!r}, got {ln!r}")

    def number(self) -> int:
        return int(self.next())

    def values(self, n: int, as_int: bool = False) -> list:
        out = []
        while len(out) < n:
            ln = self.next()
            out.extend(float(t) for t in ln.split())
        if len(out) > n:
            self.fail(f"expected {n} values, got {len(out)}")
        return [int(v) for v in out] if as_int else out


def read_vtk(path: str) -> tuple[spatial_pb2.Topology, list[vector_pb2.Vector64]]:
    """Read a legacy ASCII .vtk UnstructuredGrid into (Topology, [Vector64])."""
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    r = _Reader(path)

    # header: comment line, title, mode, dataset keyword
    first = r.next()
    if not first.startswith("# vtk DataFile"):
        r.fail("missing '# vtk DataFile Version' header")
    r.next()  # title (free text)
    mode = r.next()
    if mode != "ASCII":
        r.fail(f"file mode {mode!r} is not ASCII")
    r.expect("DATASET UNSTRUCTURED_GRID")

    topo = spatial_pb2.Topology()
    topo.name = os.path.splitext(os.path.basename(path))[0]
    fields: list[vector_pb2.Vector64] = []
    n_pts = 0

    def point_data_block():
        # the POINT_DATA <count> line was already consumed by the top-level loop
        while True:
            sub = r.peek()
            if not sub or sub.split()[0] in _TOP_KEYWORDS:
                return
            parts = sub.split()
            kind, name = parts[0], parts[1]
            r.next()
            if kind == "SCALARS":
                ncomp = int(parts[3])
                r.expect("LOOKUP_TABLE default")
                vals = r.values(n_pts * ncomp)
            elif kind == "VECTORS":
                ncomp = 3
                vals = r.values(n_pts * ncomp)
            elif kind == "TENSORS":
                r.fail("TENSORS point data is not supported by this reader")
            else:
                r.fail(f"unexpected POINT_DATA keyword {sub!r}")
            msg = vector_pb2.Vector64()
            msg.name = name
            msg.components = ncomp
            msg.interleaved = True
            msg.values.extend(vals)
            fields.append(msg)

    def cell_data_block():
        n_cells = len(topo.cells.element_indices)
        # the CELL_DATA <count> line was already consumed by the top-level loop
        while True:
            sub = r.peek()
            if not sub or sub.split()[0] in _TOP_KEYWORDS:
                return
            parts = sub.split()
            kind, name = parts[0], parts[1]
            r.next()
            if kind == "SCALARS":
                ncomp = int(parts[3])
                r.expect("LOOKUP_TABLE default")
                vals = r.values(n_cells * ncomp, as_int=parts[2] in ("int", "Int32"))
                if name == REGION_ARRAY and ncomp == 1:
                    for v in vals:
                        topo.cells.element_ids.append(int(v))
            elif kind == "VECTORS":
                r.values(n_cells * 3)  # cell vectors out of scope; consumed, not carried
            else:
                r.fail(f"unexpected CELL_DATA keyword {sub!r}")

    while True:
        kw = r.peek()
        if kw == "":
            break
        parts = kw.split()
        head = parts[0]
        if head == "END":
            r.next()
            break
        if head not in _TOP_KEYWORDS:
            r.fail(f"unexpected keyword {kw!r}")
        r.next()  # consume the keyword line (counts ride on it)
        if head == "POINTS":
            n_pts = int(parts[1])  # POINTS <count> <type>
            coords = r.values(n_pts * 3)
            topo.ndim = 3
            for i in range(n_pts):
                topo.nodes.element_centers.extend(coords[i * 3:(i + 1) * 3])
                topo.nodes.element_indices.append(i)
        elif head == "CELLS":
            n_cells = int(parts[1])  # CELLS <count>
            for c in range(n_cells):
                # each cell row: "<n> i0 i1 ... in-1" (one line per cell)
                tok = r.next().split()
                n_ids = int(tok[0])
                ids = [int(x) for x in tok[1:]]
                while len(ids) < n_ids:  # tolerate wrapped long rows
                    ids += [int(x) for x in r.next().split()]
                topo.cells.element_indices.append(c)
                for k in ids:
                    if not (0 <= k < n_pts):
                        r.fail(f"cell {c} references node {k} out of range")
                    topo.cells.node_indices.append(k)
        elif head == "CELL_TYPES":
            types = r.values(int(parts[1]), as_int=True)  # CELL_TYPES <count>
            for t in types:
                topo.cells.element_types.append(vtk_to_xc(t))
        elif head == "POINT_DATA":
            point_data_block()
        elif head == "CELL_DATA":
            cell_data_block()
        elif head == "DIMENSIONS":
            r.values(3)
        elif head == "FIELD":
            n_fields = r.number()
            for _ in range(n_fields):
                parts = r.next().split()  # name ncomp nvals type [assoc]
                r.values(int(parts[1]) * int(parts[2]))

    if len(topo.cells.element_types) != len(topo.cells.element_indices):
        raise XferError(f"{path}: CELL_TYPES count {len(topo.cells.element_types)} "
                        f"!= CELLS count {len(topo.cells.element_indices)}")
    # pad region ids when absent
    n_cells = len(topo.cells.element_indices)
    if len(topo.cells.element_ids) < n_cells:
        topo.cells.element_ids.extend([0] * (n_cells - len(topo.cells.element_ids)))
    return topo, fields


# --------------------------------------------------------------------------- #
#  writer                                                                      #
# --------------------------------------------------------------------------- #

def write_vtk(path: str, topo: spatial_pb2.Topology,
              fields: list[vector_pb2.Vector64] | None = None,
              region_array: str = REGION_ARRAY) -> None:
    """Write a Topology (+ optional nodal Vector64 fields) as legacy ASCII .vtk."""
    from .core import topo_nodes
    nodes = topo_nodes(topo)
    types, ids, conn = topo_elements(topo, "cells")
    n_pts, ndim = nodes.shape
    if ndim != 3:
        raise XferError(f"legacy .vtk writer supports 3-D topologies (ndim={ndim})")
    n_cells = len(conn)

    lines: list[str] = []
    ap = lines.append
    ap("# vtk DataFile Version 3.0")
    ap(topo.name or os.path.splitext(os.path.basename(path))[0])
    ap("ASCII")
    ap("DATASET UNSTRUCTURED_GRID")
    ap(f"POINTS {n_pts} double")
    for row in nodes:
        ap(" ".join(_fmt(v) for v in row))
    ap(f"CELLS {n_cells}")
    for c in conn:
        ap(str(len(c)) + " " + " ".join(str(int(i)) for i in c))
    ap(f"CELL_TYPES {n_cells}")
    for t in types:
        ap(str(xc_to_vtk(int(t))))

    if fields:
        ap(f"POINT_DATA {n_pts}")
        for f in fields:
            vals = field_values(f)
            c = int(f.components) if f.components else 1
            if vals.shape[0] != n_pts:
                raise XferError(
                    f"field '{f.name}' has {vals.shape[0]} nodes; topology has {n_pts}")
            if c == 3:
                ap(f"VECTORS {f.name} double")
            else:
                ap(f"SCALARS {f.name} double {c}")
                ap("LOOKUP_TABLE default")
            for row in vals:
                ap(" ".join(_fmt(v) for v in row))

    ap(f"CELL_DATA {n_cells}")
    ap(f"SCALARS {region_array} int 1")
    ap("LOOKUP_TABLE default")
    for i in ids:
        ap(str(int(i)))

    with open(path, "w") as fout:
        fout.write("\n".join(lines) + "\n")


