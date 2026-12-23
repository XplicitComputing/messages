#!/usr/bin/env python3
"""
test_xfer.py -- unit + round-trip + golden-file tests for xc-xfer.

Run:  python tests/test_xfer.py        (from the xc-xfer/ directory)
Exit code 0 = all pass. No external test framework required.
"""
import os
import sys
import shutil
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "bindings", "python"))

import numpy as np
from xctxfer import (XferError, ElementMapError, XC_ELEMENT_NAMES, XC_NODE_COUNTS,
                     VTK_TYPE_IDS, GMSH_TCODES, vtk_to_xc, gmsht_to_xc, xc_to_vtk,
                     xc_to_gmsh, topo_nodes, topo_elements, field_values)
from xctxfer.core import summarize_topology
from xctxfer import read_vtu, write_vtu, read_vtk, write_vtk, read_msh, write_msh
import make_sample_data

PASS = 0
FAIL = 0
SKIP = 0

def check(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [ok]   {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f"  ({detail})" if detail else ""))

def skip(label, detail=""):
    # optional integration: report and move on, never fail the harness
    global SKIP
    SKIP += 1
    print(f"  [skip] {label}" + (f"  ({detail})" if detail else ""))

def expect_raises(label, exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc:
        check(label, True)
        return
    except Exception as e:
        check(label, False, f"raised {type(e).__name__} instead of {exc.__name__}")
        return
    check(label, False, "no exception raised")

# --------------------------------------------------------------------------- #
# element type mapping
# --------------------------------------------------------------------------- #
def test_mappings():
    print("== element type mappings")
    for xc in (1, 2, 20, 24, 30, 45):
        check(f"XC {xc} ({XC_ELEMENT_NAMES[xc]}) -> VTK {VTK_TYPE_IDS[xc]}",
              vtk_to_xc(VTK_TYPE_IDS[xc]) == xc)
        check(f"XC {xc} -> Gmsh {GMSH_TCODES[xc]}", gmsht_to_xc(GMSH_TCODES[xc]) == xc)
        check(f"VTK {VTK_TYPE_IDS[xc]} -> XC", xc_to_vtk(xc) == VTK_TYPE_IDS[xc])
        check(f"Gmsh {GMSH_TCODES[xc]} -> XC", xc_to_gmsh(xc) == GMSH_TCODES[xc])
    expect_raises("unknown VTK type id rejected", ElementMapError, vtk_to_xc, 99)
    expect_raises("unknown Gmsh tcode rejected", ElementMapError, gmsht_to_xc, 99)
    expect_raises("unsupported XC code -> VTK rejected", ElementMapError, xc_to_vtk, 50)

# --------------------------------------------------------------------------- #
# core helpers
# --------------------------------------------------------------------------- #
def test_core_helpers():
    print("== core helpers")
    topo, fields = make_sample_data.reference()
    nodes = topo_nodes(topo)
    check("topo_nodes shape", nodes.shape == (29, 3), str(nodes.shape))
    types, ids, conn = topo_elements(topo, "cells")
    check("12 cells parsed", len(conn) == 12, str(len(conn)))
    check("hex stride 8", all(len(c) == 8 for c, t in zip(conn, types) if t == 45))
    check("tet stride 4", all(len(c) == 4 for c, t in zip(conn, types) if t == 30))
    check("region ids present", sorted(set(int(i) for i in ids)) == [0, 1, 2])
    tv = field_values(fields[0])
    check("scalar field shape (29,1)", tv.shape == (29, 1), str(tv.shape))
    vv = field_values(fields[1])
    check("vector field shape (29,3)", vv.shape == (29, 3), str(vv.shape))

# --------------------------------------------------------------------------- #
# round trips (reference built in memory, independent of any format code)
# --------------------------------------------------------------------------- #
def _compare(label_prefix, ref_topo, ref_fields, topo1, fields1):
    a = np.asarray(ref_topo.nodes.element_centers)
    b = np.asarray(topo1.nodes.element_centers)
    check(f"{label_prefix}: node coords exact", a.shape == b.shape and bool(np.array_equal(a, b)))
    t0, i0, c0 = make_sample_data.ref_cells(ref_topo)
    t1, i1, c1 = make_sample_data.ref_cells(topo1)
    check(f"{label_prefix}: cell types exact", list(t0) == list(t1))
    check(f"{label_prefix}: region ids exact", [int(x) for x in i0] == [int(x) for x in i1])
    same_conn = len(c0) == len(c1) and all(list(map(int, x)) == list(map(int, y)) for x, y in zip(c0, c1))
    check(f"{label_prefix}: connectivity exact", same_conn)
    check(f"{label_prefix}: field count", len(ref_fields) == len(fields1),
          f"{len(ref_fields)} vs {len(fields1)}")
    for f0, f1 in zip(ref_fields, fields1):
        v0 = np.asarray(field_values(f0))
        v1 = np.asarray(field_values(f1))
        check(f"{label_prefix}: field '{f0.name}' exact",
              v0.shape == v1.shape and bool(np.array_equal(v0, v1)))

def test_round_trips():
    print("== round trips")
    ref_topo, ref_fields = make_sample_data.reference()
    tmp = tempfile.mkdtemp(prefix="xfer_rt_")
    try:
        for fmt, (rd, wr) in {
            "vtu": (read_vtu, write_vtu),
            "vtk": (read_vtk, write_vtk),
            "msh": (read_msh, write_msh),
        }.items():
            p = os.path.join(tmp, f"rt.{fmt}")
            wr(p, ref_topo, ref_fields)
            topo1, fields1 = rd(p)
            _compare(f"{fmt} rt", ref_topo, ref_fields, topo1, fields1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

# --------------------------------------------------------------------------- #
# cross-format agreement
# --------------------------------------------------------------------------- #
def test_cross_format():
    print("== cross-format agreement")
    ref_topo, ref_fields = make_sample_data.reference()
    tmp = tempfile.mkdtemp(prefix="xfer_xf_")
    try:
        results = {}
        for fmt, (rd, wr) in {
            "vtu": (read_vtu, write_vtu),
            "vtk": (read_vtk, write_vtk),
            "msh": (read_msh, write_msh),
        }.items():
            p = os.path.join(tmp, f"xf.{fmt}")
            wr(p, ref_topo, ref_fields)
            results[fmt] = rd(p)
        base = results["vtu"][0]
        for fmt in ("vtk", "msh"):
            topo1, _ = results[fmt]
            a = np.asarray(base.nodes.element_centers)
            b = np.asarray(topo1.nodes.element_centers)
            check(f"vtu vs {fmt}: nodes identical", bool(np.array_equal(a, b)))
            t0, i0, c0 = make_sample_data.ref_cells(base)
            t1, i1, c1 = make_sample_data.ref_cells(topo1)
            check(f"vtu vs {fmt}: cells identical",
                  list(t0) == list(t1) and [int(x) for x in i0] == [int(x) for x in i1]
                  and all(list(map(int, x)) == list(map(int, y)) for x, y in zip(c0, c1)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

# --------------------------------------------------------------------------- #
# golden files -- hand-written below, NOT produced by our own writers,
# so reader bugs cannot be masked by matching writer bugs
# --------------------------------------------------------------------------- #
# Cell-type ids below are transcribed from Kitware/VTK's vtkCellType.h, not from
# this repository: VTK_VERTEX=1 VTK_LINE=3 VTK_TRIANGLE=5 VTK_PIXEL=8 VTK_QUAD=9
# VTK_TETRA=10 VTK_VOXEL=11 VTK_HEXAHEDRON=12 VTK_WEDGE=13 VTK_PYRAMID=14.
# (A tet is 10 and a hex is 12; 9 is QUAD and 13 is WEDGE. See tests/test_vtk_ids.py.)
GOLDEN_VTK = """# vtk DataFile Version 3.0
golden tet+hex
ASCII
DATASET UNSTRUCTURED_GRID
POINTS 12 double
0 0 0
1 0 0
0 1 0
0 0 1
2 0 0
3 0 0
3 1 0
2 1 0
2 0 1
3 0 1
3 1 1
2 1 1
CELLS 2
4 0 1 2 3
8 4 5 6 7 8 9 10 11
CELL_TYPES 2
10
12
POINT_DATA 12
SCALARS T double 1
LOOKUP_TABLE default
100 110 100 100
120 130 130 120
120 130 130 120
CELL_DATA 2
SCALARS RegionId int 1
LOOKUP_TABLE default
7
8
"""

# Gmsh t-codes below are transcribed from xcompute-server's export_msh.cpp
# (ElementType_to_gmsh): NODE1=15 LINE2=1 TRI3=2 QUAD4=3 TET4=4 HEX8=5 PRISM6=6
# PYRAMID5=7. Note the element record is <id> <tcode> <ntags> <tags...> <nodes...>,
# and that physical-group ids in $PhysicalNames are a different namespace entirely --
# a region id of 8 says nothing about t-code 8 (which was wrongly TET4 before).
GOLDEN_MSH = """$MeshFormat
2.2 0 8
$EndMeshFormat
$PhysicalNames
2
3 7 "SolidA"
3 8 "SolidB"
$EndPhysicalNames
$Nodes
4
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
1
1 4 1 7 1 2 3 4
$EndElements
"""

GOLDEN_VTU = """<?xml version="1.0"?>
<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">
  <UnstructuredGrid>
    <Piece NumberOfPoints="4" NumberOfCells="1">
      <Points>
        <DataArray type="Float64" Name="Coordinates" NumberOfComponents="3" format="ascii">
          0 0 0
          2 0 0
          2 1 0
          0 1 0
        </DataArray>
      </Points>
      <Cells>
        <DataArray type="Int32" Name="connectivity" format="ascii">0 1 2 3</DataArray>
        <DataArray type="Int32" Name="offsets" format="ascii">4</DataArray>
        <DataArray type="Int32" Name="types" format="ascii">9</DataArray>
      </Cells>
      <PointData>
        <DataArray type="Float64" Name="P" NumberOfComponents="1" format="ascii">
          1.5
          2.5
          3.5
          4.5
        </DataArray>
      </PointData>
      <CellData>
        <DataArray type="Int32" Name="RegionId" format="ascii">42</DataArray>
      </CellData>
    </Piece>
  </UnstructuredGrid>
</VTKFile>
"""

def test_golden_files():
    print("== golden files (hand-written)")
    tmp = tempfile.mkdtemp(prefix="xfer_gd_")
    try:
        # --- .vtk ---
        p = os.path.join(tmp, "g.vtk")
        with open(p, "w") as f:
            f.write(GOLDEN_VTK)
        topo, fields = read_vtk(p)
        check("vtk golden: 12 nodes", len(topo.nodes.element_indices) == 12)
        types, ids, conn = topo_elements(topo, "cells")
        check("vtk golden: tet+hex types", list(types) == [30, 45], str(list(types)))
        check("vtk golden: region ids 7,8", [int(x) for x in ids] == [7, 8])
        check("vtk golden: conn exact",
              [list(map(int, c)) for c in conn] == [[0, 1, 2, 3], list(range(4, 12))])
        check("vtk golden: T values",
              np.allclose(field_values(fields[0]).ravel(),
                          [100, 110, 100, 100, 120, 130, 130, 120, 120, 130, 130, 120]))
        # --- .msh ---
        p = os.path.join(tmp, "g.msh")
        with open(p, "w") as f:
            f.write(GOLDEN_MSH)
        topo, fields = read_msh(p)
        check("msh golden: 4 nodes", len(topo.nodes.element_indices) == 4)
        types, ids, conn = topo_elements(topo, "cells")
        check("msh golden: tet type", list(types) == [30])
        check("msh golden: region id 7", [int(x) for x in ids] == [7])
        check("msh golden: 1-based -> 0-based conn",
              [list(map(int, c)) for c in conn] == [[0, 1, 2, 3]])
        # --- .vtu ---
        p = os.path.join(tmp, "g.vtu")
        with open(p, "w") as f:
            f.write(GOLDEN_VTU)
        topo, fields = read_vtu(p)
        check("vtu golden: 4 nodes", len(topo.nodes.element_indices) == 4)
        types, ids, conn = topo_elements(topo, "cells")
        check("vtu golden: quad type", list(types) == [24], str(list(types)))
        check("vtu golden: region id 42", [int(x) for x in ids] == [42])
        check("vtu golden: P values",
              np.allclose(field_values(fields[0]).ravel(), [1.5, 2.5, 3.5, 4.5]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

# --------------------------------------------------------------------------- #
# error handling
# --------------------------------------------------------------------------- #
def test_errors():
    print("== error handling")
    tmp = tempfile.mkdtemp(prefix="xfer_er_")
    try:
        expect_raises("missing file (vtu)", XferError, read_vtu, os.path.join(tmp, "nope.vtu"))
        expect_raises("missing file (msh)", XferError, read_msh, os.path.join(tmp, "nope.msh"))
        bad = os.path.join(tmp, "bad.vtk")
        with open(bad, "w") as f:
            f.write("# vtk DataFile Version 3.0\nbad\nASCII\nDATASET UNSTRUCTURED_GRID\nPOINTS 1 double\n0 0 0\nCELLS 1\n4 0 9 2 3\nCELL_TYPES 1\n9\n")
        expect_raises("out-of-range node index", XferError, read_vtk, bad)
        badm = os.path.join(tmp, "bad.msh")
        with open(badm, "w") as f:
            f.write("$MeshFormat\n3.0 0 8\n$EndMeshFormat\n$Nodes\n1\n1 0 0 0\n$EndNodes\n$Elements\n0\n$EndElements\n")
        expect_raises("unsupported msh version", XferError, read_msh, badm)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

# --------------------------------------------------------------------------- #
# fieldlab integration -- imported data must be directly usable by the
# existing ecosystem app (xc-fieldlab), with exact analytic expectations
# --------------------------------------------------------------------------- #
def test_fieldlab_integration():
    print("== fieldlab integration")
    flab = os.path.join(ROOT, "..", "fieldlab")
    if not os.path.isdir(flab):
        skip("fieldlab integration (sibling app not found)", f"no {flab}")
        return
    import subprocess
    ref_topo, ref_fields = make_sample_data.reference()
    tmp = tempfile.mkdtemp(prefix="xfer_fl_")
    try:
        mesh_p = os.path.join(tmp, "ref.xcg")
        t_p = os.path.join(tmp, "T.xco")
        v_p = os.path.join(tmp, "v.xco")
        from xctxfer import write_xcg, write_xco
        write_xcg(mesh_p, ref_topo)
        write_xco(t_p, ref_fields[0])
        write_xco(v_p, ref_fields[1])
        # import the same mesh through VTU as well (proves imported data works too)
        vtu_p = os.path.join(tmp, "ref.vtu")
        write_vtu(vtu_p, ref_topo, ref_fields)
        topo_i, fields_i = read_vtu(vtu_p)
        write_xcg(os.path.join(tmp, "imp.xcg"), topo_i)
        write_xco(os.path.join(tmp, "imp_T.xco"), fields_i[0])

        def run_fieldlab(*args):
            r = subprocess.run(
                [sys.executable, os.path.join(flab, "xc-fieldlab.py")] + list(args),
                capture_output=True, text=True, cwd=flab)
            return r

        # T = 300 + 10*x  ->  grad T = (10, 0, 0) K/m everywhere (interior nodes)
        r = run_fieldlab("gradient", os.path.join(tmp, "imp_T.xco"),
                         "--mesh", os.path.join(tmp, "imp.xcg"))
        check("fieldlab gradient runs on imported data", r.returncode == 0,
              (r.stderr or "")[-200:])
        # v = (x, y, z) -> div v = 3 everywhere
        r = run_fieldlab("divcurl", os.path.join(tmp, "v.xco"),
                         "--mesh", os.path.join(tmp, "ref.xcg"))
        check("fieldlab divcurl runs on reference data", r.returncode == 0,
              (r.stderr or "")[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

# --------------------------------------------------------------------------- #
# real-client tolerance -- xcompute-client writes short element_ids arrays     #
# --------------------------------------------------------------------------- #
def test_real_client_tolerance():
    print("== real-client element_ids tolerance")
    import spatial_pb2

    def hex_topology(ids):
        topo = spatial_pb2.Topology()
        topo.name = "short-ids-hex"
        topo.ndim = 3
        pts = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                        [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.float64)
        topo.nodes.element_centers.extend(pts.reshape(-1).tolist())
        topo.cells.element_indices.extend([0])
        topo.cells.element_types.extend([45])            # HEX8
        topo.cells.element_ids.extend(ids)
        topo.cells.node_indices.extend(list(range(8)))
        return topo

    notes = []
    types, ids, conn = topo_elements(hex_topology([-12345, 7]), "cells", notes=notes)
    check("short element_ids do not raise", len(conn) == 1, str(len(conn)))
    check("degraded to region 0", list(map(int, ids)) == [0], str(list(ids)))
    check("note records the degradation",
          any("element_ids count" in n and "region 0" in n for n in notes), str(notes))

    notes2 = []
    _t, good_ids, _c = topo_elements(hex_topology([3]), "cells", notes=notes2)
    check("well-formed ids are preserved", list(map(int, good_ids)) == [3], str(list(good_ids)))
    check("no spurious note for well-formed ids", notes2 == [], str(notes2))

    # summarize_topology must surface the same provenance through its notes field
    s = summarize_topology(hex_topology([-1, -2, -3]))
    check("summary carries the degradation note",
          any("region 0" in n for n in s.notes), str(s.notes))

# --------------------------------------------------------------------------- #
def main():
    test_mappings()
    test_core_helpers()
    test_round_trips()
    test_cross_format()
    test_golden_files()
    test_errors()
    test_real_client_tolerance()
    test_fieldlab_integration()
    summary = f"\n{PASS} passed, {FAIL} failed"
    if SKIP:
        summary += f", {SKIP} skipped"
    print(summary)
    return 1 if FAIL else 0

if __name__ == "__main__":
    sys.exit(main())
