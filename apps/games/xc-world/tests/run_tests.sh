#!/usr/bin/env bash
# xc-world test harness. House exit-code semantics: 0 Complete, 3 Warning, else Error.
# Every step prints evidence (command output), and the harness never aborts silently:
# a failing step is recorded and the final status reflects all failures.
set -u
cd "$(dirname "$0")/.."

FAILS=0
run() {
  local name="$1"; shift
  echo "--- $name"
  if "$@"; then
    echo "    [ok] $name"
  else
    local st=$?
    echo "    [FAIL] $name (exit $st)"
    FAILS=$((FAILS + 1))
  fi
}

RUNS=_runs
mkdir -p "$RUNS" tests/fixtures

echo "=== xc-world test suite ==="

run "sdf formula pins"        python3 tests/test_sdf_formulas.py
run "asset discipline"        python3 tests/test_assets.py

# determinism: two generations of the same seed must be byte-identical
rm -rf "$RUNS/w1" "$RUNS/w2"
python3 xc-world.py generate --seed suite-seed --out "$RUNS/w1" >/dev/null || FAILS=$((FAILS+1))
python3 xc-world.py generate --seed suite-seed --out "$RUNS/w2" >/dev/null || FAILS=$((FAILS+1))
run "determinism (byte-identical xcg)" bash -c \
  "cmp '$RUNS/w1/_geometry_data/0/world_suite-seed.xcg' '$RUNS/w2/_geometry_data/0/world_suite-seed.xcg'"
run "determinism (byte-identical SurfaceRadius.xco)" bash -c \
  "cmp '$RUNS/w1/_geometry_data/0/SurfaceRadius.xco' '$RUNS/w2/_geometry_data/0/SurfaceRadius.xco'"

run "validate gate exits 0"   python3 xc-world.py validate "$RUNS/w1"
run "info dumps tree"         bash -c "python3 xc-world.py info '$RUNS/w1' | head -4"

# parity fixtures straight from the reference implementation, then cross-language checks
python3 xc-world.py dump-fixture --seed suite-seed \
        --out tests/fixtures/parity.json >/dev/null || FAILS=$((FAILS+1))
run "py<->js evaluator + generator parity"  node tests/parity_test.mjs tests/fixtures/parity.json

# wire codec: python writes -> js reads/writes -> python parses; semantic equality
XCG="$RUNS/w1/_geometry_data/0/world_suite-seed.xcg"
run "codec round-trip (py->js->py)" bash -c \
  "node tests/codec_roundtrip.mjs '$XCG' '$RUNS/js_out.xcg' && python3 tests/_codec_check.py '$XCG' '$RUNS/js_out.xcg'"

# renderer smoke at low resolution (proves the CPU marcher path end to end)
run "render-preview smoke" bash -c \
  "python3 xc-world.py render-preview '$RUNS/w1' --out '$RUNS/smoke.png' --width 160 --height 90 --steps 72"

# editor/viewer pages must at least parse as served assets (no server-side JS execution here;
# this guards against truncated writes and missing script tags)
run "web assets present" bash -c \
  "for f in web/index.html web/editor.html web/shader.js web/xcw_sdf.js web/xcw_proto.js web/xcw_gen.js web/xcw_view.js; do test -s \$f || exit 1; done"

echo
if [ "$FAILS" -eq 0 ]; then
  echo "run_tests: ALL PASS (exit 0)"
  exit 0
fi
echo "run_tests: $FAILS STEP(S) FAILED"
exit 1
