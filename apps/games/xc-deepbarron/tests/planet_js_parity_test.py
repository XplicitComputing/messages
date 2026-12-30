#!/usr/bin/env python3
"""Python/JS planet parity: the web kernel must evaluate the same Shape tree.

Both views render xdb_planet_data.js; if the JS evaluator drifts from PlanetField.evaluate,
the played world silently stops being the studied one. FP64 on both sides, seeded points
plus hand-picked probes at continents, mountains and ocean basins.
"""
import json
import random
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP / "bindings" / "python"))

import numpy as np  # noqa: E402
import xdb_excavate as excavate  # noqa: E402
import xdb_planet as planet_mod  # noqa: E402

JS_SNIPPET = """
const fs = require('fs');
eval(fs.readFileSync(process.argv[process.argv.length - 2], 'utf8')
       .replace('const XdbPlanetData', 'globalThis.XdbPlanetData'));
const { evaluate } = require(process.argv[process.argv.length - 1]);
const pts = JSON.parse(process.argv[process.argv.length - 3]);
process.stdout.write(JSON.stringify(pts.map(p => evaluate(XdbPlanetData, p))));
"""


def main() -> int:
    topo, meta = planet_mod.generate_demo_planet("deepbarron-demo")
    field = excavate.PlanetField.from_topology(topo)
    R = float(meta["radius_m"])
    rng = random.Random(7)
    points = []
    for _ in range(200):
        # uniform sphere directions at radii straddling the surface
        z = rng.uniform(-1, 1)
        theta = rng.uniform(0, 2 * np.pi)
        r_xy = np.sqrt(max(0.0, 1 - z * z))
        direction = np.array([np.cos(theta) * r_xy, z, np.sin(theta) * r_xy])
        points.append((direction * R * rng.uniform(0.9, 1.15)).tolist())
    # probes at named features: continents, mountain peaks, ocean basins
    for key in ("continent_dirs", "mountain_dirs", "basin_dirs"):
        for direction in meta[key]:
            d = np.array(direction)
            points.append((d * R).tolist())          # exactly at sea level
            points.append((d * (R + 5000.0)).tolist())
    expected = field.evaluate(np.array(points))
    out = subprocess.run(
        ["node", "-e", JS_SNIPPET, json.dumps(points),
         str(APP / "web" / "xdb_planet_data.js"), str(APP / "web" / "xdb_planet_kernel.js")],
        capture_output=True, text=True)
    if out.returncode != 0:
        print(f"FAIL node kernel error: {out.stderr.strip()[:300]}")
        return 1
    got = json.loads(out.stdout)
    worst = max(abs(a - b) for a, b in zip(expected, got))
    if worst > 1e-6 * R:
        print(f"FAIL python/JS planet parity: worst deviation {worst:.3e} m over "
              f"{len(points)} points")
        return 1
    print(f"planet_js_parity_test: all checks passed (worst {worst:.3e} m, {len(points)} points)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
