#!/usr/bin/env python3
"""
xc-tabular -- tabular field interchange over the open XC-Messages schema.

A sibling app of xc-xfer that moves *results* rather than geometry: CSV tables in one
direction, Messages::Vector64 in the other. It exists because three conventions have to
be right for solver output to survive the trip -- per-node interleaving, size_hint, and
what a field is actually indexed by.

    info      census of a .csv file or *.xco fields
    to-csv    Vector64 field(s) -> CSV table (de-interleaved, directives emitted)
    from-csv  CSV table -> one Vector64 per declared field (+ ledger)
    classify  report node-indexed / element-indexed / summary / ambiguous

Exit codes: 0 Complete, 3 Warning (something inferred or dropped), else Error.
`classify` exits 3 when any association is ambiguous -- the honest answer to a question
the data cannot settle.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xctab import AMBIGUOUS, classify, read_csv, write_csv   # noqa: E402
from xctxfer.core import XferError, read_xcg, read_xco       # noqa: E402
from xctxfer.ledger import STATUS_WARNING                    # noqa: E402


def _load_fields(paths):
    return [read_xco(p) for p in paths]


def cmd_info(args):
    fields, coords, led = read_csv(args.file)
    print(f"file      : {os.path.basename(args.file)}")
    if coords is not None:
        print(f"coordinates: present ({coords.shape[0]} positions)")
    for f in fields:
        c = int(f.components) if f.components else 1
        n = len(f.values) // max(c, 1)
        hint = list(f.size_hint) if len(f.size_hint) else None
        print(f"field     : {f.name}  components={c}  rows={n}  units={f.units!r}  "
              f"size_hint={hint}")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_to_csv(args):
    fields = _load_fields(args.fields)
    if not fields:
        raise XferError("no field files given")
    coords = None
    if args.mesh:
        from xctxfer.core import topo_nodes
        coords = topo_nodes(read_xcg(args.mesh))
    led = write_csv(args.output, fields, coords=coords)
    print(f"wrote {args.output}: {len(fields)} field(s)")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_from_csv(args):
    fields, coords, led = read_csv(args.file)
    outdir = args.outdir or os.path.dirname(os.path.abspath(args.file)) or "."
    os.makedirs(outdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(args.file))[0]
    for f in fields:
        safe = (f.name or "field").replace("/", "_")
        p = os.path.join(outdir, f"{stem}|{safe}.xco")
        with open(p, "wb") as fout:
            fout.write(f.SerializeToString())
        print(f"wrote {p}: components={f.components} values={len(f.values)}")
    if args.ledger:
        led.write_json(args.ledger)
        print(f"wrote {args.ledger}")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_classify(args):
    fields = _load_fields(args.fields)
    n_nodes = n_cells = None
    if args.mesh:
        from xctxfer.core import topo_elements, topo_nodes
        topo = read_xcg(args.mesh)
        n_nodes = len(topo.nodes.element_indices)
        n_cells = len(topo.cells.element_indices)
    rows = classify(fields, n_nodes=n_nodes, n_cells=n_cells)
    print(f"mesh      : {args.mesh or '(none -- supply one for a real verdict)'}")
    if n_nodes is not None:
        print(f"            n_nodes={n_nodes}  n_cells={n_cells}")
    ambiguous = 0
    for r in rows:
        flag = "  <-- AMBIGUOUS" if r["association"] == AMBIGUOUS else ""
        if r["association"] == AMBIGUOUS:
            ambiguous += 1
        print(f"  {r['name']:<24} components={r['components']} values={r['values']:<8} "
              f"{r['association']}{flag}")
        for e in r["evidence"]:
            print(f"      {e}")
    return STATUS_WARNING if ambiguous else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xc-tabular",
                                 description="CSV <-> Vector64 field interchange.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="census of a CSV table")
    p.add_argument("file"); p.set_defaults(fn=cmd_info)

    p = sub.add_parser("to-csv", help="*.xco field(s) -> CSV")
    p.add_argument("fields", nargs="+"); p.add_argument("-o", "--output", required=True)
    p.add_argument("--mesh", help="optional *.xcg whose node coordinates lead the table")
    p.set_defaults(fn=cmd_to_csv)

    p = sub.add_parser("from-csv", help="CSV -> one *.xco per field")
    p.add_argument("file"); p.add_argument("--outdir"); p.add_argument("--ledger")
    p.set_defaults(fn=cmd_from_csv)

    p = sub.add_parser("classify", help="report what each field is indexed by")
    p.add_argument("fields", nargs="+"); p.add_argument("--mesh", help="*.xcg for n_nodes/n_cells")
    p.set_defaults(fn=cmd_classify)

    args = ap.parse_args(argv)
    try:
        rc = args.fn(args)
        return 0 if rc is None else rc
    except XferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
