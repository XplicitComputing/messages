#!/usr/bin/env python3
"""
test_obj -- xc-obj test harness (no external dependencies beyond numpy).

The claim this app makes is narrower and sharper than "reads OBJ": region identity
and polygon shape survive a trip through XC-Messages. Both claims are tested against
a hand-written fixture whose expected contents were worked out by reading the file,
not by running the code -- so a passing suite means the mapping is right, not merely
stable.

The fixture (tests/fixtures/shell.obj) contains, deliberately:
    two named objects      -> region ids 0 and 1
    one triangle + one quad-> QUAD4 must arrive unsplit
    negative indices       -> spec-relative index resolution
    a pentagon             -> fan split, reported as an inference
    usemtl / mtllib        -> recorded as names, never resolved
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# xcobj must be imported first: its package init puts the umbrella and the generated
# bindings on sys.path, which every import below depends on.
from xcobj import read_obj, write_obj, resolve  # noqa: E402,F401
import spatial_pb2  # noqa: E402,F401
from xctxfer import surface as S  # noqa: E402
from xctxfer.core import XferError, topo_elements, topo_nodes  # noqa: E402
from xctxfer.ledger import STATUS_COMPLETE, STATUS_WARNING  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "shell.obj")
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
    except Exception as e:
        check(label, False, f"raised {type(e).__name__}: {e}")
        return
    check(label, False, "no exception raised")


# --------------------------------------------------------------------------- #
#  index resolution                                                           #
# --------------------------------------------------------------------------- #

def test_index_resolution() -> None:
    """OBJ indices are 1-based absolute or negative-relative; both must work."""
    print("== OBJ index resolution")
    check("positive index is 1-based", resolve("7", 10, "f") == 6)
    check("negative index counts from the end", resolve("-1", 10, "f") == 9)
    check("negative -4 with 13 defined -> 9", resolve("-4", 13, "l") == 9)
    check("corner reference 'v//vn' resolves its vertex part", resolve("3//2", 5, "f") == 2)
    expect_raises("zero index rejected", XferError, resolve, "0", 5, "f")
    expect_raises("out-of-range positive rejected", XferError, resolve, "99", 5, "f")
    expect_raises("non-integer rejected", XferError, resolve, "abc", 5, "f")


# --------------------------------------------------------------------------- #
#  the fixture: what the file says, not what the code produced               #
# --------------------------------------------------------------------------- #

def test_fixture_contents() -> None:
    print("== hand-written fixture contents")
    topo, led = read_obj(FIXTURE)
    nodes = topo_nodes(topo)
    check("13 vertices declared", nodes.shape[0] == 13, f"got {nodes.shape[0]}")

    types, ids, conn = topo_elements(topo, "cells")
    kinds = [S.name(int(t)) for t in types]
    # lower_plate: 2 triangles; upper_plate: 1 quad; pentagon_patch: a 5-gon fans
    # into n-2 = 3 triangles. Total 6 cells: five TRI3 and one QUAD4.
    check("6 cells total (2 tri + 1 quad + 3 from the fan)", len(conn) == 6, f"got {len(conn)}: {kinds}")
    check("one QUAD4 survived unsplit", kinds.count("QUAD4") == 1, str(kinds))
    check("five TRI3 (two declared + three from the pentagon fan)",
          kinds.count("TRI3") == 5, str(kinds))

    # region ids follow first appearance of each name: lower_plate=0, upper_plate=1,
    # pentagon_patch=2, wireframe=3 (the polyline group holds no cells)
    check("region ids assigned by first appearance", sorted(set(int(i) for i in ids)) == [0, 1, 2],
          str([int(i) for i in ids]))

    edges, eids, econn = topo_elements(topo, "edges")
    check("two LINE2 segments from the 'l' records", len(econn) == 2, f"got {len(econn)}")
    if len(econn) == 2:
        # 'l 9 -4' with 13 vertices -> nodes 8 and 9 (zero-based); '-1 -2' -> 12 and 11
        check("negative indices resolved inside polylines",
              sorted(int(n) for n in econn[0]) == [8, 9] and
              sorted(int(n) for n in econn[1]) == [11, 12],
              str([[int(n) for n in c] for c in econn]))

    names = led.inputs.get("region_names", {})
    check("group names recorded for the sidecar",
          set(names) == {"lower_plate", "upper_plate", "pentagon_patch", "wireframe"}, str(names))
    # usemtl persists until changed (OBJ spec), so pentagon_patch inherits aluminium
    # from upper_plate rather than being left unattributed.
    mats = led.inputs.get("materials", {})
    check("usemtl attributed to the region that declared it",
          mats.get("0") == ["steel"] and mats.get("1") == ["aluminium"], str(mats))
    check("material inheritance across groups is preserved, not flattened",
          mats.get("2") == ["aluminium"], str(mats))

    subjects = {e.subject for e in led.entries}
    kinds_ledger = {e.kind for e in led.entries}
    check("pentagon fan split is disclosed as an inference",
          "polygon split" in subjects and "inferred" in kinds_ledger)
    check("corner attributes reported absent, not silently dropped",
          "corner attributes" in subjects)
    check("mtllib reported unresolved", "material library" in subjects)


def test_quad_is_not_flattened() -> None:
    """The whole argument for OBJ over STL: a quad stays a quad."""
    print("== polygon preservation (the reason this app exists)")
    topo, _ = read_obj(FIXTURE)
    types, _, conn = topo_elements(topo, "cells")
    quads = [c for t, c in zip(types, conn) if S.name(int(t)) == "QUAD4"]
    check("exactly one quad preserved", len(quads) == 1)
    if quads:
        # the fixture's upper_plate is v5..v8 -> zero-based 4,5,6,7 in file order
        check("quad connectivity intact (4 nodes, not 2 triangles)", len(quads[0]) == 4,
              str([int(n) for n in quads[0]]))


# --------------------------------------------------------------------------- #
#  round trip                                                                 #
# --------------------------------------------------------------------------- #

def test_round_trip_preserves_regions_and_shapes() -> None:
    """OBJ -> XC -> OBJ must return the same regions and the same polygon shapes."""
    print("== round trip (region identity + shape)")
    topo0, led0 = read_obj(FIXTURE)
    t0, i0, c0 = topo_elements(topo0, "cells")

    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "rt.obj")
        names = {int(v): k for k, v in led0.inputs.get("region_names", {}).items()}
        write_obj(path, topo0, region_names_map=names)
        topo1, led1 = read_obj(path)

        t1, i1, c1 = topo_elements(topo1, "cells")
        check("cell count preserved", len(c0) == len(c1), f"{len(c0)} -> {len(c1)}")
        check("element types preserved (quads still quads)",
              [S.name(int(t)) for t in t0] == [S.name(int(t)) for t in t1],
              f"{[S.name(int(t)) for t in t0]} vs {[S.name(int(t)) for t in t1]}")
        check("region ids preserved", [int(x) for x in i0] == [int(x) for x in i1])

        # node positions are re-welded by np.unique ordering, so compare as sets
        a = sorted(map(tuple, np_rows(topo_nodes(topo0))))
        b = sorted(map(tuple, np_rows(topo_nodes(topo1))))
        check("node coordinate set preserved", a == b)

        edges0, _, ec0 = topo_elements(topo0, "edges")
        edges1, _, ec1 = topo_elements(topo1, "edges")
        check("polylines preserved as LINE2", len(ec0) == len(ec1), f"{len(ec0)} -> {len(ec1)}")


def np_rows(arr):
    return [list(map(float, row)) for row in arr]


# --------------------------------------------------------------------------- #
#  boundary extraction                                                        #
# --------------------------------------------------------------------------- #

def _solid() -> spatial_pb2.Topology:
    """Two hexes stacked, each in its own region -- a solid with named parts."""
    topo = spatial_pb2.Topology()
    topo.name = "two-hex-solid"
    topo.ndim = 3
    pts = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
           [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1],
           [0, 0, 2], [1, 0, 2], [1, 1, 2], [0, 1, 2]]
    topo.nodes.element_centers.extend([v for row in pts for v in row])
    topo.nodes.element_indices.extend(range(12))
    cells = ((list(range(8)), 0), ([4, 5, 6, 7, 8, 9, 10, 11], 1))
    for ci, (conn, rid) in enumerate(cells):
        topo.cells.element_indices.append(ci)
        topo.cells.element_types.append(S.HEX8)
        topo.cells.element_ids.append(rid)
        topo.cells.node_indices.extend(conn)
    return topo


def test_boundary_extraction_keeps_regions() -> None:
    """A solid's surface must come back split by the region of its originating cell."""
    print("== boundary extraction")
    topo = _solid()
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "solid.obj")
        led = write_obj(path, topo, region_names_map={0: "lower", 1: "upper"}, boundary=True)
        subjects = {e.subject for e in led.entries}
        check("extraction is disclosed as an inference", "boundary extraction" in subjects)

        back, _ = read_obj(path)
        types, ids, conn = topo_elements(back, "cells")
        check("surface is all triangles", set(S.name(int(t)) for t in types) == {"TRI3"},
              str(set(S.name(int(t)) for t in types)))
        # a 2-hex slab has 10 boundary faces -> 20 triangles; the shared face cancels
        check("interior face cancelled (20 boundary triangles)", len(conn) == 20, f"got {len(conn)}")
        check("both regions present on the surface", sorted(set(int(i) for i in ids)) == [0, 1],
              str(sorted(set(int(i) for i in ids))))

        text = open(path).read()
        check("region names written as 'o' blocks", "o lower" in text and "o upper" in text)


def test_volume_refused_without_boundary_flag() -> None:
    """OBJ cannot express a volume; refusing is better than flattening silently."""
    print("== refusal semantics")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "bad.obj")
        expect_raises("HEX8 cells rejected without boundary=True", XferError,
                      write_obj, path, _solid())


def test_ledger_status_semantics() -> None:
    """Warning must mean something happened; a clean read must not warn."""
    print("== ledger status semantics")
    _, led = read_obj(FIXTURE)
    check("fixture warns (it contains an n-gon needing a split)",
          led.status_code == STATUS_WARNING, f"got {led.status_code}")

    # a single-group triangle mesh loses nothing on the way in
    with tempfile.TemporaryDirectory() as td:
        clean = os.path.join(td, "clean.obj")
        with open(clean, "w") as fout:
            fout.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        _, led2 = read_obj(clean)
        check("a single-group triangle mesh reads Complete",
              led2.status_code == STATUS_COMPLETE,
              f"got {led2.status_code}: {[(e.kind, e.subject) for e in led2.entries]}")

        import vector_pb2
        topo3, _ = read_obj(clean)
        f = vector_pb2.Vector64(); f.name = "T"; f.components = 1; f.values.extend([1.0, 2.0, 3.0])
        led3 = write_obj(os.path.join(td, "out.obj"), topo3, [f])
        check("dropping fields warns", led3.status_code == STATUS_WARNING)


def test_error_reporting() -> None:
    """Bad input must fail loudly with a location, not produce a wrong mesh."""
    print("== error reporting")
    with tempfile.TemporaryDirectory() as td:
        bad = os.path.join(td, "bad.obj")
        with open(bad, "w") as fout:
            fout.write("v 0 0 0\nv 1 0 0\nf 1 2 99\n")     # index 99 of 2 vertices
        expect_raises("out-of-range face index rejected", XferError, read_obj, bad)

        empty = os.path.join(td, "empty.obj")
        open(empty, "w").write("# nothing here\n")
        expect_raises("file with no vertices rejected", XferError, read_obj, empty)

        short = os.path.join(td, "short.obj")
        with open(short, "w") as fout:
            fout.write("v 0 0 0\nv 1 0 0\nf 1 2\n")         # a 2-vertex "face"
        expect_raises("degenerate face rejected", XferError, read_obj, short)

    expect_raises("missing file rejected", XferError, read_obj, "/nonexistent/x.obj")


def main() -> int:
    for fn in (test_index_resolution, test_fixture_contents, test_quad_is_not_flattened,
               test_round_trip_preserves_regions_and_shapes, test_boundary_extraction_keeps_regions,
               test_volume_refused_without_boundary_flag, test_ledger_status_semantics,
               test_error_reporting):
        fn()
        print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL OBJ TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
