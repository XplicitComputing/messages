#!/usr/bin/env python3
"""
xc-mat -- MATLAB MAT-file interchange over the open XC-Messages schema.

A sibling app of xc-xfer that moves numeric arrays between MATLAB and XCOMPUTE: read a .mat
into numpy, write one back. Verified against scipy.io.loadmat rather than against itself, so
"it works" means an independent implementation agrees -- not merely that this code is
self-consistent.

    info     census of a .mat file (variables, shapes, dtypes, compression)
    to-mat   numpy arrays (--var name=file.npy) -> MAT v5
    from-mat MAT -> one .npy per variable (+ ledger)

Exit codes: 0 Complete, 3 Warning (something not decoded), else Error.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcmat import read_mat, write_mat      # noqa: E402
from xctxfer.core import XferError         # noqa: E402


def cmd_info(args):
    variables, led = read_mat(args.file)
    print(f"file      : {os.path.basename(args.file)}")
    for name in sorted(variables):
        v = variables[name]
        print(f"  {name:<16} shape={str(v.shape):<16} dtype={v.dtype}")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_from_mat(args):
    import numpy as np
    variables, led = read_mat(args.file)
    outdir = args.outdir or (os.path.splitext(args.file)[0] + "_d")
    os.makedirs(outdir, exist_ok=True)
    for name, v in sorted(variables.items()):
        p = os.path.join(outdir, f"{name}.npy")
        np.save(p, v)
        print(f"wrote {p}: shape={v.shape} dtype={v.dtype}")
    if args.ledger:
        led.write_json(args.ledger)
        print(f"wrote {args.ledger}")
    for line in led.report():
        print(line)
    return led.status_code


def cmd_to_mat(args):
    import numpy as np
    variables = {}
    for spec in args.var:                       # name=path.npy
        if "=" not in spec:
            raise XferError(f"--var expects name=path, got {spec!r}")
        name, path = spec.split("=", 1)
        variables[name] = np.load(path)
    led = write_mat(args.output, variables, compress=args.compress)
    print(f"wrote {args.output}: {len(variables)} variable(s)")
    for line in led.report():
        print(line)
    return led.status_code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xc-mat", description="MATLAB MAT-file interchange.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="census of a .mat file")
    p.add_argument("file"); p.set_defaults(fn=cmd_info)

    p = sub.add_parser("from-mat", help="MAT -> one .npy per variable")
    p.add_argument("file"); p.add_argument("--outdir"); p.add_argument("--ledger")
    p.set_defaults(fn=cmd_from_mat)

    p = sub.add_parser("to-mat", help="numpy arrays -> MAT v5")
    p.add_argument("output")
    p.add_argument("--var", action="append", required=True, metavar="NAME=FILE.npy")
    p.add_argument("--compress", action="store_true")
    p.set_defaults(fn=cmd_to_mat)

    args = ap.parse_args(argv)
    try:
        rc = args.fn(args)
        return 0 if rc is None else rc
    except XferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
