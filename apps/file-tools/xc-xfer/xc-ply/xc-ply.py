#!/usr/bin/env python3
"""
xc-ply -- Stanford PLY interchange over the open XC-Messages schema.

A sibling app of xc-xfer for point clouds and scanned geometry: PLY in its three encodings,
whose self-describing header means less of the conversion is assumption than any other format
here. Vertex normals and colours become nodal fields when the file declares them.

    info      census of a .ply file (encoding, vertices, faces, carried properties)
    to-ply    *.xcg (+*.xco) -> PLY, ascii or binary little/big endian
    from-ply  PLY -> *.xcg + one *.xco per recognised field (+ ledger)

Exit codes: 0 Complete, 3 Warning (something inferred or dropped), else Error.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcpy import read_ply, write_ply            # noqa: E402
from xctxfer.core import XferError, read_xcg, read_xco, summarize_topology  # noqa: E402


def cmd_info(args):
    topo, fields, led = read_ply(args.file)
    s = summarize_topology(topo, [], source=os.path.basename(args.file)).as_dict()
    print(f"file      : {s['name']}   (encoding: {led.inputs.get('encoding')})")
    print(f"nodes     : {s['nodes']}")
    cells = s["cells"] or {}
    if cells:
        print(f"cells     : {sum(cells.values())}  ({', '.join(f'{v} {k}' for k, v in cells.items())})")
    else:
        print("cells     : 0 (point cloud)")
    lo, hi = s["bounds_min"], s["bounds_max"]
    print(f"bounds    : min={lo} max={hi} (file units)")
    for f in fields:
        print(f"field     : {f.name}  components={int(f.components)}  nodes={len(f.values)//max(1,int(f.components))}")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_to_ply(args):
    topo = read_xcg(args.mesh)
    fields = [read_xco(p) for p in (args.fields or [])]
    led = write_ply(args.output, topo, fields, encoding=args.encoding)
    s = summarize_topology(topo, [], source=os.path.basename(args.mesh)).as_dict()
    print(f"wrote {args.output}: {s['nodes']} nodes [{args.encoding}]")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_from_ply(args):
    topo, fields, led = read_ply(args.file)
    out = args.output or os.path.splitext(args.file)[0] + ".xcg"
    with open(out, "wb") as fout:
        fout.write(topo.SerializeToString())
    print(f"wrote {out}: {len(topo.nodes.element_indices)} nodes, "
          f"{len(topo.cells.element_indices)} cells")
    if fields:
        outdir = args.fields_dir or os.path.dirname(os.path.abspath(out)) or "."
        os.makedirs(outdir, exist_ok=True)
        stem = os.path.splitext(os.path.basename(args.file))[0]
        for f in fields:
            safe = (f.name or "field").replace("/", "_")
            p = os.path.join(outdir, f"{stem}|{safe}.xco")
            with open(p, "wb") as fout:
                fout.write(f.SerializeToString())
            print(f"wrote {p}: components={f.components} values={len(f.values)}")
    else:
        print("no nodal fields recognised in file")
    if args.ledger:
        led.write_json(args.ledger)
        print(f"wrote {args.ledger}")
    for line in led.report():
        print(line)
    return led.status_code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xc-ply", description="PLY interchange over XC-Messages.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="census of a PLY file")
    p.add_argument("file"); p.set_defaults(fn=cmd_info)

    p = sub.add_parser("to-ply", help="*.xcg (+*.xco) -> PLY")
    p.add_argument("mesh"); p.add_argument("fields", nargs="*")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--encoding", choices=("ascii", "binary_little_endian", "binary_big_endian"),
                   default="ascii")
    p.set_defaults(fn=cmd_to_ply)

    p = sub.add_parser("from-ply", help="PLY -> *.xcg (+ fields, ledger)")
    p.add_argument("file"); p.add_argument("-o", "--output")
    p.add_argument("--fields-dir"); p.add_argument("--ledger")
    p.set_defaults(fn=cmd_from_ply)

    args = ap.parse_args(argv)
    try:
        rc = args.fn(args)
        return 0 if rc is None else rc
    except XferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
