#!/usr/bin/env python3
"""Generate Python protobuf bindings from the vendored XC-Messages schemas.

Conformance (spec Appendix A): apps carry their own schema/ copy — the four *.proto plus
README.md and LICENSE travel together per the MESSAGES license agreement; this script
refuses to build without them.  Generated code lands in bindings/python/ alongside a
deterministic BUILD_MANIFEST.cfg recording source digests + toolchain versions (no
timestamps — reproducibility over build-time record-keeping, §3 culture).

Usage:  python3 bindings/build.py [--schema ../schema] [--out <this dir>/python]
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

PROTOS = ["vector.proto", "spatial.proto", "meta.proto", "concept.proto"]   # dependency order (imports)
LICENSE_FILES = ["README.md", "LICENSE"]                                    # must travel with the protos


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent                 # xc-xpress/bindings/
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schema", default=str(here.parent / "schema"))
    ap.add_argument("--out", default=str(here / "python"))
    args = ap.parse_args(argv)

    schema, out = Path(args.schema).resolve(), Path(args.out).resolve()

    missing = [f for f in PROTOS + LICENSE_FILES if not (schema / f).exists()]
    if missing:
        print(f"license violation refused — schema/ is missing: {', '.join(missing)}")
        print("the four *.proto must travel with README.md and LICENSE (MESSAGES BSD-3-Clause agreement)")
        return 1

    protoc = shutil.which("protoc")
    if not protoc:
        print("protoc not found — install the protobuf compiler first (repo deps/install-protobuf.sh, or apt/brew)")
        return 1
    version = subprocess.run([protoc, "--version"], capture_output=True, text=True).stdout.strip()

    out.mkdir(parents=True, exist_ok=True)
    cmd = [protoc, f"-I{schema}", f"--python_out={out}"] + [str(schema / p) for p in PROTOS]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("protoc failed:\n" + r.stderr)
        return 1

    # deterministic manifest (cfg per D3; sorted keys; no timestamps)
    try:
        from google.protobuf import __version__ as rt_version     # runtime may be absent on build hosts
    except ImportError:
        rt_version = "<runtime not importable at build time>"
    lines = [f"protoc.version={version.split()[-1]}",
             f"protobuf.runtime={rt_version}"]
    for p in sorted(PROTOS + LICENSE_FILES):
        lines.append(f"schema.{p}.sha256={sha256_file(schema / p)}")
    for gen in sorted(out.glob("*_pb2.py")):
        lines.append(f"generated.{gen.name}=present")
    (out / "BUILD_MANIFEST.cfg").write_text("\n".join(lines) + "\n")

    print(f"built {len(list(out.glob('*_pb2.py')))} binding modules into {out}")
    print(f"  {version} | runtime {rt_version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
