#!/usr/bin/env bash
# test harness: generate demo data (if needed), then run the unit tests.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f data/demo_system/system.xcs ]; then
    echo "== generating sample data =="
    python3 make_sample_data.py
fi

echo "== unit tests =="
python3 tests/test_xcviz.py
