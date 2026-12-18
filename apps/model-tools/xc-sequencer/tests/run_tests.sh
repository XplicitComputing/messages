#!/bin/bash
# Test harness for xc-sequencer (house pattern: logs land in test_runs/).
#   [1/6] python unit tests (unittest; includes a live loopback HTTP round trip)
#   [2/6] CLI smoke over the bundled stress fixture -- house Status semantics
#   [3/6] editing verbs: dry-run default, surgical write, deletion hazard guard
#   [4/7] rendering: well-formed SVG, determinism, overview folding
#   [5/7] dimensional gates (G3xx) on generated fixtures
#   [6/7] browser view wiring (serve verb)
#   [7/7] SSH posture: CLI needs no terminal; render is diffable across sessions
set -eo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
RUN=$ROOT/test_runs
mkdir -p "$RUN/edit_demo"

echo "== [1/7] python unit tests"
(cd "$ROOT" && python3 -m unittest discover -s tests -v) 2>&1 | tee "$RUN/unit_tests.log"

STRESS=$ROOT/data/meshgen_stress.json
CLEAN=$ROOT/data/clean_system.xcs
[ -f "$STRESS" ] || { echo "  skipped (no data/meshgen_stress.json)"; exit 0; }

echo "== [2/7] CLI smoke over bundled fixtures"
python3 "$ROOT/xc-sequencer.py" info "$STRESS" > "$RUN/info.log" 2>&1
grep -q "commands *96" "$RUN/info.log" || { echo "MISMATCH: expected 96 commands"; exit 1; }
echo "  OK  info reports the 96-node stress fixture"

set +e
python3 "$ROOT/xc-sequencer.py" check "$STRESS" > "$RUN/check_stress.log" 2>&1; STRESS_RC=$?
python3 "$ROOT/xc-sequencer.py" check "$CLEAN"  > "$RUN/check_clean.log"  2>&1; CLEAN_RC=$?
set -eo pipefail
[ "$STRESS_RC" = "3" ] || { echo "MISMATCH: stress fixture should warn (3), got $STRESS_RC"; exit 1; }
echo "  OK  stress fixture exits 3 (Warning) -- outliers flagged, nothing failed"
grep -q "loop-carried" "$RUN/check_stress.log" \
    || { echo "MISMATCH: expected a loop-carried annotation"; exit 1; }
echo "  OK  equalization_loop -> force_equilibrium classified as loop-carried"
if [ -f "$CLEAN" ]; then
    [ "$CLEAN_RC" = "0" ] || { echo "MISMATCH: clean system should pass (0), got $CLEAN_RC"; exit 1; }
    echo "  OK  clean system exits 0 (Complete)"
fi

echo "== [3/7] editing verbs"
OUT=$RUN/edit_demo/edited.xcs
python3 "$ROOT/xc-sequencer.py" add "$CLEAN" probe_step --script 0 > "$RUN/edit_add.log" 2>&1
grep -q "dry run" "$RUN/edit_add.log" || { echo "MISMATCH: edit must be dry-run by default"; exit 1; }
echo "  OK  edits are dry-run unless --out is given"

python3 "$ROOT/xc-sequencer.py" add "$CLEAN" probe_step --script 0 --out "$OUT" > "$RUN/edit_write.log" 2>&1
grep -q "wrote $OUT" "$RUN/edit_write.log" || { echo "MISMATCH: --out did not write"; exit 1; }
echo "  OK  --out writes the edited system"

set +e
python3 "$ROOT/xc-sequencer.py" rm "$STRESS" 'script[0].sequence[0]' > "$RUN/edit_rm.log" 2>&1; RM_RC=$?
set -eo pipefail
[ "$RM_RC" = "1" ] || { echo "MISMATCH: deleting a container must be refused without --yes (got $RM_RC)"; exit 1; }
grep -q "owns 95 nested" "$RUN/edit_rm.log" || { echo "MISMATCH: hazard message missing"; exit 1; }
echo "  OK  deletion of a container is refused and reports what it owns"

echo "== [4/7] rendering"
python3 "$ROOT/xc-sequencer.py" render "$STRESS" --out "$RUN/graph.svg" > "$RUN/render.log" 2>&1
grep -q "folded" "$RUN/render.log" || { echo "MISMATCH: overview mode should fold on the stress fixture"; exit 1; }
echo "  OK  overview render folds oversized subtrees"

python3 "$ROOT/xc-sequencer.py" render "$STRESS" --out "$RUN/graph_full.svg" --no-collapse \
    > "$RUN/render_full.log" 2>&1
grep -q "96 boxes" "$RUN/render_full.log" || { echo "MISMATCH: full detail should draw all 96"; exit 1; }
echo "  OK  full-detail render draws every instruction"

python3 - "$RUN/graph.svg" "$RUN/graph_full.svg" <<'PY' > "$RUN/render_check.log" 2>&1
import sys, xml.etree.ElementTree as ET
for p in sys.argv[1:]:
    root = ET.parse(p).getroot()          # raises if malformed
    n_rect = sum(1 for e in root.iter() if e.tag.endswith("rect"))
    assert n_rect > 0, f"{p}: no shapes drawn"
    print(f"  OK  {p.split('/')[-1]}: well-formed SVG, {n_rect} rects")
PY
cat "$RUN/render_check.log"

echo "== [5/7] dimensional gates (G3xx)"
python3 "$ROOT/make_sample_data.py" > "$RUN/sample_data.log" 2>&1
for case in clean conflict alias badunits stage; do
    python3 "$ROOT/xc-sequencer.py" check "$ROOT/data/dims_$case.xcs" \
        > "$RUN/dims_$case.log" 2>&1 || true
done
grep -q "G302" "$RUN/dims_conflict.log" || { echo "MISMATCH: K-vs-N conflict not caught"; exit 1; }
grep -q "G301" "$RUN/dims_badunits.log" || { echo "MISMATCH: unparseable units not caught"; exit 1; }
grep -q "G304" "$RUN/dims_stage.log"    || { echo "MISMATCH: stage convention mismatch not caught"; exit 1; }
grep -q "no findings" "$RUN/dims_clean.log" || { echo "MISMATCH: sound system raised something"; exit 1; }
echo "  OK  G301/G302/G304 fire on their fixtures; a sound system stays silent"

# aliasing is informational and must not change the verdict
grep -q "G303" "$RUN/dims_alias.log" || { echo "MISMATCH: aliased spellings not reported"; exit 1; }

echo "== [6/7] browser view wiring"
python3 "$ROOT/xc-sequencer.py" serve --help > "$RUN/serve_help.log" 2>&1 \
    || { echo "MISMATCH: serve verb is not wired"; exit 1; }
grep -q "loopback" "$RUN/serve_help.log" || { echo "MISMATCH: serve help should state loopback posture"; exit 1; }

set +e
python3 "$ROOT/xc-sequencer.py" serve "$ROOT/data/no_such_system.xcs" > "$RUN/serve_badpath.log" 2>&1
BAD_RC=$?
set -eo pipefail
[ "$BAD_RC" = "1" ] || { echo "MISMATCH: missing file should exit 1, got $BAD_RC"; exit 1; }
echo "  OK  serve verb wired; refuses a missing file instead of hanging"

echo "== [7/7] SSH posture"
# the terminal view must not be needed to *talk about* it: lazy import means --help works headless
env -u TERM python3 "$ROOT/xc-sequencer.py" tui --help > "$RUN/tui_help.log" 2>&1 \
    || { echo "MISMATCH: 'tui --help' should work without a terminal"; exit 1; }
echo "  OK  'tui --help' works with no TERM (curses imported lazily)"

# every read verb must run with stdout redirected, and report house Status faithfully
python3 "$ROOT/xc-sequencer.py" info  "$STRESS" > /dev/null 2>&1 || { echo "MISMATCH: info failed piped"; exit 1; }
set +e
python3 "$ROOT/xc-sequencer.py" check "$CLEAN" > /dev/null 2>&1; PIPED_CLEAN=$?
set -eo pipefail
[ "$PIPED_CLEAN" = "0" ] || { echo "MISMATCH: piped exit code lost ($PIPED_CLEAN)"; exit 1; }
echo "  OK  CLI runs piped and preserves exit status"

# deterministic rendering means a remote run can be diffed against a local one
python3 "$ROOT/xc-sequencer.py" render "$STRESS" --out "$RUN/r1.svg" > /dev/null 2>&1
python3 "$ROOT/xc-sequencer.py" render "$STRESS" --out "$RUN/r2.svg" > /dev/null 2>&1
cmp -s "$RUN/r1.svg" "$RUN/r2.svg" || { echo "MISMATCH: render not reproducible"; exit 1; }
echo "  OK  render is byte-reproducible (diffable across sessions)"
echo "ALL TEST RUNS PASSED"
