"""Bundle manifest: deterministic provenance, no timestamps.

Every input file is hashed (streaming SHA-256) and recorded with a path
relative to the bundle directory, so `check` can re-resolve and re-hash it
from the bundle alone. Identical inputs + spec => byte-identical manifest.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

APP_VERSION = "0.1.0"
SCHEMA_VERSION = "xc-messages (vector/spatial/meta/concept)"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(bundle_dir: Path, model, spec_digest: str,
                   formats: list[str]) -> Path:
    lines = [f"app.name=xc-xpress", f"app.version={APP_VERSION}",
             f"schema.version={SCHEMA_VERSION}", f"spec.sha256={spec_digest}",
             f"formats={';'.join(formats)}", f"root={model.root_path}"]
    for i, node in enumerate(model.nodes):
        lines.append(f"node.{i}.path={node.structural_path}")
        lines.append(f"node.{i}.page={node.structural_path.replace('/', '__')}")
    for i, inp in enumerate(sorted(model.inputs, key=lambda x: (str(x.path), x.role))):
        rel = os.path.relpath(inp.path, start=bundle_dir).replace(os.sep, "/")
        lines.append(f"input.{i}.path={rel}")
        lines.append(f"input.{i}.role={inp.role}")
        lines.append(f"input.{i}.sha256={sha256_file(inp.path)}")
    out = bundle_dir / "manifest.cfg"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
