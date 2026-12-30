"""Evidence records for coupling checks, written inside the XC tree.

    <project>/_crosstalk_data/<study-id>/check.json   findings + scores + provenance
                              /check.csv
                              /check.md

The study id is a content hash of the input-file hashes and finding codes, so an
identical re-run reproduces the identical record; --verify recomputes the input
hashes and compares them against the stored provenance.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .codes import Finding
from .couplings import CouplingView
from .report import findings_csv, findings_md, findings_json
from .xcschema import RESERVED_PREFIXES, sha256

EVIDENCE_DIR = "_crosstalk_data"
INPUT_SUFFIXES = (".xcs", ".json", ".xcg")


def collect_provenance(root: Path) -> list[dict]:
    root = Path(root)
    entries = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in INPUT_SUFFIXES:
            continue
        if any(part.startswith(RESERVED_PREFIXES) and part != EVIDENCE_DIR
               for part in path.relative_to(root).parts[:-1]):
            continue
        entries.append({"path": str(path.relative_to(root)), "sha256": sha256(path)})
    return entries


def study_id(provenance: list[dict], findings: list[Finding]) -> str:
    canonical = json.dumps(
        {"inputs": provenance, "codes": sorted(f.code for f in findings)},
        sort_keys=True).encode()
    return hashlib.sha256(canonical).hexdigest()[:12]


def write_evidence(root: Path, views: list[CouplingView], findings: list[Finding],
                   scores: dict[str, tuple[int, str]]) -> Path:
    root = Path(root)
    provenance = collect_provenance(root)
    dest = root / EVIDENCE_DIR / study_id(provenance, findings)
    dest.mkdir(parents=True, exist_ok=True)
    record = {
        "app": "xc-crosstalk",
        "provenance": provenance,
        "couplings": [
            {"name": v.name, "owner": v.owner.name, "mode": v.mode,
             "score": scores.get(v.name, (None, None))[0],
             "verdict": scores.get(v.name, (None, None))[1],
             "metrics": v.metrics}
            for v in views],
        "findings": [f.to_dict() for f in findings],
    }
    (dest / "check.json").write_text(json.dumps(record, indent=2) + "\n")
    (dest / "check.csv").write_text(findings_csv(findings))
    (dest / "check.md").write_text(findings_md(findings, views, scores))
    return dest


def verify_evidence(root: Path) -> tuple[bool, list[str]]:
    root = Path(root)
    problems: list[str] = []
    records = sorted((root / EVIDENCE_DIR).glob("*/check.json")) if (root / EVIDENCE_DIR).is_dir() else []
    if not records:
        return False, [f"no evidence records under {root / EVIDENCE_DIR}"]
    current = {e["path"]: e["sha256"] for e in collect_provenance(root)}
    for record_path in records:
        record = json.loads(record_path.read_text())
        for entry in record.get("provenance", []):
            if current.get(entry["path"]) != entry["sha256"]:
                problems.append(f"{record_path.parent.name}: input '{entry['path']}' "
                                "changed since the evidence was written")
    return not problems, problems
