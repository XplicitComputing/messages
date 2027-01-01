"""xcl.gates -- read other AHI apps' JSON reports as evidence nodes.

xc-modelqa and xc-meshqa already emit the same envelope (tool, version,
status{code,name}, timestamp, inputs), so one reader covers both and any future
app that follows it. Nothing here re-judges a gate: its status is carried through
verbatim, because a dossier that softened a mesh warning would be worthless.

One wrinkle deserves naming. Gate reports record absolute paths from the machine
that ran them, while a ledger may be assembled elsewhere -- so correlation matches
on (basename, size) and says so, rather than pretending the paths agree. The two
tools also digest with SHA-1 (house style, matching the repo's own unit tests)
where xc-ledger uses SHA-256; sizes are therefore the reliable join key here.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class GateEvidence:
    """One gate run, as reported by its own tool."""

    path: str                                   # where this report was read from
    tool: str                                   # 'xc-modelqa', 'xc-meshqa', ...
    version: str = ""
    status_code: int = 0                        # platform Status, carried through verbatim
    status_name: str = "Undefined"
    timestamp: str = ""
    inputs: list[dict] = field(default_factory=list)     # {path,size_bytes,digest}
    summary: dict = field(default_factory=dict)          # severity counts / finding codes
    metrics: dict = field(default_factory=dict)          # tool-specific highlights
    matched: list[str] = field(default_factory=list)     # ledger artifacts it speaks about

    @property
    def passed(self) -> bool:
        """A gate passes only on Complete; Warning and Error both withhold evidence."""
        return self.status_code == 21


def _metrics(payload: dict, tool: str) -> dict:
    """Pull the few numbers a reviewer actually reads out of each report shape."""
    if tool == "xc-meshqa":
        mesh = payload.get("mesh", {}) or {}
        audit = payload.get("topology_audit", {}) or {}
        criteria = payload.get("criteria", {}) or {}
        quality = payload.get("quality", {}) or {}
        return {
            "nodes": mesh.get("nodes"),
            "length_units_source": mesh.get("length_units_source"),
            "m_per_unit": mesh.get("m_per_unit"),
            "components": audit.get("components"),
            "nonmanifold_edges": audit.get("nonmanifold_edges"),
            "duplicate_elements": audit.get("duplicate_elements"),
            "criteria_violations": len(criteria.get("violations", []) or []),
            "defects": len(quality.get("defects", []) or []),
        }
    if tool == "xc-modelqa":
        system = payload.get("system", {}) or {}
        counts = (payload.get("summary", {}) or {}).get("counts", {}) or {}
        return {
            "scripts": system.get("scripts"), "models": system.get("models"),
            "commands": system.get("commands"), "couplings": system.get("couplings"),
            "length_units_source": system.get("length_units_source"),
            "errors": counts.get("error", 0), "warnings": counts.get("warning", 0),
            "info": counts.get("info", 0),
        }
    return {}


def load(path: str | Path) -> GateEvidence:
    """Read one gate report; an unreadable file is an empty node, not a crash."""
    p = Path(path)
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return GateEvidence(path=str(p), tool=p.stem, status_name=f"Unreadable ({exc.__class__.__name__})")

    tool = str(payload.get("tool", p.stem))
    status = payload.get("status", {}) or {}
    inputs = [{"path": row.get("path", ""), "size_bytes": row.get("size_bytes"),
               "sha1": row.get("sha1")} for row in payload.get("inputs", []) or []]

    return GateEvidence(
        path=str(p), tool=tool, version=str(payload.get("version", "")),
        status_code=int(status.get("code", 0)), status_name=str(status.get("name", "Undefined")),
        timestamp=str(payload.get("timestamp", "")), inputs=inputs,
        summary=payload.get("summary", {}) or {}, metrics=_metrics(payload, tool))


def load_all(paths) -> list[GateEvidence]:
    return [load(p) for p in paths]


def correlate(gates: list[GateEvidence], record_inputs: list[dict]) -> None:
    """Attach each gate to the ledger artifacts it evidently describes.

    Matching is on (basename, size): a report written on another machine carries
    that machine's absolute paths, and SHA-1 versus SHA-256 rules out digest joins.
    Size plus name is weak but honest -- and an unmatched gate is reported rather
    than quietly dropped, because a mesh audit for some other geometry is exactly
    the kind of evidence mistake worth surfacing.
    """
    by_name_size: dict[tuple[str, int | None], list[str]] = {}
    for row in record_inputs:
        key = (Path(row.get("path", "")).name, row.get("size_bytes"))
        by_name_size.setdefault(key, []).append(row["path"])

    for gate in gates:
        for entry in gate.inputs:
            key = (Path(entry.get("path", "")).name, entry.get("size_bytes"))
            for ledger_path in by_name_size.get(key, []):
                if ledger_path not in gate.matched:
                    gate.matched.append(ledger_path)


def unmatched(gates: list[GateEvidence]) -> list[GateEvidence]:
    """Gates that speak about nothing in this record -- kept visible on purpose."""
    return [g for g in gates if not g.matched]
