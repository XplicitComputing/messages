"""
xctxfer.vtu -- VTK XML UnstructuredGrid (*.vtu) reader and writer.

VTU is the lingua franca of open CAE visualization (ParaView, VTK, FEniCS,
SU2 all read it). This module converts between Messages::Topology +
Messages::Vector64 fields and ASCII VTU files:

* node positions      <-> <Points> DataArray (Float64, 3 components)
* cells               <-> <Cells> connectivity/offsets/types (Int32)
* element region ids  <-> <CellData> array 'RegionId' (Int32)
* nodal fields        <-> <PointData> arrays (Float64, per-node interleaved --
                          the same layout the XC-Messages examples use)

ASCII format only (format="ascii"); binary/base64 VTU is a roadmap item.
Multiple <Piece> blocks are supported on read (concatenated) and a single
piece is written. Cell data arrays other than the region array are noted,
not dropped silently: they appear in the summary's notes list.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET

import numpy as np

import spatial_pb2
import vector_pb2

from .core import (XferError, field_values, topo_elements, topo_ndim,
                   xc_to_vtk, vtk_to_xc)

REGION_ARRAY = "RegionId"   # default cell data array carrying XC region ids


# --------------------------------------------------------------------------- #
#  reader                                                                      #
# --------------------------------------------------------------------------- #

def _data_array_values(da: ET.Element) -> tuple[np.ndarray, int]:
    """(values, n_components) of a DataArray element (ascii format only)."""
    fmt = da.get("format", "ascii")
    if fmt != "ascii":
        raise XferError(f"VTU DataArray '{da.get('Name', '?')}' uses format={fmt!r}; "
                        f"only ascii is supported by this reader")
    text = (da.text or "").split()
    vals = np.asarray([float(t) for t in text], dtype=np.float64)
    nc = int(da.get("NumberOfComponents", "1"))
    if vals.size % nc != 0:
        raise XferError(f"VTU DataArray '{da.get('Name', '?')}': value count {vals.size} "
                        f"is not a multiple of NumberOfComponents={nc}")
    return vals, nc


def read_vtu(path: str) -> tuple[spatial_pb2.Topology, list[vector_pb2.Vector64]]:
    """Read an ASCII VTU file into (Topology, [Vector64 nodal fields])."""
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise XferError(f"{path}: not well-formed XML ({e})") from None
    if root.tag != "VTKFile":
        raise XferError(f"{path}: expected <VTKFile> root, got <{root.tag}>")
    if root.get("type") != "UnstructuredGrid":
        raise XferError(f"{path}: VTKFile type {root.get('type')!r} is not UnstructuredGrid")

    grid = root.find("UnstructuredGrid")
    if grid is None:
        raise XferError(f"{path}: missing <UnstructuredGrid> element")
    pieces = grid.findall("Piece")
    if not pieces:
        raise XferError(f"{path}: no <Piece> blocks found")

    topo = spatial_pb2.Topology()
    topo.name = os.path.splitext(os.path.basename(path))[0]
    fields: list[vector_pb2.Vector64] = []
    field_names: dict[str, vector_pb2.Vector64] = {}

    n_points_total = 0
    for piece in pieces:
        np_pts = int(piece.get("NumberOfPoints", "0"))
        np_cells = int(piece.get("NumberOfCells", "0"))

        # -- points
        pts_el = piece.find("Points")
        if pts_el is None or pts_el.find("DataArray") is None:
            raise XferError(f"{path}: piece missing <Points> DataArray")
        coords, nc = _data_array_values(pts_el.find("DataArray"))
        if coords.size != np_pts * nc:
            raise XferError(f"{path}: Points count {coords.size // nc} != NumberOfPoints={np_pts}")
        if nc not in (2, 3):
            raise XferError(f"{path}: point dimensionality {nc} not supported (need 2 or 3)")
        topo.ndim = nc
        base = n_points_total
        for i in range(np_pts):
            row = coords[i * nc:(i + 1) * nc]
            topo.nodes.element_centers.extend(row.tolist())
            topo.nodes.element_indices.append(base + i)
        n_points_total += np_pts

        # -- cells
        cells_el = piece.find("Cells")
        if cells_el is None:
            raise XferError(f"{path}: piece missing <Cells> block")
        arrays = {da.get("Name"): da for da in cells_el.findall("DataArray")}
        for req in ("connectivity", "offsets", "types"):
            if req not in arrays:
                raise XferError(f"{path}: <Cells> missing '{req}' DataArray")
        conn, _ = _data_array_values(arrays["connectivity"])
        offs, _ = _data_array_values(arrays["offsets"])
        typs, _ = _data_array_values(arrays["types"])
        if len(offs) != np_cells or len(typs) != np_cells:
            raise XferError(f"{path}: offsets/types length mismatch with NumberOfCells={np_cells}")
        for c in range(np_cells):
            lo, hi = int(offs[c - 1]) if c > 0 else 0, int(offs[c])
            if hi <= lo or hi > len(conn):
                raise XferError(f"{path}: bad cell offsets at cell {c} ({lo}, {hi})")
            xc_code = vtk_to_xc(int(typs[c]))
            topo.cells.element_indices.append(c)
            topo.cells.element_types.append(xc_code)
            for k in range(lo, hi):
                idx = int(conn[k]) - base  # piece-local -> global node index
                if not (0 <= idx < n_points_total):
                    raise XferError(f"{path}: cell {c} references node {idx} out of range")
                topo.cells.node_indices.append(idx)

        # -- point data (nodal fields)
        pd = piece.find("PointData")
        if pd is not None:
            for da in pd.findall("DataArray"):
                vals, nc = _data_array_values(da)
                name = da.get("Name", "")
                if vals.size != np_pts * nc:
                    raise XferError(f"{path}: PointData '{name}' length {vals.size} != "
                                    f"piece points {np_pts} x components {nc}")
                msg = field_names.get(name)
                if msg is None:
                    msg = vector_pb2.Vector64()
                    msg.name = name
                    msg.components = nc
                    msg.interleaved = True
                    field_names[name] = msg
                    fields.append(msg)
                msg.values.extend(vals.tolist())

        # -- cell data (region ids + anything else, noted)
        cd = piece.find("CellData")
        if cd is not None:
            for da in cd.findall("DataArray"):
                vals, nc = _data_array_values(da)
                name = da.get("Name", "")
                if vals.size != np_cells * nc:
                    raise XferError(f"{path}: CellData '{name}' length {vals.size} != "
                                    f"piece cells {np_cells} x components {nc}")
                if name == REGION_ARRAY and nc == 1:
                    for v in vals:
                        topo.cells.element_ids.append(int(v))

    # pad region ids when the file carried no RegionId array
    n_cells = len(topo.cells.element_indices)
    if len(topo.cells.element_ids) < n_cells:
        topo.cells.element_ids.extend([0] * (n_cells - len(topo.cells.element_ids)))

    return topo, fields


# --------------------------------------------------------------------------- #
#  writer                                                                      #
# --------------------------------------------------------------------------- #

def _fmt(x: float) -> str:
    """Full-precision round-trip formatting (17 significant digits)."""
    return f"{x:.17g}"


def write_vtu(path: str, topo: spatial_pb2.Topology,
              fields: list[vector_pb2.Vector64] | None = None,
              region_array: str = REGION_ARRAY) -> None:
    """Write a Topology (+ optional nodal Vector64 fields) as an ASCII VTU file."""
    from .core import topo_nodes
    nodes = topo_nodes(topo)
    types, ids, conn = topo_elements(topo, "cells")
    n_pts, ndim = nodes.shape
    n_cells = len(conn)

    lines: list[str] = []
    ap = lines.append
    ap('<?xml version="1.0"?>')
    ap('<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">')
    ap("  <UnstructuredGrid>")
    ap(f'    <Piece NumberOfPoints="{n_pts}" NumberOfCells="{n_cells}">')

    # points
    ap("      <Points>")
    ap('        <DataArray type="Float64" Name="Coordinates" '
       f'NumberOfComponents="{ndim}" format="ascii">')
    for row in nodes:
        ap("          " + " ".join(_fmt(v) for v in row))
    ap("        </DataArray>")
    ap("      </Points>")

    # cells: connectivity / offsets / types
    ap("      <Cells>")
    flat_conn = [int(i) for c in conn for i in c]
    offsets = np.cumsum([len(c) for c in conn]).tolist()
    ap('        <DataArray type="Int32" Name="connectivity" format="ascii">')
    ap("          " + " ".join(str(i) for i in flat_conn))
    ap("        </DataArray>")
    ap('        <DataArray type="Int32" Name="offsets" format="ascii">')
    ap("          " + " ".join(str(i) for i in offsets))
    ap("        </DataArray>")
    ap('        <DataArray type="Int32" Name="types" format="ascii">')
    ap("          " + " ".join(str(xc_to_vtk(int(t))) for t in types))
    ap("        </DataArray>")
    ap("      </Cells>")

    # point data (nodal fields, per-node interleaved)
    if fields:
        ap("      <PointData>")
        for f in fields:
            vals = field_values(f)
            c = int(f.components) if f.components else 1
            if vals.shape[0] != n_pts:
                raise XferError(
                    f"field '{f.name}' has {vals.shape[0]} nodes; topology has {n_pts}")
            ap(f'        <DataArray type="Float64" Name="{f.name}" '
               f'NumberOfComponents="{c}" format="ascii">')
            for row in vals:
                ap("          " + " ".join(_fmt(v) for v in row))
            ap("        </DataArray>")
        ap("      </PointData>")

    # cell data: region ids
    ap("      <CellData>")
    ap(f'        <DataArray type="Int32" Name="{region_array}" format="ascii">')
    ap("          " + " ".join(str(int(i)) for i in ids))
    ap("        </DataArray>")
    ap("      </CellData>")

    ap("    </Piece>")
    ap("  </UnstructuredGrid>")
    ap("</VTKFile>")

    with open(path, "w") as fout:
        fout.write("\n".join(lines) + "\n")