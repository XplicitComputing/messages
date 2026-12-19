#!/usr/bin/env bash
# smoke_test.sh -- exercise xc-converge end to end and report what each step returned.
#
# Two rules govern this script, borrowed from its sibling apps: no output is ever thrown
# away (every command's stdout+stderr lands in a log, and a failing check prints the tail of
# its log so an environment problem names itself), and the demo fixture is always rebuilt
# from deterministic bytes so results are reproducible.
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$HERE/apps/verification/xc-converge" ]; then          # running from a bundle root
    APP="$HERE/apps/verification/xc-converge"
else
    APP="$HERE"
fi
LOG="$APP/test_runs/smoke.log"
mkdir -p "$APP/test_runs" "$APP/data"
: > "$LOG"

export PYTHONPATH="$APP/bindings/python${PYTHONPATH:+:$PYTHONPATH}"
PY="${PYTHON:-python3}"
FAIL=0

step() {   # step <description> <expected-exit> <command...>
    local desc="$1" want="$2"; shift 2
    echo "== $desc" | tee -a "$LOG"
    ( cd "$APP" && "$@" ) >>"$LOG" 2>&1
    local got=$?
    if [ "$got" = "$want" ]; then
        printf '   ok   exit %s\n' "$got"
    else
        printf '   FAIL exit %s (wanted %s)\n' "$got" "$want"
        tail -20 "$LOG"
        FAIL=1
    fi
}

step "bindings import"            0 "$PY" -c "import concept_pb2, spatial_pb2, vector_pb2"
step "unit + mathematics tests"   0 "$PY" -m unittest discover -s tests -p 'test_*.py'
step "build demo family"          0 "$PY" make_sample_data.py data/smoke_family
step "inspect"                    0 "$PY" xc-converge.py inspect data/smoke_family
step "study (analytic fixture)"   0 "$PY" xc-converge.py study \
        data/smoke_family/level_8 data/smoke_family/level_16 data/smoke_family/level_32 \
        --qoi Temperature --standard all
step "study + evidence + annotate" 0 "$PY" xc-converge.py study \
        data/smoke_family/level_8 data/smoke_family/level_16 data/smoke_family/level_32 \
        --qoi Temperature --evidence --annotate
step "evidence verify"            0 bash -c 'cd "$0" && '"$PY"' xc-converge.py evidence --verify "$(ls -d data/smoke_family/_converge_data/*/study.json | head -1)"' "$APP"

echo
if [ "$FAIL" = 0 ]; then echo "SMOKE TEST PASSED (log: $LOG)"; else echo "SMOKE TEST FAILED (see $LOG)"; fi
exit $FAIL
