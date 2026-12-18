#!/usr/bin/env bash
# test harness: generate demo data (if needed), then run the unit tests and
# the node web smoke tests.
#
# make_sample_data.py synthesizes the iteration sets over the committed
# quarter-ball cutaway geometries (idempotent; artifacts are gitignored).
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f data/demo_system/system.xcs ]; then
    echo "== generating sample data =="
    python3 make_sample_data.py
fi

echo "== unit tests =="
python3 tests/test_xcviz.py

if command -v node >/dev/null 2>&1; then
    echo ""
    echo "== web smoke tests =="
    node tests/test_web.mjs

    # full-stack integration test needs jsdom: npm install jsdom in the app
    # root, or point $JSDOM_PATH at a jsdom package directory
    if [ -n "${JSDOM_PATH:-}" ] || node -e "import('jsdom')" >/dev/null 2>&1; then
        echo ""
        echo "== integration tests (real backend + jsdom frontend) =="
        node tests/test_integration.mjs
    else
        echo ""
        echo "== integration tests: skipped (npm install jsdom for full-stack coverage) =="
    fi
else
    echo ""
    echo "== web smoke tests: skipped (node not found) =="
fi
