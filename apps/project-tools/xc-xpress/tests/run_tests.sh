#!/usr/bin/env bash
# Hermetic suite — no server, no network, synthetic fixtures only.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! ls bindings/python/*_pb2.py >/dev/null 2>&1; then
    echo "== generating bindings =="
    python3 bindings/build.py
fi
export PYTHONPATH="$PWD:$PWD/bindings/python${PYTHONPATH:+:$PYTHONPATH}"
python3 -m unittest discover -s tests -p "test_*.py" -v
 echo "ALL TESTS PASSED"
