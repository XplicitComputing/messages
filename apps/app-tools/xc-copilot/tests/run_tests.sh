#!/usr/bin/env bash
# run_tests.sh -- xc-copilot test harness (no external dependencies; LLM optional)
set -eu
cd "$(dirname "$0")/.."

LOG_DIR=test_runs
mkdir -p "$LOG_DIR"
STAMP=$(date +%Y%m%d_%H%M%S)

echo "== unit tests (hermetic, no LLM) =="
python3 tests/test_copilot.py 2>&1 | tee "$LOG_DIR/unit_tests_${STAMP}.log"

echo
echo "== demo: offline verification =="
python3 demo.py "$LOG_DIR/demo_offline_${STAMP}" --offline 2>&1 | tee "$LOG_DIR/demo_offline_${STAMP}.log"

# optional LLM pass: llama-cli (no HTTP; works in constrained sandboxes) or a server
if [ -n "${CLI_MODEL:-}" ]; then
    echo
    echo "== demo: LLM verification via llama-cli (${CLI_MODEL}) =="
    python3 demo.py "$LOG_DIR/demo_llm_${STAMP}" --llama-cli "$CLI_MODEL" \
        2>&1 | tee "$LOG_DIR/demo_llm_${STAMP}.log"
elif [ -n "${LLAMA_SERVER_URL:-}" ]; then
    echo
    echo "== demo: LLM verification against ${LLAMA_SERVER_URL} =="
    python3 demo.py "$LOG_DIR/demo_llm_${STAMP}" --server-url "$LLAMA_SERVER_URL" \
        2>&1 | tee "$LOG_DIR/demo_llm_${STAMP}.log"
fi

echo
echo "logs in $LOG_DIR/"
