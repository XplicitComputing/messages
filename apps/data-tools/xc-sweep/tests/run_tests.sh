#!/usr/bin/env bash
# Hermetic suite — no server, no network, no external data (Demo4a-dependent tests skip if absent).
# Usage: bash tests/run_tests.sh [-v]   (extra args pass through to unittest)
set -uo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/bindings/python${PYTHONPATH:+:$PYTHONPATH}"
fails=0
for t in tests/test_m*.py; do
  echo "=== $t ==="
  if python3 "$t" "$@" > .test_out.tmp 2>&1; then
    tail -1 .test_out.tmp
  else
    fails=$((fails+1))
    tail -25 .test_out.tmp
  fi
done
rm -f .test_out.tmp 2>/dev/null || true
echo "suites failed: $fails"
exit "$fails"
