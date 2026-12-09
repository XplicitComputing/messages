#!/usr/bin/env bash
# run_tests.sh -- xc-xfer test harness (no external dependencies)
set -eu
cd "$(dirname "$0")/.."

echo "== unit + round-trip + golden-file tests"
python tests/test_xfer.py || exit 1

echo
echo "== CLI smoke: native files + exports to every format"
mkdir -p data
python make_sample_data.py data >/dev/null
python xc-xfer.py to-vtu data/ref.xcg data/T.xco data/v.xco -o data/ref.vtu
python xc-xfer.py to-vtk data/ref.xcg data/T.xco data/v.xco -o data/ref.vtk
python xc-xfer.py to-msh data/ref.xcg data/T.xco data/v.xco -o data/ref.msh

echo
echo "== CLI smoke: info on every format"
for f in data/ref.xcg data/ref.vtu data/ref.vtk data/ref.msh; do
    echo "--- $f"
    python xc-xfer.py info "$f" || exit 1
done

echo
echo "== CLI smoke: full conversion cycle (xcg -> vtu -> xcg)"
mkdir -p test_runs/cycle
python xc-xfer.py to-vtu data/ref.xcg data/T.xco data/v.xco -o test_runs/cycle/cycle.vtu
python xc-xfer.py from-vtu test_runs/cycle/cycle.vtu -o test_runs/cycle/cycle.xcg --fields-dir test_runs/cycle

echo
echo "== demo (round-trips + cross-format + fieldlab integration)"
python xc-xfer.py demo test_runs/demo_out || exit 1

echo
echo "ALL TESTS PASSED"
