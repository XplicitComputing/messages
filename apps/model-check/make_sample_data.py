#!/usr/bin/env python3
"""
make_sample_data.py -- generate the xc-modelqa sample data set.

Writes to ./data:
  clean_system.xcs      well-formed system (passes with zero findings)
  clean_geometry.xcg    unit-cube HEX8 mesh, grid_control in meters (consistent)
  broken_system.xcs     one of each defect class (see xcmq/demo.py)
  length_mismatch.xcs   system in meters referencing an inch-based geometry
  mm_geometry.xcg       12-inch cube HEX8 mesh, grid_control in inches
  assumed_si.xcs        no explicit length units; references the inch geometry

Regenerate any time:  python3 make_sample_data.py
"""
import os
import sys

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(APP_ROOT, "bindings", "python"))
sys.path.insert(0, APP_ROOT)

import spatial_pb2  # noqa: E402
from xcmq.demo import make_broken_system, make_clean_system  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

HEX8 = 45  # element type code (see xcompute-server documentation)


def make_hex8_geometry(name: str, size: float, length_units: int) -> spatial_pb2.Topology:
    """A single HEX8 cell on [0, size]^3 in the given local length units."""
    topo = spatial_pb2.Topology()
    topo.name = name
    topo.ndim = 3
    # 8 nodes of the cube (local length units; SI conversion happens downstream)
    h = size / 2.0
    coords = []
    for z in (0.0, size):
        for y in (0.0, size):
            for x in (0.0, size):
                coords.extend([x, y, z])
    nodes = topo.nodes
    nodes.element_indices.extend(range(8))
    nodes.element_types.extend([1] * 8)  # NODE1
    nodes.node_indices.extend(range(8))
    nodes.element_centers.extend(coords)
    cell = topo.cells
    cell.element_indices.append(0)
    cell.element_types.append(HEX8)
    cell.element_ids.append(0)
    cell.node_indices.extend(range(8))
    gc = topo.grid_control
    gc.size.extend([2, 2, 2])
    gc.length_units = length_units
    b = topo.grid_control.bounds
    b.dims = 3
    b.min.extend([0.0, 0.0, 0.0])
    b.max.extend([size, size, size])
    b.is_set = True
    return topo


def main() -> int:
    os.makedirs(DATA, exist_ok=True)

    # clean system + consistent geometry (meters on both sides)
    clean = make_clean_system()
    clean.referenced_files.append("clean_geometry.xcg")
    with open(os.path.join(DATA, "clean_system.xcs"), "wb") as fout:
        fout.write(clean.SerializeToString())
    geo_m = make_hex8_geometry("clean_geometry", 1.0, length_units=2)  # m
    with open(os.path.join(DATA, "clean_geometry.xcg"), "wb") as fout:
        fout.write(geo_m.SerializeToString())

    # broken system + a deliberately missing reference (for --check-files)
    broken = make_broken_system()
    broken.referenced_files.append("missing_geometry.xcg")
    with open(os.path.join(DATA, "broken_system.xcs"), "wb") as fout:
        fout.write(broken.SerializeToString())

    # length-unit mismatch: system says meters, geometry says inches
    mm = make_clean_system()
    mm.meta.name = "length_mismatch"
    mm.couplings[0].source_system = "length_mismatch"
    mm.referenced_files.append("mm_geometry.xcg")
    with open(os.path.join(DATA, "length_mismatch.xcs"), "wb") as fout:
        fout.write(mm.SerializeToString())
    geo_in = make_hex8_geometry("mm_geometry", 12.0, length_units=4)  # in
    with open(os.path.join(DATA, "mm_geometry.xcg"), "wb") as fout:
        fout.write(geo_in.SerializeToString())

    # assumed-SI system referencing the inch geometry (M304 via assumption path)
    si = make_clean_system()
    si.meta.name = "assumed_si"
    si.couplings[0].source_system = "assumed_si"
    si.meta.length_units = 0  # proto3 default: ambiguous, SI assumed
    si.referenced_files.append("mm_geometry.xcg")
    with open(os.path.join(DATA, "assumed_si.xcs"), "wb") as fout:
        fout.write(si.SerializeToString())

    for f in sorted(os.listdir(DATA)):
        p = os.path.join(DATA, f)
        print(f"wrote {p} ({os.path.getsize(p)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())