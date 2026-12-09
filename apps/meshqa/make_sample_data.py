#!/usr/bin/env python3
"""
make_sample_data -- generate the xc-meshqa reference mesh set.

Writes one *.xcg per sample into the given directory (default: data/ next to
this script). The meshes carry known, analytically-derivable quality values;
see README.md "Sample data" for the expected numbers.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcmeshqa.samples import SAMPLES, write_topology  # noqa: E402


def main(argv=None) -> int:
    args = [a for a in (argv if argv is not None else sys.argv[1:])]
    outdir = args[0] if args else os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    os.makedirs(outdir, exist_ok=True)
    for name, builder in SAMPLES.items():
        nodes, elements = builder()
        path = os.path.join(outdir, f"{name}.xcg")
        write_topology(path, name, nodes, elements)
        print(f"wrote {path} ({os.path.getsize(path)} bytes, "
              f"{len(nodes)} nodes, {len(elements)} elements)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
