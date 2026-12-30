#!/usr/bin/env python3
"""Generate Python bindings for the XC-Messages schemas used by xc-crosstalk.

    python3 bindings/build.py [--out bindings/python]

Protobuf is a build-time dependency only; the runtime needs protobuf and numpy. Schemas
live in ../schema together with README.md and LICENSE, as the XC-Messages license requires
them to travel with the *.proto files. MANIFEST.sha256 pins their content so vendored drift
is detectable offline.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCHEMA = ROOT / "schema"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(HERE / "python"))
    out = Path(ap.parse_args().out)
    out.mkdir(parents=True, exist_ok=True)

    protos = sorted(SCHEMA.glob("*.proto"))
    if not protos:
        print(f"no .proto files under {SCHEMA}", file=sys.stderr)
        return 1

    cmd = ["protoc", f"--python_out={out}", f"-I{SCHEMA}"] + [str(p) for p in protos]
    print("$ ", " ".join(cmd))
    rc = subprocess.call(cmd)
    if rc == 0:
        lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in protos]
        (SCHEMA / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")
        print(f"pinned {len(lines)} schemas")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
