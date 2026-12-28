#!/usr/bin/env bash
# Hermetic test runner: no server, no network, no external data.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"

if ! ls "$ROOT"/bindings/python/*_pb2.py >/dev/null 2>&1; then
    echo "== generating bindings =="
    python3 "$ROOT/bindings/build.py"
fi

echo "== unit + CLI tests =="
PYTHONPATH="$ROOT:$ROOT/bindings/python${PYTHONPATH:+:$PYTHONPATH}" \
    python3 -m unittest discover -s "$HERE" -p "test_*.py" 2>&1 | tail -5

echo "== end-to-end demo =="
python3 "$ROOT/demo.py" >/dev/null

echo "ALL TESTS PASSED"
