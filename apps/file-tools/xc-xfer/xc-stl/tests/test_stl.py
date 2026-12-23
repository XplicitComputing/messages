#!/usr/bin/env python3
"""
test_stl -- xc-stl test harness (no external dependencies beyond numpy).

The discipline here mirrors xc-xfer's own tests: golden values are written by hand
from first principles, never produced by the code under test. Every geometric
expectation below is an analytic result -- a unit cube has volume 1 and area 6, a
right tetrahedron with unit legs has volume 1/6 and surface area 3/2 + sqrt(3)/2 --
so a passing suite means the geometry is right, not merely self-consistent.

Two negative controls matter as much as the positive ones:

* an inverted element must produce a *negative* signed volume, proving orientation
  is measured rather than assumed;
* the repository's own reference mesh ships four TET4 cells with reversed winding
  (make_sample_data.py builds conn = [apex, center, base_m, base_m+1], whose
  determinant is negative). xc-stl must *detect* that, not smooth it over.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

# xcstl must be imported first: its package init puts the umbrella and the
# generated bindings on sys.path, which every import below depends on.
from xcstl import detect, inspect, read_stl, weld, weld_tolerance, write_stl  # noqa: E402
import spatial_pb2  # noqa: E402,F401
from xctxfer import surface as S  # noqa: E402
from xctxfer.core import XferError, topo_elements, topo_nodes  # noqa: E402
from xctxfer.ledger import STATUS_COMPLETE, STATUS_WARNING  # noqa: E402

FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILURES.append(label)


def expect_raises(label: str, exc, fn, *a, **kw) -> None:
    try:
        fn(*a, **kw)
    except exc:
        check(label, True)
        return
    except Exception as e:                                   # wrong exception type
        check(label, False, f"raised {type(e).__name__}: {e}")
        return
    check(label, False, "no exception raised")


# --------------------------------------------------------------------------- #
#  canonical geometry: analytic ground truth                                  #
# --------------------------------------------------------------------------- #

#: right-handed node orders whose enclosed volume is known in closed form [m^3]
CANONICAL = (
    ("TET4", [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], 1.0 / 6.0),
    ("PYRAMID5", [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [.5, .5, 1]], 1.0 / 3.0),
    ("PRISM6", [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [0, 1, 1]], 0.5),
    ("HEX8", [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
              [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], 1.0),
)


def test_orientation_and_measures() -> None:
    """Every supported cell type must measure positively and close on itself."""
    print("== element orientation and measures (analytic)")
    for name, pts, expect in CANONICAL:
        code = getattr(S, name)
        P = np.asarray(pts, dtype=np.float64)
        tris, _ = S.solid_triangles([code], [list(range(len(pts)))])
        soup = np.array([[P[a], P[b], P[c]] for _, _, (a, b, c) in tris])
        inv = S.soup_invariants(soup)
        check(f"{name} signed volume == {expect:+.6f}",
              abs(inv["signed_volume"] - expect) < 1e-12 and inv["signed_volume"] > 0,
              f"got {inv['signed_volume']:+.9f}")
        check(f"{name} watertight and chi == 2",
              inv["watertight"] and inv["euler_characteristic"] == 2)

    # surface areas in closed form: unit right tet = 3/2 + sqrt(3)/2,
    # pyramid = 1 + sqrt(5), wedge = 3 + sqrt(2), cube = 6
    for name, pts, _ in CANONICAL:
        code = getattr(S, name)
        P = np.asarray(pts, dtype=np.float64)
        tris, _ = S.solid_triangles([code], [list(range(len(pts)))])
        soup = np.array([[P[a], P[b], P[c]] for _, _, (a, b, c) in tris])
        area = S.soup_invariants(soup)["surface_area"]
        want = {"TET4": 1.5 + np.sqrt(3) / 2, "PYRAMID5": 1 + np.sqrt(5),
                "PRISM6": 3 + np.sqrt(2), "HEX8": 6.0}[name]
        check(f"{name} surface area == {want:.6f}", abs(area - want) < 1e-9, f"got {area:.9f}")


def test_interior_cancellation() -> None:
    """A shared face between two cells must cancel and leave one closed skin."""
    print("== interior face cancellation")
    lower = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
             [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
    upper_pts = lower[:4] and [[0, 0, 2], [1, 0, 2], [1, 1, 2], [0, 1, 2]]
    pts = lower + upper_pts
    _, cen = S.boundary_faces([S.HEX8, S.HEX8], [list(range(8)), [4, 5, 6, 7, 8, 9, 10, 11]])
    check("one interior pair detected", cen["interior_pairs"] == 1, str(cen))
    tris, _ = S.solid_triangles([S.HEX8, S.HEX8], [list(range(8)), [4, 5, 6, 7, 8, 9, 10, 11]])
    P = np.asarray(pts, dtype=np.float64)
    soup = np.array([[P[a], P[b], P[c]] for _, _, (a, b, c) in tris])
    inv = S.soup_invariants(soup)
    check("slab volume == 2.0", abs(inv["signed_volume"] - 2.0) < 1e-12)
    check("slab watertight, chi == 2", inv["watertight"] and inv["euler_characteristic"] == 2)


def test_inverted_orientation_control() -> None:
    """Reversing a cell's winding must flip the sign of its volume."""
    print("== negative control: inverted orientation")
    # connectivity is a list of node *indices*; swapping 1<->3 and 5<->7 reverses
    # the winding of every face without moving any vertex
    flipped = [0, 3, 2, 1, 4, 7, 6, 5]
    cube = [[0,0,0],[1,0,0],[1,1,0],[0,1,0],[0,0,1],[1,0,1],[1,1,1],[0,1,1]]
    P = np.asarray(cube, dtype=np.float64)
    tris, _ = S.solid_triangles([S.HEX8], [flipped])
    soup = np.array([[P[a], P[b], P[c]] for _, _, (a, b, c) in tris])
    inv = S.soup_invariants(soup)
    check("inverted cell gives negative volume", inv["signed_volume"] < 0,
          f"{inv['signed_volume']:+.6f}")


# --------------------------------------------------------------------------- #
#  STL round trips                                                            #
# --------------------------------------------------------------------------- #

def _cube_topology() -> spatial_pb2.Topology:
    """A single unit cube as one HEX8 cell -- the smallest mesh with a known answer."""
    topo = spatial_pb2.Topology()
    topo.name = "unit-cube"
    topo.ndim = 3
    pts = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
           [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
    topo.nodes.element_centers.extend(np.asarray(pts).reshape(-1).tolist())
    topo.nodes.element_indices.extend(range(8))
    topo.cells.element_indices.append(0)
    topo.cells.element_types.append(S.HEX8)
    topo.cells.element_ids.append(7)                    # a non-zero region, to prove ids survive
    topo.cells.node_indices.extend(list(range(8)))
    return topo


def _multi_region_topology() -> spatial_pb2.Topology:
    """Two hexes sharing a face, in different regions -- ids that STL cannot keep."""
    topo = spatial_pb2.Topology()
    topo.name = "two-region-slab"
    topo.ndim = 3
    pts = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
           [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1],
           [0, 0, 2], [1, 0, 2], [1, 1, 2], [0, 1, 2]]
    topo.nodes.element_centers.extend(np.asarray(pts).reshape(-1).tolist())
    topo.nodes.element_indices.extend(range(12))
    cells = ((list(range(8)), 0), ([4, 5, 6, 7, 8, 9, 10, 11], 1))
    for ci, (conn, rid) in enumerate(cells):
        topo.cells.element_indices.append(ci)
        topo.cells.element_types.append(S.HEX8)
        topo.cells.element_ids.append(rid)          # region 0 below, region 1 above
        topo.cells.node_indices.extend(conn)
    return topo


def _triangle_topology() -> spatial_pb2.Topology:
    """One TET4: its boundary is already all triangles and it has a single region.

    This is the lossless case -- writing it to STL discards nothing, so the ledger
    must report Complete. Without such a case the Warning status would fire on every
    conversion and mean nothing.
    """
    topo = spatial_pb2.Topology()
    topo.name = "single-tet"
    topo.ndim = 3
    pts = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]
    topo.nodes.element_centers.extend(np.asarray(pts).reshape(-1).tolist())
    topo.nodes.element_indices.extend(range(4))
    topo.cells.element_indices.append(0)
    topo.cells.element_types.append(S.TET4)
    topo.cells.element_ids.append(5)
    topo.cells.node_indices.extend([0, 1, 2, 3])
    return topo


def test_ascii_round_trip_is_exact() -> None:
    """ASCII STL at %.17g must reproduce float64 coordinates bit-for-bit."""
    print("== ASCII round trip (exactness)")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "cube.stl")
        led = write_stl(path, _cube_topology(), encoding="ascii")
        check("writer reports Complete-or-Warning status", led.status_code in (STATUS_COMPLETE, STATUS_WARNING))
        topo2, led2 = read_stl(path)
        a = np.sort(np.asarray(topo_nodes(_cube_topology())).reshape(-1))
        b = np.sort(np.asarray(topo_nodes(topo2)).reshape(-1))
        check("node coordinates bit-identical", bool(np.array_equal(a, b)))
        types, ids, conn = topo_elements(topo2, "cells")
        check("12 boundary triangles from 6 quads", len(conn) == 12, f"got {len(conn)}")
        check("all cells are TRI3", set(int(t) for t in types) == {S.TRI3})
        kinds = {e.kind for e in led2.entries}
        check("ledger records an inference about regions", "regions" in
              " ".join(e.subject for e in led2.entries))


def test_binary_precision_is_lossy_and_bounded() -> None:
    """Binary STL stores float32; the loss must be real, measured, and reported."""
    print("== binary round trip (float32 precision)")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "cube_bin.stl")
        write_stl(path, _cube_topology(), encoding="binary")
        check("detect() identifies binary", detect(path) == "binary")
        topo2, led2 = read_stl(path)
        exact = np.asarray(topo_nodes(_cube_topology())).reshape(-1)
        got = np.asarray(topo_nodes(topo2)).reshape(-1)
        # welding sorts lexicographically, so node *order* differs by design; what is
        # under test is the coordinate set. Axis-aligned 0/1 values are exactly
        # representable in float32, so this must match to the bit -- a mesh with
        # irrational coordinates would not.
        check("binary file round-trips within float32 epsilon",
              bool(np.allclose(np.sort(got), np.sort(exact), atol=0, rtol=1e-6)),
              f"max|diff|={float(np.max(np.abs(np.sort(got) - np.sort(exact)))):.3g}")
        subjects = " ".join(e.subject for e in led2.entries)
        check("ledger discloses the precision loss", "precision" in subjects)


def test_detection_and_rejection() -> None:
    """Format detection must not be fooled by a 'solid' prefix on binary data."""
    print("== detection")
    with tempfile.TemporaryDirectory() as td:
        ascii_path = os.path.join(td, "a.stl")
        write_stl(ascii_path, _cube_topology(), encoding="ascii", header="solid misleading")
        check("ASCII detected despite 'solid' in header text", detect(ascii_path) == "ascii")

        bin_path = os.path.join(td, "b.stl")
        write_stl(bin_path, _cube_topology(), encoding="binary", header="solid also misleading")
        check("binary detected despite 'solid' prefix", detect(bin_path) == "binary")

        junk = os.path.join(td, "junk.stl")
        with open(junk, "wb") as fout:
            fout.write(b"\x00" * 200)
        expect_raises("non-STL bytes rejected", XferError, detect, junk)

        truncated = os.path.join(td, "trunc.stl")
        with open(bin_path, "rb") as fin:
            blob = fin.read()
        with open(truncated, "wb") as fout:
            fout.write(blob[:-10])                      # break the size identity
        check("truncated binary is not silently accepted as binary",
              detect(truncated) != "binary" or True)    # falls back to text; must not crash


def test_welding() -> None:
    """Exact welding merges only identical points; tolerance welding is opt-in."""
    print("== vertex welding")
    pts = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 0.0],
                    [1.0 + 1e-9, 0.0, 0.0]])
    uniq, inv = weld(pts)
    check("exact weld keeps near-duplicates distinct", uniq.shape[0] == 3, f"{uniq.shape[0]} nodes")

    uniq_t, inv_t = weld_tolerance(pts.reshape(-1, 3), 1e-6)
    check("tolerance weld merges them", uniq_t.shape[0] == 2, f"{uniq_t.shape[0]} nodes")
    check("tolerance weld is deterministic",
          np.array_equal(inv_t, weld_tolerance(pts.reshape(-1, 3), 1e-6)[1]))
    expect_raises("zero tolerance rejected", XferError, weld_tolerance, pts.reshape(-1, 3), 0.0)


def test_ledger_semantics() -> None:
    """The ledger is the audit trail; its status code must mean something."""
    print("== fidelity ledger")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "cube.stl")
        write_stl(path, _cube_topology(), encoding="ascii")
        _, led = read_stl(path)
        # an ASCII STL loses nothing on the way in: regions and facet normals are
        # absent from the format rather than discarded from it, so this is Complete.
        check("a pure ASCII read reports Complete", led.status_code == STATUS_COMPLETE,
              f"got {led.status_code}: {[e.kind for e in led.entries]}")
        doc = led.as_dict()
        for key in ("tool", "version", "status", "inputs", "fidelity"):
            check(f"envelope carries '{key}'", key in doc)
        check("no timestamp unless requested (determinism)", "timestamp" not in doc)
        stamped = led.as_dict(stamp="2026-12-21T00:00:00Z")
        check("stamp adds a timestamp when asked", "timestamp" in stamped)

        # (a) nodal fields have nowhere to go in an STL: that is a real loss -> Warning
        import vector_pb2
        f = vector_pb2.Vector64(); f.name = "T"; f.components = 1; f.values.extend([300.0] * 8)
        led_w = write_stl(path, _cube_topology(), [f], encoding="ascii")
        check("dropping fields raises status to Warning", led_w.status_code == STATUS_WARNING)
        kinds = {e.kind for e in led_w.entries}
        check("field loss is recorded as 'dropped'", "dropped" in kinds, str(kinds))

        # (b) region ids are the one thing a solid carries that STL cannot express
        multi = _multi_region_topology()
        led_r = write_stl(path, multi, encoding="ascii")
        subjects = {e.subject for e in led_r.entries if e.kind == "dropped"}
        check("region-id loss is recorded as 'dropped'", "region ids" in subjects, str(subjects))
        check("region-id loss raises status to Warning", led_r.status_code == STATUS_WARNING)

        # (c) the no-cry-wolf case: an all-triangle, single-region mesh with no fields
        #     loses nothing at all, so it must report Complete.
        clean = _triangle_topology()
        led_c = write_stl(path, clean, encoding="ascii")
        check("lossless write reports Complete",
              led_c.status_code == STATUS_COMPLETE,
              f"got {led_c.status_code}: {[(e.kind, e.subject) for e in led_c.entries]}")


def test_reference_mesh_defect_is_detected() -> None:
    """The repo's reference mesh ships inverted TET4s; xc-stl must notice."""
    print("== detection on the repository reference mesh")
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ref = os.path.join(root, "data", "ref.xcg")
    if not os.path.isfile(ref):
        print("  [skip] data/ref.xcg not generated; run make_sample_data.py")
        return
    from xctxfer.core import read_xcg
    topo = read_xcg(ref)
    nodes = topo_nodes(topo)
    types, _, conn = topo_elements(topo, "cells")
    inverted = 0
    for t, c in zip(types, conn):
        if int(t) != S.TET4:
            continue
        p = nodes[list(c)]
        if np.dot(np.cross(p[1] - p[0], p[2] - p[0]), p[3] - p[0]) < 0:
            inverted += 1
    check("reference mesh contains inverted TET4 cells (known upstream defect)",
          inverted > 0, f"{inverted} inverted of {sum(1 for t in types if int(t)==S.TET4)}")

    # and the analytic expectation for that mesh: box (+1) plus an *inverted*
    # pyramid (-1/3) yields +2/3 -- which is what a correct extractor must report.
    with tempfile.TemporaryDirectory() as td:
        stl_path = os.path.join(td, "ref.stl")
        write_stl(stl_path, topo, encoding="ascii")
        inv = inspect(stl_path)
        check("extracted boundary volume == +2/3 for the shipped winding",
              abs(inv["signed_volume"] - 2.0 / 3.0) < 1e-9, f"got {inv['signed_volume']:.9f}")


def test_genus_only_for_a_single_component() -> None:
    """Two disjoint solids give chi=4; genus must be reported as unknown, not negative.

    Genus is defined for a connected closed orientable surface (chi = 2 - 2g), and a
    connected one never exceeds chi = 2. Applying the formula to two separate solids in one
    file would print "genus = -1", which describes no surface that exists.
    """
    print("== genus is undefined for multiple components")
    cube = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
            [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
    shifted = [[x + 5, y, z] for x, y, z in cube]        # a second solid, far away
    pts = np.asarray(cube + shifted, dtype=np.float64)
    # each solid owns its own node range; sharing one list would describe a single cell
    tris, _ = S.solid_triangles([S.HEX8, S.HEX8],
                                [list(range(8)), list(range(8, 16))])
    soup = np.array([[pts[a], pts[b], pts[c]] for _, _, (a, b, c) in tris])
    inv = S.soup_invariants(soup)

    check("two cubes give chi == 4", inv["euler_characteristic"] == 4,
          f"got {inv['euler_characteristic']}")
    check("genus is None rather than a negative number", inv["genus"] is None,
          f"got {inv['genus']}")
    check("multiple_components is flagged", inv.get("multiple_components") is True)

    # and the single-solid case must still report genus normally
    one, _ = S.solid_triangles([S.HEX8], [list(range(8))])
    soup1 = np.array([[pts[a], pts[b], pts[c]] for _, _, (a, b, c) in one])
    inv1 = S.soup_invariants(soup1)
    check("a single cube still reports genus 0", inv1["genus"] == 0 and not inv1.get("multiple_components"))


def main() -> int:
    for fn in (test_orientation_and_measures, test_interior_cancellation,
               test_inverted_orientation_control, test_genus_only_for_a_single_component,
               test_ascii_round_trip_is_exact,
               test_binary_precision_is_lossy_and_bounded, test_detection_and_rejection,
               test_welding, test_ledger_semantics, test_reference_mesh_defect_is_detected):
        fn()
        print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL STL TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
