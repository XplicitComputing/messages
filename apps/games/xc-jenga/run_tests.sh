#!/usr/bin/env bash
# run_tests.sh — full verification chain for jenga3d.
set -u
cd "$(dirname "$0")"
fail=0

echo "== 1. JS logic core (node) =="
node web/test_jenga.mjs || fail=1

echo "== 1b. Collapse kinetics engine (web/collapse.js) =="
node web/test_collapse.mjs || fail=1

echo "== 2. Python core mirror =="
python3 test_core.py || fail=1

echo "== 3. Cross-language parity (Python == JS) =="
python3 parity.py || fail=1

echo "== 4. GUI launcher selftest (headless serve) =="
python3 xc-jenga3d-gui.py --selftest || fail=1

echo "== 5. Control-plane artifacts =="
python3 control_plane.py || fail=1
python3 -c "import json; json.load(open('session.json')); d=json.load(open('demo_snapshot.json')); assert d['schema']=='xc.jenga.snapshot/1'" && echo "  session + snapshot JSON valid" || fail=1

echo "== 6. Collapse final-state dump (kinetics -> previews/collapse_final.json) =="
node web/collapse_dump.mjs || fail=1

echo "== 7. Preview renders (software renderer) =="
python3 preview_render.py
rc=$?
if [ $rc -eq 2 ]; then echo "  preview render skipped (numpy/Pillow missing)";
elif [ $rc -ne 0 ]; then fail=1; fi

echo "== 8. TUI demo session =="
mkdir -p previews
python3 xc-jenga3d-tui.py --demo > previews/tui_session.txt || fail=1
grep -q "TOWER COLLAPSED" previews/tui_session.txt && echo "  TUI demo reached collapse OK (capture: previews/tui_session.txt)" || { echo "  TUI demo did not collapse"; fail=1; }

echo "== 9. Browser selftest (headless Chromium; exit 2 = env skip) =="
python3 xc-jenga3d-gui.py --browser-selftest
rc=$?
if [ $rc -eq 2 ]; then echo "  browser selftest skipped (no usable Chromium in this environment)";
elif [ $rc -ne 0 ]; then fail=1; fi

if [ $fail -eq 0 ]; then echo "=== ALL GREEN — jenga3d verified ==="; else echo "=== FAILURES ==="; exit 1; fi
