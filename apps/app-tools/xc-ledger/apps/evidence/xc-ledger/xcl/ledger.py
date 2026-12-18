"""xcl.ledger -- assemble one run record from the artifacts that produced it.

A ledger record answers three questions a certification file eventually asks:
what exactly was computed (byte and model identity of every input), what was
claimed about it (quantities of interest, taken from the schema rather than
re-typed by hand), and what evidence is missing (findings). Nothing here judges
engineering credibility -- that stays with the engineer; this gathers the paper.

Quantities of interest come from `Rule` messages already in the model:
`Record64.requirements` states acceptance criteria, while `Model.rules` and
`Model.mutex_stack` say how each property key is produced. The schema does not
say which way `Rule.op` reads in every context -- its own comment allows either a
comparator or a queue priority -- so an ambiguous rule is reported, never guessed.

Report shape follows xc-modelqa's envelope (tool, version, status{code,name},
timestamp, inputs) so one reader can consume any AHI app's output.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from pathlib import Path

from . import identity, schema

# Subset of the platform Status enumeration (common/status.h), as used by xc-modelqa:
# zero is unset, a clean run reports Complete (21); Warning (3) and Error (1) gate CI.
STATUS_NAMES = {
    0: "Undefined", 1: "Error", 2: "Danger", 3: "Warning", 4: "Caution",
    5: "Alert", 6: "Notice", 7: "Disabled", 8: "Abort", 9: "Skipped",
    10: "Incomplete", 11: "Stopped", 12: "NoConvergence", 13: "Modified",
    14: "Initializing", 15: "Ready", 16: "Queued", 17: "Preparing",
    18: "Busy", 19: "Executing", 20: "Finishing", 21: "Complete", 22: "Correct",
}

TOOL_NAME = "xc-ledger"
VERSION = "0.1.0"


@dataclass
class Finding:
    """One observation about provenance or evidence completeness."""

    code: str          # L1xx identity, L2xx provenance gaps, L3xx evidence gaps
    level: str         # 'warning' | 'error' | 'note'
    subject: str       # the artifact or field it concerns
    message: str


@dataclass
class Record:
    """The payload of one ledger entry."""

    inputs: list[dict] = field(default_factory=list)      # ArtifactKey dicts
    systems: list[dict] = field(default_factory=list)     # SystemIdentity records
    qois: list[dict] = field(default_factory=list)        # quantities of interest
    findings: list[Finding] = field(default_factory=list)

    @property
    def worst(self) -> int:
        """Platform Status code implied by the findings -- gates scripts and CI."""
        if any(f.level == "error" for f in self.findings):
            return 1                                      # Error
        if any(f.level == "warning" for f in self.findings):
            return 3                                      # Warning
        return 21                                         # Complete


def qois(system_msg) -> tuple[list[dict], list[Finding]]:
    """Extract quantities of interest from the model's own Rule messages.

    Acceptance criteria live in `Record64.requirements`; production rules live in
    `Model.rules` and `Model.mutex_stack`. A comparator op is 1..8 by convention,
    above which the same field carries a queue priority -- so anything larger is
    reported as ambiguous rather than silently read as a comparison.
    """
    found: list[dict] = []
    findings: list[Finding] = []

    def harvest(rules, origin: str) -> None:
        for r in rules:
            if r.op > 8:                                  # priority, not a comparator
                findings.append(Finding(
                    "L301", "note", f"{system_msg.meta.name or '?'}/{origin}",
                    f"rule on '{r.pk}' carries op={r.op}, read as queue priority"))
                continue
            found.append({
                "pk": r.pk, "op": int(r.op), "value": float(r.value),
                "algorithms": list(r.algorithms), "origin": origin})

    for rec in (system_msg.physical_constants,) if system_msg.HasField("physical_constants") else ():
        harvest(rec.requirements, "physical_constants.requirements")

    for model in system_msg.models:
        harvest(model.rules, f"model:{model.name}.rules")
        harvest(model.mutex_stack, f"model:{model.name}.mutex_stack")

    return found, findings


def build(paths, cfg=None) -> Record:
    """Record every artifact in `paths`, plus the systems and QoIs they describe."""
    rec = Record()
    registry = identity.UidRegistry()

    for raw in paths:
        p = Path(raw)
        if not p.is_file():
            rec.findings.append(Finding("L101", "error", str(p), "artifact not found"))
            continue

        key = identity.key_for(p)
        entry = {"path": str(p.resolve()), "kind": key.kind, "size_bytes": key.size,
                 "sha256": key.byte_sha256, "semantic_sha256": key.semantic_sha256}
        if key.ambiguous:
            rec.findings.append(Finding(
                "L102", "warning", str(p), "payload read via fallback type; extension is ambiguous"))
        rec.inputs.append(entry)

        if key.kind != "System":
            continue                                      # only systems carry identity and QoIs

        loaded = schema.load(p)
        ident = identity.system_identity(p, loaded=loaded)
        registry.observe(ident.uid, ident.qualified_name)

        row = {"qualified_name": ident.qualified_name, "name": ident.name,
               "uid_session_handle": ident.uid_hex, "series": ident.series,
               "owner": ident.owner, "revision": ident.revision, "version": ident.version,
               "length_units": ident.length_units if ident.length_units is not None else 0,
               "geometric_length_units": (
                   ident.geometric_length_units
                   if ident.geometric_length_units is not None else ident.length_units or 0),
               "properties_staged_for_client": list(ident.properties),   # the IP boundary
               "children": list(ident.children),
               "couplings": [list(c) for c in ident.couplings]}
        rec.systems.append(row)

        # length_units 0 means metres, and proto3 stores it exactly like an absent
        # field -- so a system in SI is indistinguishable from one that never said.
        # That is an assumption to record, not a defect to warn about; the geometry
        # cross-check (xc-modelqa's job) is what would make it a real finding.
        units_source = "explicit" if ident.length_units else "default_SI"
        row["length_units_source"] = units_source
        if units_source == "default_SI":
            rec.findings.append(Finding(
                "L201", "note", ident.qualified_name,
                "Meta.length_units absent; assumed metres (SI) and recorded as an assumption"))

        # Dangling references break reproducibility: the run cannot be rebuilt from this file alone.
        for ref in loaded.msg.referenced_files:
            if not (p.parent / ref).exists():
                rec.findings.append(Finding(
                    "L202", "warning", ident.qualified_name, f"referenced file missing: {ref}"))

        found, qfind = qois(loaded.msg)
        for f in qfind:
            f.subject = ident.qualified_name
            rec.findings.append(f)
        if not found:
            rec.findings.append(Finding(
                "L302", "note", ident.qualified_name,
                "no Rule-derived quantities of interest; credibility evidence must be supplied"))
        for q in found:
            q["system"] = ident.qualified_name
            rec.qois.append(q)

    for uid, names in registry.collisions().items():
        rec.findings.append(Finding(
            "L103", "warning", f"uid {uid:#x}",
            "session handle shared by: " + ", ".join(names)))

    if cfg is not None:
        for f in cfg.findings:                            # dialect findings ride along
            rec.findings.append(Finding(f.code, "note", str(cfg.path or "-"), f.message))

    return rec


@dataclass
class Drift:
    """One artifact whose recorded identity no longer matches the file on disk."""

    path: str
    model_changed: bool      # True: engineering content moved; False: metadata/session only


def detect_drift(payload: dict, paths) -> tuple[list[Drift], list[str]]:
    """Compare current artifacts against a previously written record.

    Both digests are consulted, because they answer different questions and the
    difference matters: a changed model needs review, while identical semantics in
    new bytes is usually a re-save -- still worth reporting, since an evidence pack
    that no longer describes the files it cites has stopped being evidence.
    """
    by_path = {row["path"]: row for row in payload.get("inputs", [])}
    drifts: list[Drift] = []
    missing: list[str] = []

    for raw in paths:
        p = Path(raw)
        before = by_path.get(str(p.resolve()))
        if before is None:
            continue                                     # not part of this record
        if not p.exists():
            missing.append(str(p)); continue
        now = identity.key_for(p)
        if now.byte_sha256 != before["sha256"]:
            drifts.append(Drift(path=str(p),
                                model_changed=now.semantic_sha256 != before["semantic_sha256"]))

    return drifts, missing


def payload(rec: Record) -> dict:
    """The JSON-serialisable form, in the platform's report envelope."""
    code = rec.worst
    return {
        "tool": TOOL_NAME,
        "version": VERSION,
        "status": {"code": code, "name": STATUS_NAMES.get(code, "Undefined")},
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "inputs": rec.inputs,
        "systems": rec.systems,
        "qois": rec.qois,
        "findings": [{"code": f.code, "level": f.level, "subject": f.subject,
                      "message": f.message} for f in rec.findings],
    }
