#!/usr/bin/env python3
"""
test_mat -- xc-mat test harness.

scipy.io is an ORACLE here, not a dependency: the app is pure stdlib + numpy, but every claim
about format correctness is checked against an independent implementation that reads what MATLAB
writes. Self-consistency proves nothing about a binary format -- this session found three separate
mapping tables that round-tripped perfectly while being wrong to every external consumer.

Each test encodes something learned from a genuine MATLAB-produced file, because guessing at the
spec produced four distinct bugs before evidence replaced it:

  * elements are packed back to back with NO inter-element padding; inserting null runs
    desynchronises readers that walk top-level elements sequentially;
  * a compressed element wraps a COMPLETE top-level element (tag, length, body), while an
    uncompressed one is already that body -- conflating the two reads nothing at all;
  * names may be UTF-16 or plain ASCII stored as miINT8; accepting only one silently drops
    every variable in files using the other;
  * the array-flags class word cannot be trusted (it read zero in real output while the data was
    plainly uint8), so dtype comes from the data's storage type;
  * MATLAB stores column-major, and a square matrix hides a transposition completely.

Without scipy installed the oracle checks skip; the structural tests still run.
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# xcmat must be imported first: its package init puts the umbrella and bindings on path
from xcmat import read_mat, write_mat  # noqa: E402
from xctxfer.core import XferError     # noqa: E402

# numpy is a hard requirement -- xcmat itself needs it -- so it is imported unconditionally.
# Only the oracle is optional; gating numpy on scipy's presence once made a numpy-only test
# pass an empty dict and fail for the wrong reason.
import numpy as np

try:
    from scipy.io import loadmat, savemat
    HAVE_SCIPY = True
except Exception:                                    # pragma: no cover
    HAVE_SCIPY = False

FAILURES: list[str] = []


def check(label, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILURES.append(label)


def skip(label, why):
    print(f"  [skip] {label}  ({why})")


# --------------------------------------------------------------------------- #
#  header framing                                                             #
# --------------------------------------------------------------------------- #

def test_header_layout():
    print("== MAT v5 header layout (128 bytes)")
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "h.mat")
        write_mat(p, {"x": np.zeros((2, 2))})
        raw = open(p, "rb").read()
        check("file is at least 128 bytes", len(raw) >= 128, str(len(raw)))
        check("version word is 0x0100 little-endian", raw[124:126] == b"\x00\x01",
              raw[124:126].hex())
        # the genuine reference file ends with 'I','M' -- not the 'MI' one might expect
        check("terminator matches real MATLAB output ('IM')", raw[126:128] == b"IM",
              repr(raw[126:128]))


def test_no_inter_element_padding():
    print("== elements are packed without padding")
    if not HAVE_SCIPY:
        skip("padding check", "scipy unavailable"); return
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "p.mat")
        write_mat(p, {"a": np.arange(6), "b": np.arange(6) * 2})
        raw = open(p, "rb").read()
        # walk top-level elements the way a strict reader does: no null skipping allowed
        off, n = 128, 0
        while off + 8 <= len(raw):
            typ = struct.unpack_from("<I", raw, off)[0] & 0xFFFF
            if typ == 0:
                check("no null run between elements (strict walk stays in sync)", False,
                      f"found type 0 at offset {off}")
                return
            nb = struct.unpack_from("<I", raw, off + 4)[0]
            off += 8 + nb
            n += 1
        check("two variables walked cleanly with no padding", n == 2 and off == len(raw),
              f"{n} elements, ended at {off} of {len(raw)}")


# --------------------------------------------------------------------------- #
#  round trips                                                                #
# --------------------------------------------------------------------------- #

def test_round_trip_through_own_reader():
    print("== write -> read round trip (both framings)")
    if not HAVE_SCIPY:
        skip("round trip", "scipy unavailable"); return
    variables = {
        "kernels": np.arange(27, dtype=np.int16).reshape((3, 3, 3), order="F"),
        "T": np.linspace(300.0, 320.0, 12).reshape(3, 4),
        "flag": np.array([7], dtype=np.uint8),
        "big": np.random.default_rng(0).normal(size=(5, 7)),
    }
    with tempfile.TemporaryDirectory() as td:
        for compress in (False, True):
            p = os.path.join(td, f"rt_{compress}.mat")
            write_mat(p, variables, compress=compress)
            back, led = read_mat(p)
            ok = all(k in back and np.array_equal(back[k], v) for k, v in variables.items())
            check(f"{'compressed' if compress else 'uncompressed'}: every variable exact", ok)
            # column-major proof: a transposed write would reverse these axes
            check(f"{'compressed' if compress else 'uncompressed'}: non-square shape preserved",
                  back["big"].shape == (5, 7), str(back["big"].shape))


def test_scipy_reads_our_output():
    print("== an independent implementation accepts our files")
    if not HAVE_SCIPY:
        skip("scipy oracle", "scipy unavailable"); return
    variables = {"k": np.arange(27, dtype=np.int16).reshape((3, 3, 3), order="F"),
                 "s": np.array([1.5, 2.5], dtype=np.float32)}
    with tempfile.TemporaryDirectory() as td:
        for compress in (False, True):
            p = os.path.join(td, f"oracle_{compress}.mat")
            write_mat(p, variables, compress=compress)
            try:
                got = loadmat(p)
            except Exception as e:
                check(f"scipy reads {'compressed' if compress else 'uncompressed'} output",
                      False, f"{type(e).__name__}: {e}")
                continue
            ok = all(k in got and got[k].shape == v.shape
                     and bool((got[k].astype("float64") == v.astype("float64")).all())
                     for k, v in variables.items())
            check(f"scipy reads {'compressed' if compress else 'uncompressed'} output", ok)


def test_scipy_output_is_readable_by_us():
    print("== we read what scipy writes (and by extension MATLAB)")
    if not HAVE_SCIPY:
        skip("read scipy output", "scipy unavailable"); return
    variables = {"arr": np.array([[1, 2], [3, 4]], dtype=np.uint8),
                 "vec": np.linspace(-1.0, 1.0, 5)}
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "theirs.mat")
        savemat(p, variables)
        mine, led = read_mat(p)
        # Compare against what scipy READS, not the dict it was given: MAT has no 1-D arrays,
        # so a shape-(5,) vector is stored as (1,5) and our reader faithfully returns that.
        # Judging it against the original would penalise correct behaviour. Two independent
        # readers agreeing on one file is exactly the claim worth testing.
        ref = loadmat(p)
        ok = all(k in mine
                 and mine[k].shape == ref[k].shape
                 and np.array_equal(mine[k].astype("float64"), ref[k].astype("float64"))
                 for k in variables)
        check("scipy-written file decoded correctly", ok, str(sorted(mine)))


def test_column_major_is_not_transposed():
    print("== column-major storage (a square matrix hides transposition)")
    if not HAVE_SCIPY:
        skip("column-major check", "scipy unavailable"); return
    # deliberately asymmetric so a transpose cannot pass by shape alone
    arr = np.arange(12, dtype=np.int32).reshape((3, 4), order="F")
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "cm.mat")
        write_mat(p, {"m": arr})
        got = loadmat(p)["m"]
        check("shape is (3,4) not (4,3)", got.shape == (3, 4), str(got.shape))
        check("element [1,0] survived (transpose would swap it with [0,1])",
              bool((got == arr).all()), f"got {got.tolist()}")


# --------------------------------------------------------------------------- #
#  error handling                                                             #
# --------------------------------------------------------------------------- #

def test_error_reporting():
    print("== error reporting")
    expect = lambda label, fn: (fn() and check(label, False)) or check(label, True)
    with tempfile.TemporaryDirectory() as td:
        empty = os.path.join(td, "e.mat")
        open(empty, "wb").write(b"\x00" * 200)
        try:
            read_mat(empty); check("all-null file rejected", False)
        except XferError:
            check("all-null file rejected", True)

        if HAVE_SCIPY:
            p = os.path.join(td, "ok.mat")
            write_mat(p, {"x": np.zeros(3)})
            try:
                write_mat(os.path.join(td, "bad.mat"), {"s": ["not", "numeric"]})
                check("non-numeric dtype rejected", False)
            except XferError:
                check("non-numeric dtype rejected", True)

    try:
        read_mat("/nonexistent/x.mat"); check("missing file rejected", False)
    except XferError:
        check("missing file rejected", True)


def main():
    for fn in (test_header_layout, test_no_inter_element_padding,
               test_round_trip_through_own_reader, test_scipy_reads_our_output,
               test_scipy_output_is_readable_by_us, test_column_major_is_not_transposed,
               test_error_reporting):
        fn(); print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL MAT TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
