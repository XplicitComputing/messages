#!/usr/bin/env python3
"""
bindings/build.py -- canonical XC-Messages Python binding builder.

Generates the *_pb2.py modules from a set of *.proto schema files using the
system protoc compiler. This is the single source of truth for binding
generation; per-app bindings/build.py shims call into it so every app can
regenerate its own vendored copy:

    python bindings/build.py [--schema DIR] [--out DIR]

Defaults: --schema = repository root (the four canonical protos),
          --out    = <repo>/bindings/python
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANONICAL_PROTOS = ("vector.proto", "spatial.proto", "meta.proto", "concept.proto")


def find_protoc() -> str:
    """Locate a protoc 3+ compiler on PATH; raise with guidance if absent."""
    path = shutil.which("protoc")
    if path is None:
        sys.exit(
            "error: protoc not found on PATH. Install protobuf (>= 3.x) first:\n"
            "  apt-get install protobuf-compiler   # or see the schema README"
        )
    return path


def build(schema_dir: str, out_dir: str) -> list[str]:
    """Run protoc over every canonical proto in schema_dir into out_dir.

    Returns the list of generated module paths (for reporting).
    """
    protos = [p for p in CANONICAL_PROTOS if os.path.isfile(os.path.join(schema_dir, p))]
    missing = [p for p in CANONICAL_PROTOS if p not in protos]
    if missing:
        sys.exit(f"error: schema dir {schema_dir} is missing: {', '.join(missing)}")

    os.makedirs(out_dir, exist_ok=True)
    protoc = find_protoc()
    cmd = [protoc, f"--proto_path={schema_dir}", f"--python_out={out_dir}", *protos]
    print("$", " ".join(cmd))
    subprocess.run(cmd, check=True)

    generated = [os.path.join(out_dir, p[: -len(".proto")] + "_pb2.py") for p in protos]
    return generated


def find_schema_dir() -> str:
    """Locate the protos relative to this script: in the parent directory
    (repository-root layout) or in a schema/ subdirectory (self-contained app
    layout)."""
    for cand in (REPO_ROOT, os.path.join(REPO_ROOT, "schema")):
        if all(os.path.isfile(os.path.join(cand, p)) for p in CANONICAL_PROTOS):
            return cand
    sys.exit(f"error: no XC-Messages protos found near {REPO_ROOT}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--schema", default=None,
                    help="directory holding the *.proto schema files "
                         "(default: auto-detected)")
    ap.add_argument("--out", default=os.path.join(REPO_ROOT, "bindings", "python"),
                    help="output directory for *_pb2.py modules")
    args = ap.parse_args()

    generated = build(args.schema or find_schema_dir(), args.out)
    print(f"generated {len(generated)} binding module(s) in {args.out}")
    for g in generated:
        print("  -", os.path.relpath(g, REPO_ROOT))


if __name__ == "__main__":
    main()
