#!/usr/bin/env bash
# run_tests.sh -- xc-obj test harness (sibling app of the xc-xfer umbrella)
#
# Exit 3 means Warning: succeeded, with a disclosed inference or loss. That is a pass
# here, so `set -e` alone would abort on the behaviour under test.
set -eu
cd "$(dirname "$0")/.."

tolerate_warning() {          # accept Complete(0) or Warning(3), fail on anything else
    local rc=0
    "$@" || rc=$?
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then
        echo "unexpected exit status $rc from: $*" >&2
        return "$rc"
    fi
    return 0
}

echo "== unit + region-preservation + round-trip tests"
python3 tests/test_obj.py || exit 1

UMBRELLA="$(pwd)/.."
mkdir -p _scratch
python3 "$UMBRELLA/make_sample_data.py" "$UMBRELLA/data" >/dev/null

echo
echo "== CLI smoke: surface mesh -> obj -> xcg (region names must survive)"
tolerate_warning python3 xc-obj.py from-obj tests/fixtures/shell.obj \
    -o _scratch/shell.xcg --ledger _scratch/shell.ledger.json \
    --regions-out _scratch/shell.regions.json

echo
echo "== CLI smoke: solid -> obj via explicit boundary extraction"
tolerate_warning python3 xc-obj.py to-obj "$UMBRELLA/data/ref.xcg" \
    -o _scratch/ref_boundary.obj --boundary

echo
echo "== a volume mesh must be refused without --boundary (OBJ cannot say 'inside')"
if python3 xc-obj.py to-obj "$UMBRELLA/data/ref.xcg" -o _scratch/ref_vol.obj 2>/dev/null; then
    echo "ERROR: writing TET4/HEX8 cells to OBJ should have failed" >&2; exit 1
fi
echo "  [PASS] volume elements rejected without --boundary"

echo
echo "== CLI smoke: round trip obj -> xcg -> obj"
cp tests/fixtures/shell.obj _scratch/shell.obj
python3 xc-obj.py info _scratch/shell.obj --regions _scratch/shell.regions.json || exit 1
tolerate_warning python3 xc-obj.py to-obj _scratch/shell.xcg -o _scratch/rt.obj \
    --regions _scratch/shell.regions.json
python3 xc-obj.py info _scratch/rt.obj >/dev/null || exit 1
echo "  [PASS] obj -> xcg -> obj round trip"

echo
echo "== CLI smoke: boundary surface reads back as a triangle shell"
tolerate_warning python3 xc-obj.py from-obj _scratch/ref_boundary.obj -o _scratch/rt.xcg
python3 "$UMBRELLA/xc-xfer.py" info _scratch/rt.xcg >/dev/null || exit 1
echo "  [PASS] boundary surface is a valid XC-Messages topology"

echo
echo "ALL xc-obj TESTS PASSED"
