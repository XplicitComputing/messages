#!/usr/bin/env bash
# run_tests.sh -- xc-stl test harness (sibling app of the xc-xfer umbrella)
#
# Exit status 3 means Warning: the operation succeeded but disclosed an inference or
# a loss. That is a pass for a conversion tool, so `set -e` alone would abort on the
# very behaviour under test -- hence `tolerate_warning`, which accepts 0 and 3 only.
set -eu
cd "$(dirname "$0")/.."

tolerate_warning() {          # run a command; accept Complete(0) or Warning(3)
    local rc=0
    "$@" || rc=$?
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then
        echo "unexpected exit status $rc from: $*" >&2
        return "$rc"
    fi
    return 0
}

echo "== unit + analytic-geometry + round-trip tests"
python3 tests/test_stl.py || exit 1

UMBRELLA="$(pwd)/.."
mkdir -p _scratch
echo
echo "== build reference mesh from the umbrella"
python3 "$UMBRELLA/make_sample_data.py" "$UMBRELLA/data" >/dev/null

echo
echo "== CLI smoke: xcg -> stl (ascii and binary)"
tolerate_warning python3 xc-stl.py to-stl "$UMBRELLA/data/ref.xcg" -o _scratch/ref.stl
tolerate_warning python3 xc-stl.py to-stl "$UMBRELLA/data/ref.xcg" -o _scratch/ref_bin.stl --encoding binary

echo
echo "== CLI smoke: info + check on both encodings"
for f in _scratch/ref.stl _scratch/ref_bin.stl; do
    echo "--- $f"
    python3 xc-stl.py info "$f" || exit 1
done
# a triangle soup is not guaranteed watertight, so `check` may legitimately warn (3)
tolerate_warning python3 xc-stl.py check _scratch/ref.stl --ledger _scratch/ref.ledger.json

echo
echo "== CLI smoke: stl -> xcg round trip"
tolerate_warning python3 xc-stl.py from-stl _scratch/ref.stl -o _scratch/rt.xcg --ledger _scratch/rt.ledger.json
python3 "$UMBRELLA/xc-xfer.py" info _scratch/rt.xcg >/dev/null

echo
echo "== ledger is valid JSON and carries the gate envelope"
python3 - <<'PY'
import json
doc = json.load(open("_scratch/ref.ledger.json"))
assert {"tool","version","status","inputs","fidelity"} <= set(doc), doc.keys()
print("  envelope keys ok:", sorted(doc["fidelity"]["counts"].items()))
PY

echo
echo "ALL xc-stl TESTS PASSED"
