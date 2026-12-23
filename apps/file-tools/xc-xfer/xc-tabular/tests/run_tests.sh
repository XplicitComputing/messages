#!/usr/bin/env bash
# run_tests.sh -- xc-tabular test harness (sibling app of the xc-xfer umbrella)
set -eu
cd "$(dirname "$0")/.."

tolerate_warning() {          # accept Complete(0) or Warning(3), fail on anything else
    local rc=0; "$@" || rc=$?
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then echo "unexpected exit $rc: $*" >&2; return "$rc"; fi
    return 0
}

echo "== unit + interleaving + classification tests"
python3 tests/test_tabular.py || exit 1

UMBRELLA="$(pwd)/.."
mkdir -p _scratch
python3 "$UMBRELLA/make_sample_data.py" "$UMBRELLA/data" >/dev/null

echo
echo "== CLI smoke: xco -> csv -> xco (components must not transpose)"
tolerate_warning python3 xc-tabular.py to-csv "$UMBRELLA/data/T.xco" "$UMBRELLA/data/v.xco" \
    -o _scratch/fields.csv --mesh "$UMBRELLA/data/ref.xcg"
head -6 _scratch/fields.csv
tolerate_warning python3 xc-tabular.py from-csv _scratch/fields.csv --outdir _scratch/csvout

echo
echo "== CLI smoke: info on the table we just wrote"
python3 xc-tabular.py info _scratch/fields.csv || exit 1

echo
echo "== CLI smoke: classify against a real mesh (v is node-indexed, T too)"
tolerate_warning python3 xc-tabular.py classify _scratch/csvout/*.xco --mesh "$UMBRELLA/data/ref.xcg"

echo
echo "ALL xc-tabular TESTS PASSED"
