#!/usr/bin/env bash
# run_tests.sh -- xc-meshqa test harness (no external dependencies)
set -eu
cd "$(dirname "$0")/.."

LOG_DIR=test_runs
mkdir -p "$LOG_DIR"
STAMP=$(date +%Y%m%d_%H%M%S)

echo "== unit tests =="
python3 tests/test_meshqa.py 2>&1 | tee "$LOG_DIR/unit_tests_${STAMP}.log"

echo
echo "== demo (verification against exact values) =="
python3 demo.py "$LOG_DIR/demo_out" 2>&1 | tee "$LOG_DIR/demo_${STAMP}.log"

echo
echo "logs in $LOG_DIR/"
