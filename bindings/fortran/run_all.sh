#!/bin/bash
# run_all.sh -- build the bindings and run the full verification suite.
#
# Usage: ./run_all.sh [fortran_compiler]     (default: gfortran)
set -e
FC="${1:-gfortran}"

./build.sh "$FC"

echo
echo "== running tests =="
./build/test_wire
./build/test_messages
./build/test_tolerance

echo
echo "== example =="
./build/hello_vector

echo
echo "== cross-validation vs Google protobuf (development-time only) =="
if python3 -c "import google.protobuf" 2>/dev/null; then
    python3 test/xcheck.py | tail -3
else
    echo "(skipped: python protobuf not installed -- the bindings themselves need no protobuf runtime)"
fi

echo
echo "ALL CHECKS COMPLETE"
