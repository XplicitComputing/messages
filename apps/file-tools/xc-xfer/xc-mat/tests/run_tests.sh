#!/usr/bin/env bash
# run_tests.sh -- xc-mat test harness.
#
# scipy.io is used as an ORACLE, never as a runtime dependency: the app itself is pure
# stdlib + numpy, but tests cross-check against an independent MAT implementation that reads
# what MATLAB writes. Without scipy those checks report a skip rather than failing.
set -eu
cd "$(dirname "$0")/.."

tolerate_warning() { local rc=0; "$@" || rc=$?
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then echo "unexpected exit $rc: $*" >&2; return "$rc"; fi
    return 0; }

echo "== unit + oracle cross-check tests"
python3 tests/test_mat.py || exit 1

mkdir -p _scratch
SAMPLE="${XC_MAT_SAMPLE:-}"
if [ -n "$SAMPLE" ] && [ -f "$SAMPLE" ]; then
    echo
    echo "== CLI smoke against a genuine MATLAB file: $SAMPLE"
    tolerate_warning python3 xc-mat.py info "$SAMPLE" | head -4
else
    echo
    echo "== (skip) set XC_MAT_SAMPLE=/path/to/file.mat to exercise real MATLAB output"
fi

echo
echo "ALL xc-mat TESTS PASSED"
