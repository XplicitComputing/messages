#!/usr/bin/env python3
"""
test_element_type_tables -- pin XC's VTK and Gmsh type codes to their authorities.

Why this file exists: a round-trip test cannot catch a wrong mapping table, because the
writer and the reader share it. xc-xfer wrote VTK 13 for hexahedra (VTK_WEDGE) and Gmsh
9 for them too (TRI6), while its own suite reported "cell types exact" -- self-consistent,
and wrong to every external consumer.

The expected values below are transcribed from the authorities named in each section, not
derived from this repository. If someone edits VTK_TYPE_IDS or GMSH_TCODES in core.py,
this fails.

  VTK   : Kitware/VTK Common/DataModel/vtkCellType.h
          VTK_VERTEX=1 VTK_LINE=3 VTK_TRIANGLE=5 VTK_PIXEL=8 VTK_QUAD=9
          VTK_TETRA=10 VTK_VOXEL=11 VTK_HEXAHEDRON=12 VTK_WEDGE=13 VTK_PYRAMID=14

  Gmsh  : xcompute-server Geometry/export_msh.cpp :: ElementType_to_gmsh -- stronger
          evidence than the manual, because it is what the platform emits AND reads back.
          NODE1=15 LINE2=1 TRI3=2 QUAD4=3 TET4=4 HEX8=5 PRISM6=6 PYRAMID5=7
"""

from __future__ import annotations

import os
import sys
import tempfile
import xml.etree.ElementTree as ET

_APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the xc-xfer root
sys.path.insert(0, _APP)
sys.path.insert(0, os.path.join(_APP, "bindings", "python"))

from xctxfer.core import (GMSH_TCODES, VTK_TYPE_IDS,  # noqa: E402
                          gmsht_to_xc, xc_to_gmsh, xc_to_vtk, vtk_to_xc)
import spatial_pb2  # noqa: E402

# transcribed from the authorities -- not from this repo
VTK_WANT = {1: 1, 2: 3, 20: 5, 24: 9, 30: 10, 35: 14, 40: 13, 45: 12}
GMSH_WANT = {1: 15, 2: 1, 20: 2, 24: 3, 30: 4, 35: 7, 40: 6, 45: 5}
NAMES = {1: "NODE1", 2: "LINE2", 20: "TRI3", 24: "QUAD4", 30: "TET4",
         35: "PYRAMID5", 40: "PRISM6", 45: "HEX8"}

# Face orderings transcribed from xcompute-server element.cpp :: decompose* at
# dimensionality 2. These pin FACE_TABLE in surface.py to the platform's own topology,
# so a future edit that reorders or reverses a face fails here instead of silently
# producing inside-out boundary triangles downstream.
SERVER_FACES = {
    "TET4":     [(0, 3, 2), (0, 2, 1), (1, 2, 3), (1, 3, 0)],
    "PYRAMID5": [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4), (0, 3, 2, 1)],
    "PRISM6":   [(0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (0, 3, 5, 2), (1, 2, 5, 4)],
    "HEX8":     [(0, 3, 2, 1), (0, 4, 7, 3), (0, 1, 5, 4),
                 (6, 2, 3, 7), (6, 7, 4, 5), (6, 5, 1, 2)],
}


def _same_cycle(a, b):
    """True when two loops are the same cyclic sequence -- a face has no first node."""
    n = len(a)
    return any(tuple(b[i:] + b[:i]) == tuple(a) for i in range(n))

FAILURES: list[str] = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILURES.append(label)


def test_vtk_table():
    print("== VTK_TYPE_IDS against vtkCellType.h")
    for xc, want in VTK_WANT.items():
        got = VTK_TYPE_IDS.get(xc)
        check(f"XC {xc} ({NAMES[xc]}) -> VTK {want}", got == want, f"got {got}")


def test_gmsh_table():
    print("== GMSH_TCODES against xcompute-server export_msh.cpp")
    for xc, want in GMSH_WANT.items():
        got = GMSH_TCODES.get(xc)
        check(f"XC {xc} ({NAMES[xc]}) -> Gmsh {want}", got == want, f"got {got}")


def test_inverses_are_consistent():
    print("== both mappings round-trip through their own inverses")
    for xc in VTK_WANT:
        check(f"{xc} vtk round trip", vtk_to_xc(xc_to_vtk(xc)) == xc)
        check(f"{xc} gmsh round trip", gmsht_to_xc(xc_to_gmsh(xc)) == xc)


def test_emitted_bytes_name_the_right_cells():
    """End-to-end proof: the files on disk must carry the authoritative ids."""
    print("== emitted file contents")
    topo = spatial_pb2.Topology()
    topo.name = "hex-and-tet"
    topo.ndim = 3
    pts = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
           [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
    topo.nodes.element_centers.extend([v for row in pts for v in row])
    topo.nodes.element_indices.extend(range(8))
    topo.cells.element_indices.append(0)
    topo.cells.element_types.append(45)              # HEX8
    topo.cells.node_indices.extend(list(range(8)))

    from xctxfer import read_vtu, write_msh, write_vtu
    with tempfile.TemporaryDirectory() as td:
        vtu = os.path.join(td, "t.vtu")
        write_vtu(vtu, topo)
        root = ET.parse(vtu).getroot()
        emitted = None
        for da in root.iter("DataArray"):
            if da.get("Name") == "types":
                emitted = [int(t) for t in (da.text or "").split()]
        check("HEX8 written as VTK_HEXAHEDRON(12), not WEDGE(13)",
              emitted == [12], f"got {emitted}")
        back, _ = read_vtu(vtu)
        check("reads back as HEX8", list(back.cells.element_types) == [45])

        msh = os.path.join(td, "t.msh")
        write_msh(msh, topo)
        # read only the $Elements block: its first line is a count, then one record per
        # element in the form <id> <tcode> <ntags> <tags...> <nodes...>
        body = open(msh).read().split("$Elements")[1].split("$EndElements")[0]
        records = [l.split() for l in body.strip().splitlines() if l.strip()]
        first = records[1]                      # records[0] is the element count
        check("HEX8 written as Gmsh tcode 5, not TRI6(9)",
              first[1] == "5", f"got {first[:3]}")


def test_face_tables_match_server_decompose():
    """FACE_TABLE must agree with Element::decompose* -- sets *and* winding."""
    print("== FACE_TABLE against xcompute-server decompose* (dim 2)")
    from xctxfer import surface as S
    for name, server_faces in SERVER_FACES.items():
        mine = list(S.FACE_TABLE[getattr(S, name)])
        check(f"{name} face count matches", len(mine) == len(server_faces),
              f"{len(mine)} vs {len(server_faces)}")
        used = [False] * len(server_faces)
        for mf in mine:
            hit = next((i for i, sf in enumerate(server_faces)
                        if not used[i] and _same_cycle(mf, sf)), None)
            if hit is None:
                check(f"{name} face {mf} found in server ordering with matching winding",
                      False, "no cyclic-equivalent server face")
            else:
                used[hit] = True
        leftover = [sf for i, sf in enumerate(server_faces) if not used[i]]
        if leftover:
            check(f"{name} every server face accounted for", False, str(leftover))


def main():
    test_vtk_table(); print()
    test_gmsh_table(); print()
    test_inverses_are_consistent(); print()
    test_face_tables_match_server_decompose(); print()
    test_emitted_bytes_name_the_right_cells(); print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        return 1
    print("ALL ELEMENT-TYPE TABLE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
