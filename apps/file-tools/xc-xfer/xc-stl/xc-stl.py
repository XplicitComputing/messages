#!/usr/bin/env python3
"""
xc-stl -- STL interchange over the open XC-Messages schema.

A sibling app of xc-xfer: it speaks only STL, and defers every piece of shared
geometry to the umbrella kernel (xctxfer.surface) so that STL, OBJ and the native
readers cannot drift apart in how they interpret a mesh.

    info     census + geometric invariants of an .stl file
    check    the same, plus watertightness/orientation verdict and exit status
    to-stl   *.xcg (+*.xco) -> STL, ascii or binary
    from-stl STL -> *.xcg (+ fidelity ledger as JSON)

Exit codes follow the platform convention: 0 Complete, 3 Warning (the conversion
succeeded but inferred or dropped something), anything else Error. ``check`` uses
that ladder to mean something physical -- a mesh that is not watertight exits 3.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcstl import Ledger, detect, inspect, read_stl, write_stl   # noqa: E402
from xctxfer.core import XferError, read_xcg, read_xco, summarize_topology  # noqa: E402
from xctxfer.ledger import STATUS_WARNING  # noqa: E402


def _print_inv(inv: dict) -> None:
    print(f"triangles   : {inv['triangles']}")
    print(f"vertices    : {inv['vertices']}   edges: {inv['edges']}   "
          f"euler chi: {inv['euler_characteristic']}   genus: {inv['genus']}")
    print(f"watertight  : {inv['watertight']}   open edges: {inv['open_edges']}   "
          f"nonmanifold edges: {inv['nonmanifold_edges']}")
    print(f"orientation : {inv['orientation_conflicts']} winding conflict(s)")
    vol = inv.get("signed_volume")
    if vol is not None and vol == vol:                     # NaN check, not truthiness
        unit = inv.get("length_unit", "?")
        si = f"  (= {inv['signed_volume_m3']:.6g} m^3)" if "signed_volume_m3" in inv else ""
        print(f"volume      : {vol:.6g} [{unit}^3]{si}")
        print(f"area        : {inv['surface_area']:.6g} [{unit}^2]")
    if inv.get("degenerate"):
        print(f"degenerate  : {inv['degenerate']} zero-area triangle(s)")


def cmd_info(args):
    topo, led = read_stl(args.file, weld_tol=args.weld_tol)
    s = summarize_topology(topo, [], source=os.path.basename(args.file)).as_dict()
    print(f"file        : {s['name']}   (encoding: {detect(args.file)})")
    print(f"nodes       : {s['nodes']}")
    cells = s["cells"]
    print(f"cells       : {sum(cells.values()) if isinstance(cells, dict) else cells} "
          f"({', '.join(f'{v} {k}' for k, v in (cells or {}).items())})")
    lo, hi = s["bounds_min"], s["bounds_max"]
    print(f"bounds      : min={lo} max={hi} (local units)")
    for line in led.report():
        print(line)


def cmd_check(args):
    inv = inspect(args.file)
    _print_inv(inv)
    verdict = []
    if not inv["watertight"]:
        verdict.append("surface is open or nonmanifold -- not a closed solid")
    vol = inv.get("signed_volume")
    if vol is not None and vol == vol and vol < 0:
        verdict.append("negative signed volume -- facet orientation is globally inverted")
    if inv["orientation_conflicts"]:
        verdict.append("facet windings are locally inconsistent")
    for v in verdict:
        print(f"WARNING     : {v}")
    if args.ledger:
        with open(args.ledger, "w") as fout:
            json.dump(inv["ledger"], fout, indent=2, sort_keys=True)
            fout.write("\n")
        print(f"wrote       : {args.ledger}")
    # 3 = Warning: readable and converted, but not equivalent to a certified solid
    return STATUS_WARNING if verdict else 0


def cmd_to_stl(args):
    topo = read_xcg(args.mesh)
    fields = [read_xco(p) for p in (args.fields or [])]
    led = write_stl(args.output, topo, fields, encoding=args.encoding, header=args.header)
    s = summarize_topology(topo, [], source=os.path.basename(args.mesh)).as_dict()
    n_cells = sum(s["cells"].values()) if isinstance(s["cells"], dict) else 0
    print(f"wrote {args.output}: from {s['nodes']} nodes / {n_cells} cells "
          f"[{args.encoding}]")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_from_stl(args):
    topo, led = read_stl(args.file, weld_tol=args.weld_tol)
    out = args.output or os.path.splitext(args.file)[0] + ".xcg"
    with open(out, "wb") as fout:
        fout.write(topo.SerializeToString())
    print(f"wrote {out}: {len(topo.nodes.element_indices)} nodes, "
          f"{len(topo.cells.element_indices)} cells")
    for line in led.report():
        print(line)
    if args.ledger:
        led.write_json(args.ledger)
        print(f"wrote {args.ledger}")
    return led.status_code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xc-stl",
                                 description="STL interchange over XC-Messages.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="census of an STL file")
    p.add_argument("file"); p.add_argument("--weld-tol", type=float, default=0.0)
    p.set_defaults(fn=cmd_info)

    p = sub.add_parser("check", help="invariants + watertightness verdict")
    p.add_argument("file"); p.add_argument("--ledger", help="write fidelity JSON here")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("to-stl", help="*.xcg -> STL")
    p.add_argument("mesh"); p.add_argument("fields", nargs="*")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--encoding", choices=("ascii", "binary"), default="ascii")
    p.add_argument("--header", help="80-byte header text for binary STL")
    p.set_defaults(fn=cmd_to_stl)

    p = sub.add_parser("from-stl", help="STL -> *.xcg (+ ledger)")
    p.add_argument("file"); p.add_argument("-o", "--output")
    p.add_argument("--weld-tol", type=float, default=0.0)
    p.add_argument("--ledger", help="write fidelity JSON here")
    p.set_defaults(fn=cmd_from_stl)

    args = ap.parse_args(argv)
    try:
        rc = args.fn(args)
        return 0 if rc is None else rc
    except XferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
