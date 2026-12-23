#!/usr/bin/env bash
# run_tests.sh -- xc-ply test harness (sibling app of the xc-xfer umbrella)
set -eu
cd "$(dirname "$0")/.."

tolerate_warning() {          # accept Complete(0) or Warning(3), fail on anything else
    local rc=0; "$@" || rc=$?
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 3 ]; then echo "unexpected exit $rc: $*" >&2; return "$rc"; fi
    return 0
}

echo "== unit + round-trip tests across all three encodings"
python3 tests/test_ply.py || exit 1

UMBRELLA="$(pwd)/.."
mkdir -p _scratch
python3 "$UMBRELLA/make_sample_data.py" "$UMBRELLA/data" >/dev/null

echo
echo "== CLI smoke: xcg -> ply in every encoding, then back"
for enc in ascii binary_little_endian binary_big_endian; do
    tolerate_warning python3 xc-ply.py to-ply "$UMBRELLA/data/ref.xcg" \
        -o "_scratch/ref_$enc.ply" --encoding "$enc" >/dev/null
    tolerate_warning python3 xc-ply.py from-ply "_scratch/ref_$enc.ply" \
        -o "_scratch/rt_$enc.xcg" >/dev/null
    echo "  [PASS] $enc round trip through the CLI"
done

echo
echo "== CLI smoke: info reports the encoding it read"
python3 xc-ply.py info _scratch/ref_binary_big_endian.ply | head -2

echo
echo "ALL xc-ply TESTS PASSED"
