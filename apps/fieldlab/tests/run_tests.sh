#!/bin/bash
# Test harness for xc-fieldlab (python package):
#   [1/3] python unit tests (unittest)
#   [2/3] sample data generation (bundled data/ is used if scipy is absent)
#   [3/3] flux sanity checks on the generated/bundled data
# Optional: if cpp/flux_check.cpp is present, a fourth step builds it and
# cross-checks net flux against python at 1e-9 relative tolerance.
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
RUN=$ROOT/test_runs
python3 -c "import shutil; shutil.rmtree('$RUN', ignore_errors=True)"
mkdir -p "$RUN/data"

echo "== [1/3] python unit tests"
(cd "$ROOT" && python3 -m unittest discover -s tests -v) 2>&1 | tee "$RUN/unit_tests.log"

# Prefer freshly generated data; fall back to the bundled copy when scipy is unavailable.
if python3 -c "import scipy" 2>/dev/null; then
    echo "== [2/3] generate sample data"
    python3 "$ROOT/make_sample_data.py" "$RUN/data" 2>&1 | tee "$RUN/sample_data.log"
else
    echo "== [2/3] using bundled sample data (scipy not available)"
    cp "$ROOT"/data/*.xcg "$ROOT"/data/*.xco "$RUN/data/"
fi
DATA=$RUN/data
[ -f "$DATA/cube_hex.xcg" ] || DATA=$ROOT/data

echo "== [3/3] flux sanity checks (Gauss theorem, tolerance 1e-9 relative)"
check() { # mesh field expected_net
    local mesh=$1 field=$2 expect=$3 lu=""
    [ "$mesh" = "cube_tet.xcg" ] && lu="--length-units 2"   # 2 == mm
    local net
    net=$(python3 "$ROOT/xc-fieldlab.py" flux "$DATA/$field" --mesh "$DATA/$mesh" $lu \
          | grep '^NET_FLUX' | awk '{print $2}')
    python3 -c '
import sys
a, b = float(sys.argv[1]), float(sys.argv[2])
scale = max(1.0, abs(a), abs(b))
if abs(a - b) > 1e-9 * scale:
    print(f"MISMATCH: got {a}, expected {b}")
    sys.exit(1)
print(f"  OK  {sys.argv[3]} + {sys.argv[4]} : net_flux={a} (expected {b})")' \
        "$net" "$expect" "$mesh" "$field"
}
# v=(x,0,0) through the unit cube: net flux = volume = 1 m^3
check cube_hex.xcg linear_v.xco 1.0
check cube_tet.xcg linear_v.xco 1.0
# divergence-free fields: net flux = 0
check cube_hex.xcg uniform_v.xco 0.0
check cube_hex.xcg rotation_v.xco 0.0
check cube_tet.xcg uniform_v.xco 0.0
check cube_tet.xcg rotation_v.xco 0.0

echo "== [4/4] cross-language flux consistency (optional)"
if [ -f "$ROOT/cpp/flux_check.cpp" ]; then
    bash "$ROOT/cpp/build.sh" 2>&1 | tee "$RUN/cpp_build.log"
    for mesh in cube_hex.xcg cube_tet.xcg; do
        for field in uniform_v.xco linear_v.xco rotation_v.xco; do
            lu=""
            [ "$mesh" = "cube_tet.xcg" ] && lu="--length-units 2"   # 2 == mm
            py_net=$(python3 "$ROOT/xc-fieldlab.py" flux "$DATA/$field" \
                     --mesh "$DATA/$mesh" $lu | grep '^NET_FLUX' | awk '{print $2}')
            cpp_net=$("$ROOT/cpp/flux_check" "$DATA/$mesh" "$DATA/$field" $lu \
                     | grep '^NET_FLUX' | awk '{print $2}')
            echo "  $mesh + $field : python=$py_net cpp=$cpp_net"
            python3 -c '
import sys
a, b = float(sys.argv[1]), float(sys.argv[2])
scale = max(1.0, abs(a), abs(b))
if abs(a - b) > 1e-9 * scale:
    print(f"MISMATCH: python={a} cpp={b}")
    sys.exit(1)' "$py_net" "$cpp_net"
        done
    done
else
    echo "  skipped (cpp/flux_check.cpp not in this package)"
fi
echo "ALL TEST RUNS PASSED"
