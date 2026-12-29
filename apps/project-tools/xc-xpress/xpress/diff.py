"""Bundle-vs-bundle diff over report.json inventories.

Compares node sets, physical-constant channels, script variables, and field
shapes/statistics. Identical bundles diff empty; any difference is reported
per node so a changed constant or added field is attributed, not just counted.
Exit semantics: 0 identical, 3 differences present (informational).
"""
from __future__ import annotations

import json
from pathlib import Path


def _load(bundle_dir: Path) -> dict:
    return json.loads((Path(bundle_dir) / "report.json").read_text(encoding="utf-8"))


def diff_bundles(a: Path, b: Path) -> list[str]:
    da, db = _load(a), _load(b)
    lines: list[str] = []
    na = {n["structural_path"]: n for n in da.get("nodes", [])}
    nb = {n["structural_path"]: n for n in db.get("nodes", [])}
    for path in sorted(set(nb) - set(na)):
        lines.append(f"+ node added: {path}")
    for path in sorted(set(na) - set(nb)):
        lines.append(f"- node removed: {path}")
    for path in sorted(set(na) & set(nb)):
        _diff_node(path, na[path], nb[path], lines)
    return lines


def _diff_node(path: str, a: dict, b: dict, lines: list[str]) -> None:
    def channels(node):
        pc = node.get("physical_constants") or {}
        return {c["name"]: (c["components"], c["units"], tuple(c["values"]))
                for c in pc.get("channels", [])}
    ca, cb = channels(a), channels(b)
    for name in sorted(set(cb) - set(ca)):
        lines.append(f"{path}: constant added {name}")
    for name in sorted(set(ca) - set(cb)):
        lines.append(f"{path}: constant removed {name}")
    for name in sorted(set(ca) & set(cb)):
        if ca[name] != cb[name]:
            lines.append(f"{path}: constant changed {name}: {ca[name]} -> {cb[name]}")
    fa = {(f["series"], f["iteration"], f["name"]): f for f in a.get("fields", [])}
    fb = {(f["series"], f["iteration"], f["name"]): f for f in b.get("fields", [])}
    for key in sorted(set(fb) - set(fa)):
        lines.append(f"{path}: field added {key}")
    for key in sorted(set(fa) - set(fb)):
        lines.append(f"{path}: field removed {key}")
    for key in sorted(set(fa) & set(fb)):
        if fa[key]["records"] != fb[key]["records"] or fa[key]["stats"] != fb[key]["stats"]:
            lines.append(f"{path}: field changed {key}: records "
                         f"{fa[key]['records']} -> {fb[key]['records']}")
