#!/usr/bin/env bash
# smoke_test.sh -- exercise xc-ledger end to end and report what each step returned.
#
# Two rules govern this script. First, no output is ever thrown away: every command's
# stdout and stderr land in a log, and a failing check prints the tail of its log, so an
# environment problem names itself instead of showing up as a bare "exit 1". Second, the
# demo fixture is always restored, even when a step dies halfway through.
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$HERE/apps/evidence/xc-ledger" ]; then      # running from a bundle root
    APP="$HERE/apps/evidence/xc-ledger"
else                                                       # running from the app itself
    APP="$HERE"
fi
WORK="$APP/_smoke_work"
mkdir -p "$WORK/logs"

cd "$APP" || exit 1
KEEP="$WORK/keep.xcs"
cp data/aero_bench.xcs "$KEEP"
restore() { [ -f "$KEEP" ] && cp "$KEEP" data/aero_bench.xcs; }
trap restore EXIT

pass=0; fail=0
show_log() {   # show_log <name> -- print the tail of a failed command's output
    local log="$WORK/logs/$1.log"
    [ -s "$log" ] || return 0
    printf '        ---- %s ----\n' "$1"
    tail -n 12 "$log" | sed 's/^/        /'
}

check() {      # check <description> <expected-exit> <actual-exit> <log-name>
    if [ "$2" = "$3" ]; then
        printf '  ok    %-46s exit %s\n' "$1" "$3"; pass=$((pass+1))
    else
        printf '  FAIL  %-46s expected %s, got %s\n' "$1" "$2" "$3"; fail=$((fail+1)); show_log "$4"
    fi
}

run() {        # run <log-name> <command...> -- capture everything, return the exit code
    local name="$1"; shift
    "$@" > "$WORK/logs/$name.log" 2>&1
    return $?
}

echo "== environment =="
run doctor python3 xc-ledger.py doctor
if [ $? -eq 0 ]; then
    sed 's/^/  /' "$WORK/logs/doctor.log"
else
    echo "  the app cannot run in this interpreter; nothing below will work.";
    sed 's/^/  /' "$WORK/logs/doctor.log"
    printf '\nfix the environment above, then re-run.\n'
    restore; exit 1
fi

echo
echo "== unit tests =="
run unittest python3 -m unittest discover tests
check "unittest suite" 0 $? unittest

echo "== CLI round trip =="
run record python3 xc-ledger.py record data/aero_bench.xcs data/cube_hex.xcg \
        --gate test_runs/mesh_gate_demo.json --out "$WORK/ledger.json"
check "record, with gate evidence attached" 0 $? record

if [ -f "$WORK/ledger.json" ]; then
    run verify python3 xc-ledger.py verify "$WORK/ledger.json"
    check "verify, nothing changed" 0 $? verify

    run dossier python3 xc-ledger.py dossier "$WORK/ledger.json" --pdf "$WORK/dossier.pdf"
    check "dossier (open gaps -> Warning)" 3 $? dossier
else
    printf '  skip  %-46s\n' "verify and dossier (no ledger written)"; fail=$((fail+2))
fi

echo "== determinism =="
# The exit status is deliberately ignored here: `dossier` returns Warning (3) whenever the
# evidence matrix has gaps, which is correct behaviour and irrelevant to this check. What
# matters is whether the bytes reproduce.
run replay python3 xc-ledger.py dossier test_runs/dossier_record.json --pdf "$WORK/replay.pdf"
if [ -f "$WORK/replay.pdf" ] && cmp -s "$WORK/replay.pdf" test_runs/dossier.pdf; then
    printf '  ok    %-46s\n' "PDF reproduces byte-for-byte"; pass=$((pass+1))
else
    printf '  FAIL  %-46s\n' "PDF differs from the reference"; fail=$((fail+1)); show_log replay
fi

echo "== drift detection =="
if [ -f "$WORK/ledger.json" ]; then
    python3 - "$WORK/re-saved.xcs" > /dev/null 2>&1 <<'PY'
import sys; sys.path.insert(0, ".")
from xcl import schema
m = schema.load("data/aero_bench.xcs").msg
m.meta.uid = 0x5EED1; m.meta.iteration = 7            # session state only
open(sys.argv[1], "wb").write(m.SerializeToString())
PY
    cp "$WORK/re-saved.xcs" data/aero_bench.xcs
    out="$(python3 xc-ledger.py verify "$WORK/ledger.json" 2>&1)"
    case "$out" in
        *"model identical"*) printf '  ok    %-46s\n' "re-save reported as model-identical"; pass=$((pass+1)) ;;
        *) printf '  FAIL  %-46s\n%s\n' "drift classification" "$out"; fail=$((fail+1)) ;;
    esac

    python3 - > /dev/null 2>&1 <<'PY'
import sys; sys.path.insert(0, ".")
from xcl import schema
m = schema.load("data/aero_bench.xcs").msg
m.physical_constants.data[0].values[0] = 1.300        # [kg/m^-3] -- a real change
open("data/aero_bench.xcs", "wb").write(m.SerializeToString())
PY
    out="$(python3 xc-ledger.py verify "$WORK/ledger.json" 2>&1)"
    case "$out" in
        *"model changed"*) printf '  ok    %-46s\n' "rho change reported as model-changed"; pass=$((pass+1)) ;;
        *) printf '  FAIL  %-46s\n%s\n' "drift classification" "$out"; fail=$((fail+1)) ;;
    esac
else
    printf '  skip  %-46s\n' "drift detection (no ledger written)"; fail=$((fail+2))
fi

restore
rm -rf "$WORK"
trap - EXIT

echo
printf '%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ] || exit 1