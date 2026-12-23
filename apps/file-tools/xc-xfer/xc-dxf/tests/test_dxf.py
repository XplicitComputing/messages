#!/usr/bin/env python3
"""
test_dxf -- xc-dxf test harness (no external dependencies beyond numpy).

The discretisation is the part that can be quietly wrong, so it is tested against
geometry worked out by hand rather than against this code's own output:

  * a chord of half-angle a lies s = r(1 - cos a) inside its arc. Inverting gives the
    segment count, and the test verifies the *measured* sagitta of every produced chord
    is within tolerance -- which is the actual specification, not the formula;
  * tightening the tolerance must increase the segment count monotonically, and a circle
    at fixed tolerance must gain segments as its radius grows (dimensional sanity);
  * DXF arcs sweep counter-clockwise even when the end angle is numerically smaller than
    the start, so an arc from 350 deg to 10 deg spans 20 deg. Getting that backwards draws
    the complement of every arc in the file, which looks plausible and is wrong.

The fixture (tests/fixtures/sample.dxf) holds one LINE, one closed LWPOLYLINE square,
one CIRCLE and one quarter ARC -- enough to exercise every handler without depending on
a real CAD export.
"""

from __future__ import annotations

import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# xcdxf must be imported first: its package init puts the umbrella and bindings on path
from xcdxf import arc_segments, discretise_arc, read_dxf, write_dxf  # noqa: E402
import spatial_pb2  # noqa: E402,F401
from xctxfer.core import XferError, topo_elements, topo_nodes  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "sample.dxf")
FAILURES: list[str] = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILURES.append(label)


def expect_raises(label, exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc:
        check(label, True); return
    except Exception as e:
        check(label, False, f"raised {type(e).__name__}: {e}"); return
    check(label, False, "no exception raised")


# --------------------------------------------------------------------------- #
#  discretisation math                                                        #
# --------------------------------------------------------------------------- #

def test_sagitta_is_respected():
    print("== chord tolerance is honoured (measured, not assumed)")
    for r in (1.0, 5.0, 50.0):                     # [L] radii spanning three decades
        tol = 1e-3                                  # [L] allowed sagitta
        pts = discretise_arc(0.0, 0.0, r, 0.0, 90.0, tol)
        worst = 0.0
        for a, b in zip(pts[:-1], pts[1:]):
            # distance from the true arc to the chord midpoint is the sagitta of that chord
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            worst = max(worst, abs(math.hypot(*mid) - r))
        check(f"r={r:g}: every chord within {tol:g} of the arc", worst <= tol * 1.0000001,
              f"worst measured sagitta {worst:.3e}")


def test_segment_count_scales_with_radius():
    print("== segment count responds to radius at fixed tolerance")
    tol = 1e-2
    n_small = arc_segments(1.0, math.pi / 2, tol)
    n_large = arc_segments(100.0, math.pi / 2, tol)
    check("a larger circle needs more segments at the same tolerance",
          n_large > n_small, f"{n_small} -> {n_large}")
    # analytic expectation: a = acos(1 - s/r); for r=100, s=0.01 -> a ~ 0.01414 rad
    want = math.ceil((math.pi / 2) / (2 * math.acos(1 - tol / 100.0)))
    check("matches the closed-form count", n_large == want, f"got {n_large}, want {want}")


def test_arc_sweeps_counter_clockwise():
    print("== DXF arc direction (CCW even when end < start)")
    # 350 deg -> 10 deg must span 20 degrees, not -340; the midpoint sits at 0 deg
    pts = discretise_arc(0.0, 0.0, 1.0, 350.0, 10.0, 1e-6)
    angles = [math.degrees(math.atan2(y, x)) % 360.0 for x, y in pts]
    # every sample must lie within the 20-degree wedge around 0 deg
    inside = all(min(a, 360.0 - a) <= 10.0 + 1e-9 for a in angles)
    check("all samples fall inside the intended 20-degree sweep", inside, str(angles[:4]))

    # a quarter arc from 0 to 90 must end on the +Y axis
    pts2 = discretise_arc(0.0, 0.0, 1.0, 0.0, 90.0, 1e-6)
    check("quarter arc ends at (0, r)", abs(pts2[-1][0]) < 1e-9 and abs(pts2[-1][1] - 1.0) < 1e-9,
          f"end={pts2[-1]}")


def test_degenerate_inputs():
    print("== degenerate geometry does not hang or divide by zero")
    check("zero radius yields one segment", arc_segments(0.0, math.pi, 1e-3) == 1)
    check("tolerance beyond the radius is bounded", arc_segments(1.0, math.pi, 5.0) <= 4096)


# --------------------------------------------------------------------------- #
#  fixture contents                                                           #
# --------------------------------------------------------------------------- #

def test_fixture_contents():
    print("== hand-written fixture")
    topo, led = read_dxf(FIXTURE, sagitta=1e-3)
    nodes = topo_nodes(topo)
    types, ids, conn = topo_elements(topo, "edges")

    check("all edges are LINE2", set(int(t) for t in types) == {2}, str(set(types)))
    # LINE contributes 1; the square contributes 4 (closed); circle and arc add chords
    n_seg = len(conn)
    check("more segments than the two polylines alone", n_seg > 5, f"{n_seg} segments")

    # z must be zero: DXF is planar geometry in a 3D container
    check("all nodes lie in the z=0 plane", bool(abs(nodes[:, 2]).max() == 0.0))

    subjects = {e.subject for e in led.entries}
    kinds = {e.kind for e in led.entries}
    check("discretisation is disclosed as an inference", "discretisation" in subjects)
    check("ledger warns because arcs were approximated", "inferred" in kinds, str(kinds))

    # $INSUNITS=4 is millimetres; it must be reported and NOT applied to coordinates
    notes = " ".join(e.detail for e in led.entries if e.subject == "length units")
    check("$INSUNITS reported as millimetres", "millimetres" in notes, notes)


def test_tolerance_changes_segment_count():
    print("== tolerance drives fidelity end-to-end")
    coarse, _ = read_dxf(FIXTURE, sagitta=1e-1)
    fine, _ = read_dxf(FIXTURE, sagitta=1e-6)
    n_coarse = len(topo_elements(coarse, "edges")[2])
    n_fine = len(topo_elements(fine, "edges")[2])
    check("a tighter tolerance produces more segments", n_fine > n_coarse,
          f"{n_coarse} -> {n_fine}")


# --------------------------------------------------------------------------- #
#  round trip                                                                 #
# --------------------------------------------------------------------------- #

def test_round_trip_preserves_wireframe():
    print("== wireframe round trip (xcg -> dxf -> xcg)")
    topo0, _ = read_dxf(FIXTURE, sagitta=1e-3)
    _, _, conn0 = topo_elements(topo0, "edges")
    with tempfile.TemporaryDirectory() as td:
        dxf_path = os.path.join(td, "rt.dxf")
        write_dxf(dxf_path, topo0)
        text = open(dxf_path).read()
        check("output contains LWPOLYLINE entities", "LWPOLYLINE" in text)
        # the fixture's LINE (0,0)-(10,0) coincides with the square's bottom edge, so
        # chaining merges them; the ledger must say so and the count must account for it
        led_w = write_dxf(dxf_path, topo0)
        merged = next((e.detail for e in led_w.entries if e.subject == "coincident edges"), None)
        check("merged coincident edges are disclosed", merged is not None, str(merged))

        topo1, _ = read_dxf(dxf_path, sagitta=1e-3)
        _, _, conn1 = topo_elements(topo1, "edges")
        distinct = len({(min(int(a), int(b)), max(int(a), int(b))) for a, b in conn0})
        check("segment count survives as the number of *distinct* edges",
              len(conn1) == distinct, f"{len(conn0)} segments -> {len(conn1)} vs {distinct} distinct")


def test_error_reporting():
    print("== error reporting")
    with tempfile.TemporaryDirectory() as td:
        empty = os.path.join(td, "empty.dxf")
        open(empty, "w").write("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n")
        expect_raises("file with no geometry rejected", XferError, read_dxf, empty)

        bad_tol = os.path.join(td, "bad.dxf")
        open(bad_tol, "w").write(open(FIXTURE).read())
        expect_raises("non-positive tolerance rejected", XferError, read_dxf, bad_tol, 0.0)

    expect_raises("missing file rejected", XferError, read_dxf, "/nonexistent/x.dxf")


def main():
    for fn in (test_sagitta_is_respected, test_segment_count_scales_with_radius,
               test_arc_sweeps_counter_clockwise, test_degenerate_inputs,
               test_fixture_contents, test_tolerance_changes_segment_count,
               test_round_trip_preserves_wireframe, test_error_reporting):
        fn(); print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL DXF TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
