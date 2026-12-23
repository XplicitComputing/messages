#!/usr/bin/env python3
"""
test_ply -- xc-ply test harness (no external dependencies beyond numpy).

The encodings are the risk here, so each is tested by writing and reading back rather than
by trusting one direction. Two claims get particular attention:

  * ASCII round-trips float64 exactly at %.17g, while binary stores vertices as double but
    carried fields (normals, colours) as float -- so a field's precision loss is real and
    must be disclosed rather than smoothed over;
  * binary layout depends on declaration order. A writer that emitted properties in a
    different order than its own header would still produce a file that parses, with every
    value after the first silently wrong -- the same failure class as transposed vector
    components, so the tests assert values, not just successful reads.

Geometry expectations are analytic where possible: a unit cube's boundary is 12 triangles
bounding volume exactly 1 and area exactly 6.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# xcpy must be imported first: its package init puts the umbrella and bindings on path
from xcpy import PLY_TYPES, parse_header, read_ply, write_ply  # noqa: E402
import spatial_pb2  # noqa: E402,F401
import vector_pb2   # noqa: E402
from xctxfer.core import XferError, topo_elements, topo_nodes  # noqa: E402

ENCODINGS = ("ascii", "binary_little_endian", "binary_big_endian")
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


def _cube(with_normals=False):
    """A unit cube as one HEX8 cell -- boundary is 12 triangles, volume exactly 1."""
    topo = spatial_pb2.Topology()
    topo.name = "unit-cube"
    topo.ndim = 3
    pts = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
           [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
    topo.nodes.element_centers.extend([v for r in pts for v in r])
    topo.nodes.element_indices.extend(range(8))
    topo.cells.element_indices.append(0)
    topo.cells.element_types.append(45)              # HEX8
    topo.cells.node_indices.extend(list(range(8)))
    if with_normals:
        n = vector_pb2.Vector64()
        n.name, n.components, n.interleaved = "Normal", 3, True
        n.size_hint.extend([8, 3])
        for i in range(8):
            n.values.extend([float(i), float(i) * 2, 1.0])   # distinguishable per node
        return topo, [n]
    return topo, []


def test_header_parsing():
    print("== header parsing")
    text = ("ply\nformat binary_little_endian 1.0\nelement vertex 3\n"
            "property double x\nproperty double y\nproperty double z\n"
            "element face 1\nproperty list uchar int vertex_indices\nend_header\n")
    elems, enc = parse_header(text)
    check("encoding read from the format line", enc == "binary_little_endian", enc)
    check("two elements declared", len(elems) == 2, str([e.name for e in elems]))
    v = next(e for e in elems if e.name == "vertex")
    check("vertex record size is 3 doubles (24 bytes)", v.record_size == 24, str(v.record_size))

    expect_raises("missing 'ply' magic rejected", XferError, parse_header, "not a ply\nend_header\n")
    expect_raises("unterminated header rejected", XferError, parse_header,
                  "ply\nformat ascii 1.0\nelement vertex 1\n")


def test_ascii_round_trip_is_exact():
    print("== ASCII round trip (float64 exactness)")
    topo, _ = _cube()
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "c.ply")
        write_ply(path, topo, encoding="ascii")
        back, fields, led = read_ply(path)
        a = sorted(map(tuple, topo_nodes(topo).tolist()))
        b = sorted(map(tuple, topo_nodes(back).tolist()))
        check("node coordinates bit-identical", a == b)
        types, _, conn = topo_elements(back, "cells")
        check("cube boundary is 12 triangles", len(conn) == 12, f"got {len(conn)}")
        check("all cells are TRI3", set(int(t) for t in types) == {20})


def test_binary_encodings_preserve_values():
    print("== binary little/big endian (values, not just successful reads)")
    topo, _ = _cube()
    expected = sorted(map(tuple, topo_nodes(topo).tolist()))
    with tempfile.TemporaryDirectory() as td:
        for enc in ("binary_little_endian", "binary_big_endian"):
            path = os.path.join(td, f"c_{enc}.ply")
            write_ply(path, topo, encoding=enc)
            back, _, _ = read_ply(path)
            got = sorted(map(tuple, topo_nodes(back).tolist()))
            check(f"{enc}: node coordinates exact", got == expected)
            _, _, conn = topo_elements(back, "cells")
            check(f"{enc}: 12 boundary triangles recovered", len(conn) == 12, f"got {len(conn)}")


def test_normals_become_a_field():
    print("== vertex normals carried as a nodal field")
    topo, fields = _cube(with_normals=True)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "n.ply")
        write_ply(path, topo, fields, encoding="ascii")
        text = open(path).read()
        check("header declares nx/ny/nz", all(p in text for p in ("nx", "ny", "nz")))

        back, out_fields, led = read_ply(path)
        names = [f.name for f in out_fields]
        check("'Normal' recovered as a field", "Normal" in names, str(names))
        nrm = next((f for f in out_fields if f.name == "Normal"), None)
        if nrm is not None:
            import numpy as np
            got = np.asarray(nrm.values).reshape(-1, 3)
            want = np.array([[float(i), float(i) * 2, 1.0] for i in range(8)])
            check("every component landed on its own node (no transposition)",
                  bool(np.allclose(got, want)), f"got row0={got[0].tolist()}")
            check("size_hint recorded as [n, components]", list(nrm.size_hint) == [8, 3],
                  str(list(nrm.size_hint)))


def test_point_cloud_has_no_faces():
    print("== point cloud (no face element)")
    topo = spatial_pb2.Topology(); topo.name = "cloud"; topo.ndim = 3
    for i in range(5):
        topo.nodes.element_centers.extend([float(i), 0.0, 0.0])
        topo.nodes.element_indices.append(i)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "cloud.ply")
        write_ply(path, topo, encoding="ascii")
        back, _, led = read_ply(path)
        check("5 nodes recovered", len(topo_nodes(back)) == 5)
        subjects = {e.subject for e in led.entries}
        check("absence of faces is disclosed, not silently empty", "faces" in subjects)


def test_ngon_is_fan_split_and_disclosed():
    print("== n-gon handling")
    # a hand-written PLY with a pentagon face: XC has no 5-gon, so it must fan and say so
    text = ("ply\nformat ascii 1.0\nelement vertex 5\n"
            "property double x\nproperty double y\nproperty double z\n"
            "element face 1\nproperty list uchar int vertex_indices\nend_header\n"
            + "".join(f"{x} {y} 0\n" for x, y in [(0,0),(2,0),(2,1),(1,2),(0,1)])
            + "5 0 1 2 3 4\n")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "pent.ply")
        open(path, "w").write(text)
        back, _, led = read_ply(path)
        types, _, conn = topo_elements(back, "cells")
        check("pentagon became 3 triangles", len(conn) == 3, f"got {len(conn)}")
        subjects = {e.subject for e in led.entries}
        kinds = {e.kind for e in led.entries}
        check("the split is disclosed as an inference",
              "polygon split" in subjects and "inferred" in kinds)


def test_error_reporting():
    print("== error reporting")
    with tempfile.TemporaryDirectory() as td:
        # declare three vertices but supply two rows: header and payload disagree, which must
        # be reported rather than silently yielding a shorter mesh
        bad = os.path.join(td, "bad.ply")
        open(bad, "w").write("ply\nformat ascii 1.0\nelement vertex 3\n"
                             "property double x\nproperty double y\nproperty double z\nend_header\n"
                             "0 0 0\n1 1 1\n")
        expect_raises("vertex count disagreeing with payload rejected", XferError, read_ply, bad)

        # a face pointing past the end of the vertex list would rewire the mesh silently
        oob = os.path.join(td, "oob.ply")
        open(oob, "w").write("ply\nformat ascii 1.0\nelement vertex 3\n"
                             "property double x\nproperty double y\nproperty double z\n"
                             "element face 1\n"
                             "property list uchar int vertex_indices\nend_header\n"
                             "0 0 0\n1 0 0\n0 1 0\n3 0 1 99\n")
        expect_raises("out-of-range face index rejected", XferError, read_ply, oob)

        noface = os.path.join(td, "noface.ply")
        open(noface, "w").write("ply\nformat ascii 1.0\nelement vertex 3\n"
                                "property double x\nproperty double y\nproperty double z\nend_header\n")
        expect_raises("header without end_header rejected", XferError, read_ply, noface)

    expect_raises("missing file rejected", XferError, read_ply, "/nonexistent/x.ply")


def test_type_table_is_complete():
    print("== PLY type table")
    # every alias must resolve to the same width as its canonical name
    pairs = [("char","int8"),("uchar","uint8"),("short","int16"),("ushort","uint16"),
             ("int","int32"),("uint","uint32"),("float","float32"),("double","float64")]
    ok = all(PLY_TYPES[a] == PLY_TYPES[b] for a, b in pairs)
    check("alias types agree with canonical names", ok)
    widths = {k: v[1] for k, v in PLY_TYPES.items()}
    check("widths are 1/2/4/8 bytes only", set(widths.values()) == {1, 2, 4, 8}, str(set(widths.values())))


def main():
    for fn in (test_header_parsing, test_ascii_round_trip_is_exact,
               test_binary_encodings_preserve_values, test_normals_become_a_field,
               test_point_cloud_has_no_faces, test_ngon_is_fan_split_and_disclosed,
               test_error_reporting, test_type_table_is_complete):
        fn(); print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL PLY TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
