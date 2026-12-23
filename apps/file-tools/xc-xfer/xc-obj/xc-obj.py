#!/usr/bin/env python3
"""
xc-obj -- Wavefront OBJ interchange over the open XC-Messages schema.

A sibling app of xc-xfer. Where xc-stl reconstructs a mesh from an anonymous triangle
soup, this one *reads names*: `o`/`g` groups become region ids, and quads stay quads.
That is what lets a CAD round trip come back with boundary conditions still attached
to the right places.

    info      census of an .obj file (groups, materials, element kinds)
    to-obj    *.xcg -> OBJ; --boundary writes a solid's surface instead of its volume
    from-obj  OBJ -> *.xcg (+ region-name sidecar and fidelity ledger)

Exit codes: 0 Complete, 3 Warning (something was inferred or dropped), else Error.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcobj import read_obj, write_obj                      # noqa: E402
from xctxfer.core import XferError, read_xcg, summarize_topology  # noqa: E402


def _summary(topo, source):
    return summarize_topology(topo, [], source=source).as_dict()


def cmd_info(args):
    topo, led = read_obj(args.file)
    s = _summary(topo, os.path.basename(args.file))
    print(f"file      : {s['name']}")
    print(f"ndim      : {s['ndim']}")
    print(f"nodes     : {s['nodes']}")
    for slot in ("cells", "faces", "edges"):
        counts = s.get(slot) or {}
        if counts:
            total = sum(counts.values())
            detail = ", ".join(f"{v} {k}" for k, v in counts.items())
            print(f"{slot:<9}: {total}  ({detail})")
    lo, hi = s["bounds_min"], s["bounds_max"]
    print(f"bounds    : min={lo} max={hi} (local units)")
    if args.regions and os.path.isfile(args.regions):
        with open(args.regions) as fin:
            doc = json.load(fin)
        print("regions   : " + ", ".join(f"{k}={v}" for k, v in sorted(doc.items())))
    for line in led.report():
        print(line)


def cmd_to_obj(args):
    topo = read_xcg(args.mesh)
    names = {}
    if args.regions and os.path.isfile(args.regions):
        with open(args.regions) as fin:
            doc = json.load(fin)          # {"region_0": 0, ...} or {name: id}
        names = {int(v): k for k, v in doc.items()}
    led = write_obj(args.output, topo, region_names_map=names, boundary=args.boundary)
    s = _summary(topo, os.path.basename(args.mesh))
    print(f"wrote {args.output}: {s['nodes']} nodes"
          f"{' [boundary]' if args.boundary else ''}")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_from_obj(args):
    topo, led = read_obj(args.file)
    out = args.output or os.path.splitext(args.file)[0] + ".xcg"
    with open(out, "wb") as fout:
        fout.write(topo.SerializeToString())
    n_cells = len(topo.cells.element_indices)
    n_edges = len(topo.edges.element_indices)
    print(f"wrote {out}: {len(topo.nodes.element_indices)} nodes, "
          f"{n_cells} cells, {n_edges} edges")

    # region names have no home in the schema, so they travel beside it: a sidecar
    # keeps the round trip honest without inventing fields the proto does not define.
    if args.regions_out:
        # names live in the ledger envelope because element_ids are integers only;
        # writing them beside the .xcg is what makes the round trip reversible
        payload = led.inputs.get("region_names", {})
        with open(args.regions_out, "w") as fout:
            json.dump(payload, fout, indent=2, sort_keys=True)
            fout.write("\n")
        print(f"wrote {args.regions_out}: {len(payload)} region name(s)")

    if args.ledger:
        led.write_json(args.ledger)
        print(f"wrote {args.ledger}")
    for line in led.report():
        print(line)
    return led.status_code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xc-obj",
                                 description="Wavefront OBJ interchange over XC-Messages.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="census of an OBJ file")
    p.add_argument("file"); p.add_argument("--regions", help="region sidecar JSON to display")
    p.set_defaults(fn=cmd_info)

    p = sub.add_parser("to-obj", help="*.xcg -> OBJ")
    p.add_argument("mesh"); p.add_argument("-o", "--output", required=True)
    p.add_argument("--boundary", action="store_true",
                   help="write the solid's bounding surface instead of its volume")
    p.add_argument("--regions", help="region-name sidecar JSON (id -> name)")
    p.set_defaults(fn=cmd_to_obj)

    p = sub.add_parser("from-obj", help="OBJ -> *.xcg (+ ledger, region sidecar)")
    p.add_argument("file"); p.add_argument("-o", "--output")
    p.add_argument("--ledger", help="write fidelity JSON here")
    p.add_argument("--regions-out", help="write region-name JSON here")
    p.set_defaults(fn=cmd_from_obj)

    args = ap.parse_args(argv)
    try:
        rc = args.fn(args)
        return 0 if rc is None else rc
    except XferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
