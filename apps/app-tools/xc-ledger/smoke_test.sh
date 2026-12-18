#!/usr/bin/env bash
# smoke_test.sh -- exercise xc-ledger end to end and report what each step returned.
#
# Every check compares an actual exit code (or message) against the expected one, so a
# regression shows up as FAIL rather than as something quietly different. The demo fixture
# is restored at the end either way.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HERE/apps/evidence/xc-ledger"
WORK="$HERE/_smoke_work"
mkdir -p "$WORK"

cd "$APP" || exit 1
KEEP="$WORK/keep.xcs"
cp data/aero_bench.xcs "$KEEP"
restore() { cp "$KEEP" data/aero_bench.xcs; }
trap '[ -f "$KEEP" ] && cp "$KEEP" data/aero_bench.xcs' EXIT

pass=0; fail=0
check() {   # check <description> <expected-exit> <actual-exit>
    if [ "$2" = "$3" ]; then printf '  ok    %-46s exit %s\n' "$1" "$3"; pass=$((pass+1))
    else printf '  FAIL  %-46s expected %s, got %s\n' "$1" "$2" "$3"; fail=$((fail+1)); fi
}

echo "== unit tests =="
python3 -m unittest discover tests > /dev/null 2>&1; check "unittest suite (42 cases)" 0 $?

echo "== CLI round trip =="
python3 xc-ledger.py record data/aero_bench.xcs data/cube_hex.xcg \
        --gate test_runs/mesh_gate_demo.json --out "$WORK/ledger.json" > /dev/null 2>&1
check "record, with gate evidence attached" 0 $?

python3 xc-ledger.py verify "$WORK/ledger.json" > /dev/null 2>&1
check "verify, nothing changed" 0 $?

python3 xc-ledger.py dossier "$WORK/ledger.json" --pdf "$WORK/dossier.pdf" > /dev/null 2>&1
check "dossier (open gaps -> Warning)" 3 $?

echo "== determinism =="
python3 xc-ledger.py dossier test_runs/dossier_record.json --pdf "$WORK/replay.pdf" > /dev/null 2>&1
if cmp -s "$WORK/replay.pdf" test_runs/dossier.pdf; then
    printf '  ok    %-46s\n' "PDF reproduces byte-for-byte"; pass=$((pass+1))
else
    printf '  FAIL  %-46s\n' "PDF differs from the reference"; fail=$((fail+1))
fi

echo "== drift detection =="
python3 - "$WORK/re-saved.xcs" <<'PY'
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
    *) printf '  FAIL  %-46s (%s)\n' "drift classification" "$out"; fail=$((fail+1)) ;;
esac

python3 - <<'PY'
import sys; sys.path.insert(0, ".")
from xcl import schema
m = schema.load("data/aero_bench.xcs").msg
m.physical_constants.data[0].values[0] = 1.300        # [kg/m^-3] -- a real change
open("data/aero_bench.xcs", "wb").write(m.SerializeToString())
PY
out="$(python3 xc-ledger.py verify "$WORK/ledger.json" 2>&1)"
case "$out" in
    *"model changed"*) printf '  ok    %-46s\n' "rho change reported as model-changed"; pass=$((pass+1)) ;;
    *) printf '  FAIL  %-46s (%s)\n' "drift classification" "$out"; fail=$((fail+1)) ;;
esac

restore
rm -rf "$WORK"
trap - EXIT

echo
printf '%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ] || exit 1