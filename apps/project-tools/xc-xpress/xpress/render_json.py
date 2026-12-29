"""Structured mirror of ReportModel (derived view only; .xcs always wins).

Deterministic: sort_keys, floats via repr through the json encoder.
"""
from __future__ import annotations

import json
from pathlib import Path

from .inventory import ReportModel


def model_to_dict(model: ReportModel) -> dict:
    nodes = []
    for n in model.nodes:
        nodes.append({
            "structural_path": n.structural_path, "name": n.name,
            "is_fallback": n.is_fallback, "meta": n.meta,
            "scripts": [{"name": s["name"], "command_count": s["command_count"],
                         "algorithms": s["algorithms"],
                         "variables": [[k, name, v] for k, name, v in s["variables"]]}
                        for s in n.scripts],
            "models": n.models,
            "physical_constants": n.physical_constants,
            "couplings": n.couplings,
            "conditions_count": n.conditions_count,
            "notes": n.notes,
            "referenced_files": [{"entry": r["entry"],
                                  "resolved": str(r["resolved"]) if r["resolved"] else None}
                                 for r in n.referenced_files],
            "embedded_files": n.embedded_files,
            "geometry": [{"path": str(g.path), "name": g.name, "ndim": g.ndim,
                          "counts": g.counts} for g in n.geometry],
            "fields": [{"series": f.series, "iteration": f.iteration, "path": str(f.path),
                        "kind": f.kind, "name": f.name, "components": f.components,
                        "units": f.units, "size_hint": f.size_hint, "records": f.records,
                        "association": f.association, "stats": f.stats}
                       for f in n.fields],
        })
    return {"root": model.root_path, "nodes": nodes,
            "findings": [f.as_dict() for f in model.findings]}


def write_json(model: ReportModel, path: Path) -> None:
    path.write_text(json.dumps(model_to_dict(model), sort_keys=True, indent=2) + "\n",
                    encoding="utf-8")
