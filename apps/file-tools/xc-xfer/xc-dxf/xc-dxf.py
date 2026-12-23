#!/usr/bin/env python3
"""
xc-dxf -- DXF interchange over the open XC-Messages schema.

A sibling app of xc-xfer for 2D engineering geometry: LINE / LWPOLYLINE / CIRCLE / ARC
entities in, LINE2 wireframe out (and back). Arcs are discretised at a stated chord
tolerance rather than an arbitrary segment count, because "accurate to within s" is the
only specification of arc fidelity that means anything to an engineer.

    info      census of a .dxf file (entities read, segments produced, units reported)
    to-dxf    *.xcg edges -> DXF ENTITIES
    from-dxf  DXF entities -> *.xcg wireframe (+ ledger)

Exit codes: 0 Complete, 3 Warning (discretisation is an inference), else Error.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcdxf import read_dxf, write_dxf            # noqa: E402
from xctxfer.core import XferError, read_xcg, summarize_topology  # noqa: E402


def cmd_info(args):
    topo, led = read_dxf(args.file, sagitta=args.sagitta)
    s = summarize_topology(topo, [], source=os.path.basename(args.file)).as_dict()
    print(f"file      : {s['name']}")
    print(f"nodes     : {s['nodes']}")
    edges = s.get("edges") or {}
    if edges:
        print(f"edges     : {sum(edges.values())}  ({', '.join(f'{v} {k}' for k, v in edges.items())})")
    lo, hi = s["bounds_min"], s["bounds_max"]
    print(f"bounds    : min={lo} max={hi} (file units)")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_from_dxf(args):
    topo, led = read_dxf(args.file, sagitta=args.sagitta)
    out = args.output or os.path.splitext(args.file)[0] + ".xcg"
    with open(out, "wb") as fout:
        fout.write(topo.SerializeToString())
    print(f"wrote {out}: {len(topo.nodes.element_indices)} nodes, "
          f"{len(topo.edges.element_indices)} edges")
    if args.ledger:
        led.write_json(args.ledger)
        print(f"wrote {args.ledger}")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_to_dxf(args):
    topo = read_xcg(args.mesh)
    led = write_dxf(args.output, topo)
    print(f"wrote {args.output}")
    for line in led.report():
        print(line)
    return led.status_code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xc-dxf", description="DXF interchange over XC-Messages.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="census of a DXF file")
    p.add_argument("file"); p.add_argument("--sagitta", type=float, default=1e-3,
                                          help="chord tolerance in file length units")
    p.set_defaults(fn=cmd_info)

    p = sub.add_parser("from-dxf", help="DXF -> *.xcg wireframe")
    p.add_argument("file"); p.add_argument("-o", "--output")
    p.add_argument("--sagitta", type=float, default=1e-3); p.add_argument("--ledger")
    p.set_defaults(fn=cmd_from_dxf)

    p = sub.add_parser("to-dxf", help="*.xcg edges -> DXF ENTITIES")
    p.add_argument("mesh"); p.add_argument("-o", "--output", required=True)
    p.set_defaults(fn=cmd_to_dxf)

    args = ap.parse_args(argv)
    try:
        rc = args.fn(args)
        return 0 if rc is None else rc
    except XferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
