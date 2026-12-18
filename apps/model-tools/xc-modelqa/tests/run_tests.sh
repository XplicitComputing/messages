#!/usr/bin/env bash
# run_tests.sh -- xc-modelqa test harness (no external dependencies)
set -euo pipefail
cd "$(dirname "$0")/.."

LOG_DIR=test_runs
mkdir -p "$LOG_DIR"
STAMP=$(date +%Y%m%d_%H%M%S)

expect_exit() {  # expect_exit <actual> <expected> <label>
    if [ "$1" -ne "$2" ]; then
        echo "FAIL: $3 -- exit code $1 (expected $2)"
        exit 1
    fi
    echo "exit code: $1 (expect $2) ok"
}

echo "== sample data generation =="
python3 make_sample_data.py 2>&1 | tee "$LOG_DIR/make_data_${STAMP}.log"

echo
echo "== unit tests =="
python3 tests/test_modelqa.py 2>&1 | tee "$LOG_DIR/unit_tests_${STAMP}.log"

echo
echo "== demo (verification against exact finding counts) =="
python3 xc-modelqa.py demo "$LOG_DIR/demo_out" 2>&1 | tee "$LOG_DIR/demo_${STAMP}.log"

echo
echo "== CLI: info on clean system =="
python3 xc-modelqa.py info data/clean_system.xcs 2>&1 | tee "$LOG_DIR/info_clean_${STAMP}.log"

echo
echo "== CLI: check clean system (expect exit 0) =="
set +e
python3 xc-modelqa.py check data/clean_system.xcs --geometry data/clean_geometry.xcg \
    --check-files --report "$LOG_DIR/check_clean_${STAMP}.json" \
    2>&1 | tee "$LOG_DIR/check_clean_${STAMP}.log"
rc=$?
set -e
expect_exit "$rc" 0 "clean system check"

echo
echo "== CLI: check broken system (expect exit 1) =="
set +e
python3 xc-modelqa.py check data/broken_system.xcs --check-files \
    --report "$LOG_DIR/check_broken_${STAMP}.json" --csv "$LOG_DIR/check_broken_${STAMP}.csv" \
    2>&1 | tee "$LOG_DIR/check_broken_${STAMP}.log"
rc=$?
set -e
expect_exit "$rc" 1 "broken system check"

echo
echo "== CLI: check length-mismatch system vs inch geometry (expect exit 3) =="
set +e
python3 xc-modelqa.py check data/length_mismatch.xcs --geometry data/mm_geometry.xcg \
    2>&1 | tee "$LOG_DIR/check_mismatch_${STAMP}.log"
rc=$?
set -e
expect_exit "$rc" 3 "length-mismatch check"

echo
echo "== CLI: check assumed-SI system vs inch geometry (expect exit 3) =="
set +e
python3 xc-modelqa.py check data/assumed_si.xcs --geometry data/mm_geometry.xcg \
    2>&1 | tee "$LOG_DIR/check_assumed_si_${STAMP}.log"
rc=$?
set -e
expect_exit "$rc" 3 "assumed-SI check"

echo
echo "== C++ cross-check (optional; skipped if no compiler/libs) =="
if command -v g++ >/dev/null 2>&1 && [ -f ../../lib/static/libxcmessages.a ]; then
    if bash cpp/build.sh -q 2>&1 | tee "$LOG_DIR/cpp_build_${STAMP}.log" \
       && ./cpp/model_census data/clean_system.xcs 2>&1 | tee "$LOG_DIR/cpp_census_${STAMP}.log"; then
        echo "C++ cross-check: OK"
    else
        echo "C++ cross-check: FAILED (see logs)"
    fi
else
    echo "(skipped: g++ or libxcmessages.a not found)" | tee "$LOG_DIR/cpp_skip_${STAMP}.log"
fi

echo
echo "logs in $LOG_DIR/"