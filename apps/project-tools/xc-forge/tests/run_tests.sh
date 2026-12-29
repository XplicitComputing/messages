#!/bin/bash
# Test harness for xc-forge (the app factory itself):
#   [1/2] python unit tests (unittest; mock-LLM-server integration included --
#         no real model, no network, deterministic)
#   [2/2] CLI demo end-to-end inside test_runs/ (offline-safe: forge -> gates
#         -> install into a sandbox apps-root -> discovery echo -> run)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
RUN=$ROOT/test_runs
rm -rf "$RUN"
mkdir -p "$RUN"

echo "== [1/2] python unit tests"
(cd "$ROOT" && python3 -m unittest discover -s tests -v) 2>&1 | tee "$RUN/unit_tests.log"

echo "== [2/2] CLI demo (forge -> gates -> install -> discovery echo -> run)"
python3 "$ROOT/xc-forge.py" demo --no-llm 2>&1 | tee "$RUN/demo.log"

grep -q "DEMO PASSED" "$RUN/demo.log" || { echo "demo did not pass"; exit 1; }
echo "ALL TEST RUNS PASSED"
