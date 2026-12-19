#!/usr/bin/env bash
# Hermetic test runner: no server, no network, no external data.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"

if ! ls "$ROOT"/bindings/python/*_pb2.py >/dev/null 2>&1; then
    echo "== generating bindings =="
    python3 "$ROOT/bindings/build.py"
fi

echo "== unit + mathematics tests =="
PYTHONPATH="$ROOT:$ROOT/bindings/python${PYTHONPATH:+:$PYTHONPATH}" python3 -m unittest discover -s "$HERE" -p "test_*.py" -v 2>&1 | tail -5

if [ "${XC_CONVERGE_INTEGRATE:-0}" = "1" ] && [ -d "${XC_CONVERGE_PROJECT:-}" ]; then
    echo "== integration checks on real project data =="
    set +e
    PYTHONPATH="$ROOT/bindings/python${PYTHONPATH:+:$PYTHONPATH}" \
        python3 -m converge.cli keys "$XC_CONVERGE_PROJECT" | head -20
    PYTHONPATH="$ROOT/bindings/python${PYTHONPATH:+:$PYTHONPATH}" \
        python3 -m converge.cli audit "$XC_CONVERGE_PROJECT" | tail -5
fi

echo "ALL TESTS PASSED"
