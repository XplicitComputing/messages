#!/usr/bin/env bash
# xc-testbed test suite: every module carries its own exact-invariant checks.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
failed=0
# Every module carrying self-checks must be listed. xctb_vehicle was absent from this list, which is how
# a failing check inside it went unnoticed while the suite still printed ALL TESTS PASSED.
for mod in xctb_physics xctb_events xctb_session xctb_scene xctb_bundle xctb_vehicle; do
    echo "--- $mod ---"
    if python3 "$mod.py"; then
        :                                   # module exits non-zero on failure
    else
        echo "FAILED: $mod" >&2
        failed=1
    fi
done

echo "--- end-to-end demo (expect exit 0 with a resolvable reference) ---"
if python3 xc-testbed.py --reference ref_geometry.xcg >/dev/null 2>&1; then
    echo "demo OK"
else
    code=$?
    if [ "$code" = "3" ]; then
        echo "demo returned Warning (3): reference not resolvable in this checkout"
    else
        echo "FAILED: demo exited $code" >&2
        failed=1
    fi
fi

echo "--- web kernel parity (python vs javascript) ---"
if python3 web/tests/parity_test.py; then :; else echo "FAILED: kernel parity" >&2; failed=1; fi

echo "--- web contact solver (multi-body physics assertions) ---"
if node web/tests/contact_test.js; then :; else echo "FAILED: contact solver" >&2; failed=1; fi

echo "--- implicit shape geometry vs brute force ---"
if python3 web/tests/sdf_test.py; then :
else
    echo "FAILED: SDF geometry validation" >&2
    failed=1
fi

echo "--- web shader static checks (no GPU required) ---"
if python3 web/tests/shader_static_test.py; then :
else
    echo "FAILED: shader static checks" >&2
    failed=1
fi

if [ "$failed" -eq 0 ]; then echo "xc-testbed: ALL TESTS PASSED"; else echo "xc-testbed: FAILURES" >&2; fi
exit "$failed"
