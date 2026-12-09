#!/usr/bin/env python3
"""
make_sample_data -- generate demo/test XC-Messages data for xc-fieldlab.

Produces (in the output directory, default ./data):
  cube_tet.xcg   unit cube in mm (1000 local units), Delaunay TET4 cells,
                 mesh_control.length_units = 2 (mm)
  cube_hex.xcg   unit cube in m (SI default path: no control block), one HEX8
  linear_T.xco   T = 300 + 10x + 20y + 30z  [K]      (x,y,z in SI meters)
  uniform_v.xco  v = (1, 2, 3)               [m/s]
  rotation_v.xco v = w x r, w = (0,0,5)      [m/s]   (div-free, curl = 2w)
  linear_v.xco   v = (x, 0, 0)               [m/s]   (div = 1 -> net flux = V)

All fields are nodal and linear in space, so every xc-fieldlab operator has
an exact analytical answer to check against.
"""
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "bindings", "python"))

import numpy as np
from scipy.spatial import Delaunay

import spatial_pb2
import vector_pb2

TET4 = 30  # element_types.h
HEX8 = 45  # element_types.h

# the eight cube corners in the standard HEX8 vertex convention
# (0-3: bottom face CCW, 4-7: top face), shared by both meshes
CORNERS = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                    [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.float64)


def _write(path, msg):
    with open(path, "wb") as fout:
        fout.write(msg.SerializeToString())
    print(f"wrote {path} ({os.path.getsize(path)} bytes)")


def make_cube_tet(path, size=1000.0):
    """Unit cube in local mm, tetrahedralized with scipy's Delaunay."""
    pts = CORNERS * size  # [local units]
    tri = Delaunay(pts)
    cells = np.asarray(tri.simplices, dtype=np.int64)
    # sanity: the tetrahedralization must fill the cube exactly
    vol = sum(abs(np.linalg.det(np.column_stack([pts[r[1]] - pts[r[0]],
                                                 pts[r[2]] - pts[r[0]],
                                                 pts[r[3]] - pts[r[0]]]))) / 6.0
            for r in cells)
    assert abs(vol - size ** 3) / size ** 3 < 1e-9, f"tet volume {vol} != {size**3}"
    topo = spatial_pb2.Topology()
    topo.name = "sample-cube-tet"
    topo.ndim = 3
    topo.basis = 0
    topo.nodes.element_centers.extend(pts.reshape(-1).tolist())
    topo.nodes.element_indices.extend(range(8))
    topo.cells.element_indices.extend(range(len(cells)))
    topo.cells.element_types.extend([TET4] * len(cells))
    topo.cells.element_ids.extend([0] * len(cells))
    topo.cells.node_indices.extend(cells.reshape(-1).tolist())
    topo.mesh_control.length_units = 2  # mm
    _write(path, topo)
    return len(cells)


def make_cube_hex(path, size=1.0):
    """Unit cube in meters as a single HEX8 cell (SI default length units)."""
    pts = CORNERS * size  # [m]
    topo = spatial_pb2.Topology()
    topo.name = "sample-cube-hex"
    topo.ndim = 3
    topo.basis = 0
    topo.nodes.element_centers.extend(pts.reshape(-1).tolist())
    topo.nodes.element_indices.extend(range(8))
    topo.cells.element_indices.extend([0])
    topo.cells.element_types.extend([HEX8])
    topo.cells.element_ids.extend([0])
    topo.cells.node_indices.extend([0, 1, 2, 3, 4, 5, 6, 7])
    _write(path, topo)


def make_field(path, name, units, values):
    """values: (N, C) per-node interleaved."""
    msg = vector_pb2.Vector64()
    msg.name = name
    msg.components = int(values.shape[1])
    msg.units = units
    msg.interleaved = True
    msg.size_hint.extend([int(values.shape[0]), int(values.shape[1])])
    msg.values.extend(np.asarray(values, dtype=np.float64).reshape(-1).tolist())
    _write(path, msg)


def make_all(outdir="data", tet_size_mm=1000.0, hex_size_m=1.0):
    os.makedirs(outdir, exist_ok=True)
    n_tet = make_cube_tet(os.path.join(outdir, "cube_tet.xcg"), size=tet_size_mm)
    make_cube_hex(os.path.join(outdir, "cube_hex.xcg"), size=hex_size_m)
    # both cubes must span the same SI volume for one field file to serve both
    assert abs(tet_size_mm * 1e-3 - hex_size_m) < 1e-12
    xs = CORNERS * (tet_size_mm * 1e-3)  # corner positions in SI meters [m]
    T = 300.0 + 10 * xs[:, 0] + 20 * xs[:, 1] + 30 * xs[:, 2]  # [K]
    make_field(os.path.join(outdir, "linear_T.xco"), "Temperature|Value", "K", T.reshape(-1, 1))
    make_field(os.path.join(outdir, "uniform_v.xco"), "Velocity|Value", "m/s",
               np.tile([1.0, 2.0, 3.0], (8, 1)))
    w = np.array([0.0, 0.0, 5.0])  # [1/s]
    make_field(os.path.join(outdir, "rotation_v.xco"), "Velocity|Value", "m/s",
               np.cross(w, xs))
    make_field(os.path.join(outdir, "linear_v.xco"), "Velocity|Value", "m/s",
               np.column_stack([xs[:, 0], np.zeros(8), np.zeros(8)]))
    print(f"sample data complete: {n_tet} tets in cube_tet.xcg")


if __name__ == "__main__":
    make_all(sys.argv[1] if len(sys.argv) > 1 else "data")
