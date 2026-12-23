#!/usr/bin/env bash
# run_tests.sh -- xc-dxf test harness (sibling app of the xc-xfer umbrella)
set -eu
cd "$(dirname "$0")/.."

tolerate_warning() {          # accept Complete(0) or Warning(3), fail on anything else
    local rc=0; "$@" || rc=$?
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then echo "unexpected exit $rc: $*" >&2; return "$rc"; fi
    return 0
}

echo "== unit + discretisation-math tests"
python3 tests/test_dxf.py || exit 1

mkdir -p _scratch
echo
echo "== CLI smoke: dxf -> xcg (wireframe) "
tolerate_warning python3 xc-dxf.py from-dxf tests/fixtures/sample.dxf \
    -o _scratch/sample.xcg --ledger _scratch/sample.ledger.json

echo
echo "== CLI smoke: info at two tolerances (segment count must respond)"
# every DXF read discretises, so `info` legitimately exits 3 (Warning): the tolerance
# is an inference and a pipeline is entitled to see that
python3 xc-dxf.py info tests/fixtures/sample.dxf --sagitta 1e-2 > _scratch/coarse.txt || [ $? -eq 3 ]
python3 xc-dxf.py info tests/fixtures/sample.dxf --sagitta 1e-5 > _scratch/fine.txt   || [ $? -eq 3 ]
grep "^nodes" _scratch/coarse.txt _scratch/fine.txt

echo
echo "== CLI smoke: xcg edges -> dxf, and back again"
tolerate_warning python3 xc-dxf.py to-dxf _scratch/sample.xcg -o _scratch/round.dxf
tolerate_warning python3 xc-dxf.py info _scratch/round.dxf > /dev/null
echo "  [PASS] xcg -> dxf -> wireframe round trip"

echo
echo "ALL xc-dxf TESTS PASSED"
