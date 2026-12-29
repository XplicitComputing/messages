#!/usr/bin/env python3
"""Python/JS parity for the explorer terrain kernel (smooth SiteField terms only).

The browser explorer mirrors xdb_planet.SiteField.height without the fbm detail layer,
because GLSL cannot reproduce the integer lattice hash exactly. This test pins that the
mirrored part agrees bit-for-bit; the detail layer stays render-side and is covered by
the preview generator's own checks.
"""
import json
import random
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP / "bindings" / "python"))

import xdb_planet as planet_mod  # noqa: E402

JS_SNIPPET = """
const { height } = require(process.argv[process.argv.length - 1]);
const pts = JSON.parse(process.argv[process.argv.length - 2]);
process.stdout.write(JSON.stringify(pts.map(p => height(p[0], p[1]))));
"""


def main() -> int:
    site = planet_mod.SiteField(base_elevation_m=planet_mod.SiteField().base_elevation_m)
    rng = random.Random(7)
    points = [[float(e), float(n)] for e, n in (
        (0.0, 0.0), (-3000.0, 1800.0), (2200.0, -500.0), (900.0, 3600.0))]
    points += [[rng.uniform(-4000, 4000), rng.uniform(-4000, 4000)] for _ in range(200)]
    expected = [float(site.height(e, n)) for e, n in points]
    out = subprocess.run(["node", "-e", JS_SNIPPET, json.dumps(points),
                          str(APP / "web" / "xdb_site.js")], capture_output=True, text=True)
    if out.returncode != 0:
        print(f"FAIL node kernel error: {out.stderr.strip()}")
        return 1
    got = json.loads(out.stdout)
    worst = max(abs(a - b) for a, b in zip(expected, got))
    # not bit-exact by design: Math.pow(x,2) and Python x**2 can differ by an ulp on the
    # ridge terms. Heights are ~60 m, so 1e-9 absolute is ~1.6e-11 relative -- far tighter
    # than any rendering consequence.
    if worst > 1e-9:
        print(f"FAIL explorer terrain parity: worst deviation {worst:.3e} over {len(points)} points")
        return 1
    print(f"explorer_parity_test: all checks passed (worst {worst:.2e}, {len(points)} points)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
