#!/usr/bin/env bash
# xc-deepbarron test suite: every module carries its own exact-invariant checks.
#
# House rules honoured here: bindings are links, never copies (preflight), a missing fixture is an
# explicit skip rather than a silent pass, and exit codes mean 0 Complete / 3 Warning / else Error.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
APP="$PWD"
REPO_ROOT="$(cd ../../.. && pwd)"
failed=0

echo "--- preflight: bindings are links onto the canonical schema ---"
if python3 "$REPO_ROOT/bindings/link_apps.py" --check; then
    :
else
    echo "FAILED: binding links drifted or missing" >&2
    failed=1
fi

# Everything downstream imports the generated modules, so an unresolvable link set must stop here with
# instructions rather than surfacing later as a cryptic ImportError inside some unrelated check.
if ! python3 -c "import sys; sys.path.insert(0, 'bindings/python'); import vector_pb2" 2>/dev/null; then
    echo "FAILED: bindings/python does not resolve." >&2
    echo "        This app's schema and bindings are relative symlinks onto the repository root." >&2
    echo "        Extract it at the same depth inside a messages clone, or run:" >&2
    echo "            python3 <repo>/bindings/link_apps.py --copy" >&2
    exit 1
fi

# Every module carrying self-checks must be listed. xc-testbed learned this the hard way: a module
# absent from the list fails silently while the suite still prints ALL TESTS PASSED.
for mod in xdb_units xdb_tally xdb_world xdb_zone xdb_mine xdb_craft xdb_thermal xdb_solar xdb_grid \
           xdb_compute xdb_mint xdb_haul xdb_excavate xdb_campaign xdb_planet xdb_camera xdb_chains; do
    echo "--- $mod ---"
    if python3 "$mod.py"; then
        :
    else
        echo "FAILED: $mod" >&2
        failed=1
    fi
done

echo "--- entry point self-checks (determinism, round trip, tamper detection) ---"
if python3 xc-deepbarron.py --self-test; then
    :
else
    echo "FAILED: xc-deepbarron self-tests" >&2
    failed=1
fi

echo "--- end-to-end simulation (expect exit 0 with a clean audit) ---"
out="$APP/_harness.xcs"
if python3 xc-deepbarron.py sim --ticks 16 --seed 7 --out "$out" > "$APP/_harness.log" 2>&1; then
    echo "sim OK ($(wc -l < "$APP/_harness.log") lines of output)"
else
    code=$?
    if [ "$code" = "3" ]; then
        echo "sim returned Warning (3): see _harness.log"
    else
        echo "FAILED: sim exited $code" >&2
        tail -5 "$APP/_harness.log" >&2
        failed=1
    fi
fi

echo "--- conservation is exact across a re-read of the written System ---"
if python3 xc-deepbarron.py report "$out" > "$APP/_reread.log" 2>&1; then
    grep -q "audit clean" "$APP/_reread.log" \
        && echo "re-read audit clean" \
        || { echo "FAILED: re-read ledger did not audit clean" >&2; failed=1; }
else
    echo "FAILED: could not re-read $out" >&2
    failed=1
fi

echo "--- determinism: one seed, two runs, identical digest ---"
a=$(python3 xc-deepbarron.py sim --ticks 8 --seed 11 | grep digest)
b=$(python3 xc-deepbarron.py sim --ticks 8 --seed 11 | grep digest)
if [ "$a" = "$b" ] && [ -n "$a" ]; then
    echo "determinism OK"
else
    echo "FAILED: same seed produced different worlds ($a vs $b)" >&2
    failed=1
fi

echo "--- campaign mode: terminal verdict recorded and replayable from the .xcs ---"
if python3 xc-deepbarron.py sim --ticks 24 --seed 7 --campaign --out "$APP/_campaign.xcs" > "$APP/_campaign.log" 2>&1; then
    grep -q "^campaign: won" "$APP/_campaign.log" \
        && echo "campaign verdict OK" \
        || { echo "FAILED: campaign did not report a win" >&2; failed=1; }
else
    echo "FAILED: campaign sim exited $?" >&2; failed=1
fi
rm -f "$APP/_campaign.xcs" "$APP/_campaign.log"

echo "--- excavation tests (SDF mining model) ---"
if python3 tests/excavation_tests.py; then
    :
else
    echo "FAILED: excavation tests" >&2
    failed=1
fi

echo "--- dig demo: SDF excavation audits clean ---"
if python3 xc-deepbarron.py dig > /dev/null 2>&1; then
    echo "dig OK"
else
    echo "FAILED: dig exited $?" >&2; failed=1
fi

echo "--- planet: demo world generation, strata, water rule ---"
if python3 xc-deepbarron.py planet --out "$APP/_planet_check" > /dev/null 2>&1; then
    echo "planet OK"
else
    echo "FAILED: planet exited $?" >&2; failed=1
fi
python3 -c "import shutil; shutil.rmtree('$APP/_planet_check', ignore_errors=True)"

echo "--- planet previews (global, site, strata) ---"
if python3 make_planet_previews.py > /dev/null 2>&1; then
    echo "planet previews OK"
else
    echo "FAILED: planet preview generation" >&2; failed=1
fi

echo "--- excavation previews (ray-marched net field) ---"
if python3 make_excavation_previews.py > /dev/null 2>&1; then
    echo "previews OK"
else
    echo "FAILED: preview generation" >&2; failed=1
fi

echo "--- prospect: priced survey sweep audits clean ---"
if python3 xc-deepbarron.py prospect --seed 7 > /dev/null 2>&1; then
    echo "prospect OK"
else
    echo "FAILED: prospect exited $?" >&2; failed=1
fi

echo "--- WebGL viewer: Python/JS SDF parity and shader wiring ---"
if ! command -v node >/dev/null 2>&1; then
    echo "SKIP: no node in this environment (reported, not passed silently)"
else
    python3 tests/web_parity_test.py || { echo "FAILED: web parity" >&2; failed=1; }
    python3 tests/web_static_test.py || { echo "FAILED: web static checks" >&2; failed=1; }
    python3 tests/planet_js_parity_test.py || { echo "FAILED: planet JS parity" >&2; failed=1; }
    python3 tests/explorer_static_test.py || { echo "FAILED: explorer static checks" >&2; failed=1; }
fi

echo "--- a fabricated kilogram must be caught, not shrugged at ---"
if python3 tests/tamper_check.py; then
    :
else
    echo "FAILED: tampering was not reported as an error" >&2
    failed=1
fi

echo "--- C++ cross-check: the same System read back through libprotobuf ---"
if ! command -v protoc >/dev/null 2>&1 || ! command -v g++ >/dev/null 2>&1; then
    echo "SKIP: no protoc/g++ toolchain in this environment (reported, not passed silently)"
else
    if python3 xc-deepbarron.py sim --ticks 6 --seed 5 --out "$APP/_crosscheck.xcs" >/dev/null 2>&1; then
        if [ ! -x "$APP/cpp/build/ledger_crosscheck" ] || \
           [ "$APP/cpp/ledger_crosscheck.cpp" -nt "$APP/cpp/build/ledger_crosscheck" ]; then
            "$APP/cpp/build.sh" >/dev/null 2>&1 || { echo "FAILED: cross-check build" >&2; failed=1; }
        fi
        if [ -x "$APP/cpp/build/ledger_crosscheck" ] && \
           "$APP/cpp/build/ledger_crosscheck" "$APP/_crosscheck.xcs" | tail -4; then
            echo "C++ parity OK"
        else
            echo "FAILED: C++ cross-check rejected the System Python wrote" >&2
            failed=1
        fi
        rm -f "$APP/_crosscheck.xcs"
    else
        echo "FAILED: could not write a System for the C++ cross-check" >&2
        failed=1
    fi
fi

rm -f "$out" "$APP/_harness.log" "$APP/_reread.log" "$APP/_xcheck.xcs"

if [ "$failed" = "0" ]; then
    echo "ALL TESTS PASSED"
else
    echo "TESTS FAILED" >&2
fi
exit "$failed"