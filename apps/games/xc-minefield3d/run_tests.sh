#!/usr/bin/env bash
# run_tests.sh — full verification chain for the minefield3d app.
# Prereqs: python3+numpy, node. Pillow optional (previews skip). protoc optional (bindings pre-generated).
set -euo pipefail
cd "$(dirname "$0")"

command -v python3 >/dev/null 2>&1 || { echo "FAIL: python3 required"; exit 1; }
command -v node    >/dev/null 2>&1 || { echo "FAIL: node required (client suites)"; exit 1; }
python3 -c 'import numpy' 2>/dev/null || { echo "FAIL: numpy required — pip install numpy"; exit 1; }

echo "== [0/9] legacy validation gates =="   && PYTHONPATH=. python3 legacy/board_core.py \
                                             && PYTHONPATH=. python3 legacy/game2d.py | tail -n 1
echo "== [1/9] convention port =="           && python3 grid_core.py
echo "== [2/9] 3D core + scale check =="     && python3 game3d.py   | tail -n 1
echo "== [3/9] XCG wire spike =="            && python3 spike_xcg.py
echo "== [4/9] client logic (node) =="       && node web/test_game.js
echo "== [5/9] cross-language parity gate ==" && node web/parity.js > /dev/null && python3 parity.py
echo "== [6/9] replay + writers + control plane =="
python3 replay.py
python3 xcg_writer.py
python3 control_plane.py
echo "== [7/9] TUI demo session (capture) ==" && mkdir -p previews \
                                             && python3 xc-minefield3d-tui.py --demo | tee previews/tui_session.txt | tail -n 1
grep -q "DEMO SESSION COMPLETE" previews/tui_session.txt || { echo "FAIL: TUI capture incomplete"; exit 1; }
echo "== [8/9] GUI launcher selftest =="     && python3 xc-minefield3d-gui.py --selftest
echo "== [8b] browser shader-compile gate =="
if python3 xc-minefield3d-gui.py --browser-selftest; then :; else
    rc=$?; if [ $rc -eq 2 ]; then echo "   (skipped: no headless browser in this environment)";
    else exit $rc; fi
fi
if python3 -c 'import PIL' 2>/dev/null; then
    echo "== [9/9] preview renders (PNG) ==" && python3 preview_render.py | tail -n 1
else
    echo "== [9/9] previews SKIPPED (pip install pillow to enable) =="
fi

echo ""
echo "=== ALL GREEN — app verified ==="
