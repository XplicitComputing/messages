#!/usr/bin/env python3
"""
make_sample_data -- reference mesh + fields for xc-xfer.

The reference is a mixed HEX8/TET4 topology with three cell regions and two
nodal fields, built in memory (independent of any reader/writer code):

  * 2x2x2 hex grid over the unit cube [0,1]^3 m  (8 HEX8 cells)
      - cell region id 0: x < 0.5 half;  region id 1: x >= 0.5 half
  * square-pyramid cap on the top face, apex (0.5, 0.5, 2), split into
    4 TET4 cells through a base-center node   (cell region id 2)
  * field 'T' [K]   : T = 300 + 10 x          (linear; grad T = (10,0,0) K/m)
  * field 'v' [m/s] : v = (x, y, z)           (div v = 3 1/m)

Totals: 29 nodes, 8 hexes + 4 tets. All coordinates in SI meters.
"""
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "bindings", "python"))

import numpy as np  # noqa: E402

import spatial_pb2  # noqa: E402
import vector_pb2   # noqa: E402

HEX8 = 45  # element_types.h
TET4 = 30  # element_types.h


def _hex_corner(i: int, j: int, k: int) -> int:
    """Node index of the grid node at (i/2, j/2, k/2), i,j,k in 0..2."""
    return i + 3 * j + 9 * k


def reference() -> tuple[spatial_pb2.Topology, list[vector_pb2.Vector64]]:
    """Build the reference Topology and its nodal fields in memory."""
    topo = spatial_pb2.Topology()
    topo.name = "xc-xfer-reference"
    topo.ndim = 3
    topo.basis = 0

    # -- nodes: 3x3x3 grid + pyramid apex + base center ------------------- #
    pts = []
    for k in range(3):
        for j in range(3):
            for i in range(3):
                pts.append([i / 2.0, j / 2.0, k / 2.0])
    apex = len(pts)
    pts.append([0.5, 0.5, 2.0])
    center = len(pts)
    pts.append([0.5, 0.5, 1.0])
    pts = np.asarray(pts, dtype=np.float64)          # (29, 3) [m]
    topo.nodes.element_centers.extend(pts.reshape(-1).tolist())
    topo.nodes.element_indices.extend(range(len(pts)))

    # -- cells: 8 hexes ---------------------------------------------------- #
    b0 = _hex_corner(0, 0, 2)   # base corners of the top face (z = 1 m)
    b1 = _hex_corner(2, 0, 2)
    b2 = _hex_corner(2, 2, 2)
    b3 = _hex_corner(0, 2, 2)
    for K in range(2):
        for J in range(2):
            for I in range(2):
                # cell (I,J,K) spans nodes I..I+1 on each axis (node i sits at x = i/2)
                # generated order: (0,0,0)(1,0,0)(0,1,0)(1,1,0)(0,0,1)(1,0,1)(0,1,1)(1,1,1)
                raw = [_hex_corner(I + di, J + dj, K + dk)
                       for dk in (0, 1) for dj in (0, 1) for di in (0, 1)]
                # XC HEX8 order: (0,0,0)(1,0,0)(1,1,0)(0,1,0)(0,0,1)(1,0,1)(1,1,1)(0,1,1)
                conn = [raw[0], raw[1], raw[3], raw[2], raw[4], raw[5], raw[7], raw[6]]
                topo.cells.element_indices.append(len(topo.cells.element_indices))
                topo.cells.element_types.append(HEX8)
                topo.cells.element_ids.append(0 if I == 0 else 1)  # x-half region
                topo.cells.node_indices.extend(conn)

    # -- cells: 4 tets of the pyramid cap ---------------------------------- #
    base = (b0, b1, b2, b3)
    for m in range(4):
        conn = [apex, center, base[m], base[(m + 1) % 4]]
        topo.cells.element_indices.append(len(topo.cells.element_indices))
        topo.cells.element_types.append(TET4)
        topo.cells.element_ids.append(2)
        topo.cells.node_indices.extend(conn)

    # -- fields (nodal, per-node interleaved) ------------------------------ #
    x = pts[:, 0]  # [m]
    t_msg = vector_pb2.Vector64()
    t_msg.name = "T"
    t_msg.components = 1
    t_msg.units = "K"
    t_msg.interleaved = True
    t_msg.size_hint.extend([len(pts), 1])
    t_msg.values.extend((300.0 + 10.0 * x).tolist())

    v_msg = vector_pb2.Vector64()
    v_msg.name = "v"
    v_msg.components = 3
    v_msg.units = "m/s"
    v_msg.interleaved = True
    v_msg.size_hint.extend([len(pts), 3])
    v_msg.values.extend(pts.reshape(-1).tolist())

    return topo, [t_msg, v_msg]


def ref_cells(topo: spatial_pb2.Topology):
    """Parse the topology's cells into (types, ids, conn-list) for comparison."""
    from xctxfer.core import topo_elements
    return topo_elements(topo, "cells")


def make_all(outdir: str) -> None:
    """Write the reference as .xcg + one .xco per field into outdir."""
    os.makedirs(outdir, exist_ok=True)
    topo, fields = reference()
    with open(os.path.join(outdir, "ref.xcg"), "wb") as fout:
        fout.write(topo.SerializeToString())
    print(f"wrote {os.path.join(outdir, 'ref.xcg')} "
          f"({len(topo.nodes.element_indices)} nodes, "
          f"{len(topo.cells.element_indices)} cells)")
    for f in fields:
        p = os.path.join(outdir, f"{f.name}.xco")
        with open(p, "wb") as fout:
            fout.write(f.SerializeToString())
        print(f"wrote {p} (components={f.components}, values={len(f.values)})")


if __name__ == "__main__":
    make_all(sys.argv[1] if len(sys.argv) > 1 else os.path.join(_ROOT, "data"))