#!/usr/bin/env python3
"""
test_tabular -- xc-tabular test harness (no external dependencies beyond numpy).

The danger this suite exists to prevent is *plausible* corruption. A transposed vector
field still parses, still has the right number of values, and still looks like data --
it just means something else. So the central tests build a field whose components are
distinguishable by construction (component k of node i holds 100*i + k) and assert that
each component lands in its own column after a round trip.

Other claims under test, all against hand-computed expectations:
  * size_hint is written as [n, components], the FP32/FP64 discriminator;
  * units are accepted bracketed (`[m]`) and bare (`m/s`) alike -- Issue A of the
    field-conventions handoff;
  * association is classified from length evidence and reported ambiguous rather than
    guessed when neither count fits -- Issue C.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# xctab must be imported first: its package init puts the umbrella and bindings on path
from xctab import (AMBIGUOUS, classify, normalize_units, read_csv, units_agree,  # noqa: E402
                   write_csv)
import vector_pb2  # noqa: E402
from xctxfer.core import XferError, field_values  # noqa: E402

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
#  fixtures built so components are identifiable                              #
# --------------------------------------------------------------------------- #

def _scalar(name="T", units="K", n=4):
    f = vector_pb2.Vector64()
    f.name, f.components, f.interleaved, f.units = name, 1, True, units
    f.values.extend([300.0 + 10.0 * i for i in range(n)])     # [K]
    return f


def _vector(name="v", units="m/s", n=4):
    """Component k of node i is 100*i + k, so any transposition is visible."""
    f = vector_pb2.Vector64()
    f.name, f.components, f.interleaved, f.units = name, 3, True, units
    for i in range(n):
        f.values.extend([100.0 * i + k for k in range(3)])     # [m/s] per component
    return f


# --------------------------------------------------------------------------- #
#  interleaving -- the crux                                                   #
# --------------------------------------------------------------------------- #

def test_vector_components_do_not_transpose():
    print("== interleaving (component identity across a round trip)")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "f.csv")
        write_csv(path, [_scalar(), _vector()])
        fields, coords, led = read_csv(path)

        by_name = {f.name: f for f in fields}
        check("both fields recovered", set(by_name) == {"T", "v"}, str(set(by_name)))

        v = by_name["v"]
        check("vector kept 3 components", int(v.components) == 3, f"got {v.components}")
        got = field_values(v)                                  # (N, C) de-interleaved again
        want = [[100.0 * i + k for k in range(3)] for i in range(4)]
        check("every component landed in its own column",
              got.tolist() == want, f"got {got.tolist()}")

        t = by_name["T"]
        check("scalar survived alongside the vector",
              field_values(t).ravel().tolist() == [300.0, 310.0, 320.0, 330.0])


def test_size_hint_is_written():
    print("== size_hint (the FP32/FP64 discriminator)")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "f.csv")
        write_csv(path, [_vector(n=5)])
        fields, _, _ = read_csv(path)
        v = fields[0]
        check("size_hint populated on re-read", list(v.size_hint) == [5, 3], str(list(v.size_hint)))


def test_grouping_is_declared_not_inferred():
    print("== grouping (never guessed from column names)")
    with tempfile.TemporaryDirectory() as td:
        # three columns that *look* like a vector but are never declared as one
        und = os.path.join(td, "und.csv")
        with open(und, "w") as fout:
            fout.write("v_x,v_y,v_z\n1,2,3\n4,5,6\n")
        fields, _, led = read_csv(und)
        check("undeclared prefix columns stay separate scalars", len(fields) == 3,
              str([f.name for f in fields]))
        subjects = {e.subject for e in led.entries}
        check("the absence of a declaration is disclosed", "grouping" in subjects)

        # now declare it and confirm the grouping is honoured
        dec = os.path.join(td, "dec.csv")
        with open(dec, "w") as fout:
            fout.write("# field v columns=v_x,v_y,v_z units=m/s\nv_x,v_y,v_z\n1,2,3\n4,5,6\n")
        fields2, _, _ = read_csv(dec)
        check("declared grouping produces one 3-component field",
              len(fields2) == 1 and int(fields2[0].components) == 3)
        check("declared units carried through", fields2[0].units == "m/s", fields2[0].units)


# --------------------------------------------------------------------------- #
#  units -- both notations the deck uses                                      #
# --------------------------------------------------------------------------- #

def test_units_accept_both_notations():
    print("== units (bracketed vs bare)")
    check("[m] unwraps to m", normalize_units("[m]") == "m")
    check("[ ] is dimensionless", normalize_units("[ ]") == "")
    check("bare K stays K", normalize_units("K") == "K")
    check("[kg/mol] unwraps", normalize_units("[kg/mol]") == "kg/mol")
    check("empty means unset, not error", normalize_units("") is None)
    check("[m] agrees with m", units_agree("[m]", "m"))
    check("[m^2] disagrees with m", not units_agree("[m^2]", "m"))
    check("unset agrees with unset", units_agree(None, ""))

    # a bracketed unit from server output must survive into the CSV label and back
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "u.csv")
        f = _scalar(name="Distance", units="[m]", n=3)
        write_csv(path, [f])
        text = open(path).read()
        check("unit appears in the header label", "[m]" in text or "Distance[m]" in text)
        back, _, _ = read_csv(path)
        check("bracketed unit round-trips and compares equal to bare m",
              units_agree(back[0].units, "m"), f"got {back[0].units!r}")


# --------------------------------------------------------------------------- #
#  association classification (Issue C)                                       #
# --------------------------------------------------------------------------- #

def test_classification_from_length_evidence():
    print("== association classification")
    node_field = _scalar(name="Distance", units="[m]", n=10)     # 10 values, c=1
    elem_field = _vector(name="Element|Quality", units="", n=4)  # 12 values, c=3

    rows = classify([node_field], n_nodes=10, n_cells=52)
    check("length matching n_nodes x components is node-indexed",
          rows[0]["association"] == "node-indexed", str(rows[0]))

    rows = classify([elem_field], n_nodes=7, n_cells=4)
    check("length matching n_cells x components is element-indexed",
          rows[0]["association"] == "element-indexed", str(rows[0]))

    # a 20-bin histogram over a mesh with neither 10 nor 4 cells: report, do not guess
    hist = vector_pb2.Vector64()
    hist.name, hist.components = "Element|Quality", 20
    hist.values.extend([float(i) for i in range(20)])
    rows = classify([hist], n_nodes=9992, n_cells=52071)
    check("a summary histogram is reported ambiguous, not silently summarised",
          rows[0]["association"] == AMBIGUOUS, str(rows[0]))
    check("ambiguity carries its evidence", bool(rows[0]["evidence"]))

    # no mesh supplied: nothing can be concluded either way
    rows = classify([node_field])
    check("without a mesh the verdict is ambiguous too",
          rows[0]["association"] == AMBIGUOUS)


# --------------------------------------------------------------------------- #
#  error handling                                                             #
# --------------------------------------------------------------------------- #

def test_error_reporting():
    print("== error reporting")
    with tempfile.TemporaryDirectory() as td:
        ragged = os.path.join(td, "ragged.csv")
        with open(ragged, "w") as fout:
            fout.write("a,b\n1,2\n3\n")
        expect_raises("short row rejected", XferError, read_csv, ragged)

        nonnum = os.path.join(td, "nn.csv")
        with open(nonnum, "w") as fout:
            fout.write("a,b\n1,two\n")
        expect_raises("non-numeric value rejected", XferError, read_csv, nonnum)

        empty = os.path.join(td, "e.csv")
        open(empty, "w").write("# only a comment\n")
        expect_raises("header-less file rejected", XferError, read_csv, empty)

        badfield = os.path.join(td, "bf.csv")
        with open(badfield, "w") as fout:
            fout.write("# field v columns=nope,alsonope\na,b\n1,2\n")
        expect_raises("directive naming unknown columns rejected", XferError, read_csv, badfield)

    expect_raises("missing file rejected", XferError, read_csv, "/nonexistent/x.csv")


def test_ledger_status():
    print("== ledger status semantics")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "clean.csv")
        write_csv(path, [_scalar(n=3)])
        _, _, led = read_csv(path)
        check("a clean scalar table reads Complete", led.status_code == 0,
              f"got {led.status_code}: {[(e.kind, e.subject) for e in led.entries]}")

        und = os.path.join(td, "und.csv")
        with open(und, "w") as fout:
            fout.write("v_x,v_y,v_z\n1,2,3\n4,5,6\n")
        _, _, led2 = read_csv(und)
        check("undeclared grouping warns (it is an inference boundary)",
              led2.status_code == 3, f"got {led2.status_code}")


def main():
    for fn in (test_vector_components_do_not_transpose, test_size_hint_is_written,
               test_grouping_is_declared_not_inferred, test_units_accept_both_notations,
               test_classification_from_length_evidence, test_error_reporting,
               test_ledger_status):
        fn(); print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL TABULAR TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
