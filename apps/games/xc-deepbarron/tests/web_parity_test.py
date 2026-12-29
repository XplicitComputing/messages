#!/usr/bin/env python3
"""Python/JS SDF parity: the browser kernel must agree with the tested Python one.

A session played in WebGL is later promoted to a real study; if the two kernels drift,
the studied physics silently stops being the played physics. Both engines evaluate the
same primitives at hand-computed and seeded points, in FP64 on both sides.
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
import xdb_world as world  # noqa: E402

PRIMS = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,)),
         world.Primitive("cylinder", (3.0, -6.0, 0.0), (1.5, 4.0)),
         world.Primitive("box", (-6.0, -2.0, 2.0), (2.0, 1.0, 3.0))]

JS_SNIPPET = """
const { assetSdf, netSdf } = require(process.argv[process.argv.length - 1]);
const payload = JSON.parse(process.argv[process.argv.length - 2]);
const pts = JSON.parse(process.argv[process.argv.length - 3]);
if (payload.holes) process.stdout.write(JSON.stringify(pts.map(p => netSdf(p, payload.prims, payload.holes))));
else process.stdout.write(JSON.stringify(pts.map(p => assetSdf(p, payload.prims))));
"""


def main() -> int:
    rng = random.Random(7)
    points = [[3.0, -12.0, 0.0], [20.0, -12.0, 0.0], [6.0, -6.0, 0.0],
              [-4.0, -2.0, 2.0], [50.0, 50.0, 50.0]]
    points += [[rng.uniform(-15, 15), rng.uniform(-20, 5), rng.uniform(-10, 10)]
               for _ in range(200)]
    js_prims = [{"kind": p.kind, "center": list(p.center), "size": list(p.size)} for p in PRIMS]

    def run_js(payload):
        out = subprocess.run(["node", "-e", JS_SNIPPET, json.dumps(points), json.dumps(payload),
                              str(APP / "web" / "xdb_sdf.js")], capture_output=True, text=True)
        if out.returncode != 0:
            print(f"FAIL node kernel error: {out.stderr.strip()}")
            return None
        return json.loads(out.stdout)

    expected = world.asset_sdf(np.array(points), PRIMS)
    got = run_js({"prims": js_prims})
    if got is None:
        return 1
    worst = max(abs(a - b) for a, b in zip(expected, got))
    if worst > 1e-9:
        print(f"FAIL python/JS SDF parity: worst deviation {worst:.3e} over {len(points)} points")
        return 1
    # net field: planet minus the union of drill-bit holes (cylinder, cone, capsule)
    digs = [excavate.Dig(origin=(0.0, -4.0, 0.0), axis=(0.0, -1.0, 0.0), bit=excavate.STARTER_BIT),
            excavate.Dig(origin=(3.0, -6.0, 0.0), axis=(0.0, -1.0, 0.0), bit=excavate.PLASMA_BIT),
            excavate.Dig(origin=(-4.0, -12.0, 0.0), axis=(1.0, 0.0, 0.0),
                         bit=excavate.DigBit("capsule", radius_m=1.0, length_m=2.0))]
    state = excavate.ExcavationState(excavate.PlanetField.from_topology(
        world.author_asset("parity", PRIMS)), holes=list(digs))
    expected_net = state.net_field(np.array(points))
    js_holes = [{"origin": list(d.origin), "axis": list(d.axis),
                 "bit": {"kind": d.bit.kind, "radius_m": d.bit.radius_m,
                         "length_m": d.bit.length_m, "tip_radius_m": d.bit.tip_radius_m}}
                for d in digs]
    got_net = run_js({"prims": js_prims, "holes": js_holes})
    if got_net is None:
        return 1
    worst_net = max(abs(a - b) for a, b in zip(expected_net, got_net))
    if worst_net > 1e-9:
        print(f"FAIL python/JS net-field parity: worst deviation {worst_net:.3e}")
        return 1
    print(f"web_parity_test: all checks passed (planet {worst:.3e}, net field {worst_net:.3e}, "
          f"{len(points)} points)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
