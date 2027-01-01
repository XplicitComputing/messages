"""xcl.dossier -- the credibility evidence matrix, in Markdown and PDF.

The frame is AIAA G-077's: verification asks whether the equations are being
solved right, validation whether the right equations are being solved, and
credibility is the judgement that follows from both. ASME V&V 40 contributes the
shape -- a risk-informed list of activities, each with evidence or an explicit gap.

Every row is derived mechanically from what the artifacts and gate reports actually
contain. Where XC-Messages carries no data for an activity -- convergence history,
experimental comparison -- the row says so plainly. A dossier that implied coverage
it did not have would be worse than no dossier at all, because it would be trusted.

The engineer still makes the credibility call; this assembles the paper and names
what is missing from it.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path

from . import gates as gates_mod
from . import pdf as pdfmod

# Activity list, in the order a reviewer reads it. 'basis' cites where the idea comes
# from; nothing here claims conformance to any standard.
ACTIVITIES = (
    ("Context of use", "AIAA G-077 / ASME V&V 40", 
     "The question asked of the model, and the decision it supports."),
    ("Model formulation verification", "AIAA G-077 sec. on code/model verification",
     "Structure, references and units are internally consistent (xc-modelqa)."),
    ("Discretisation verification", "mesh quality / topology audit",
     "The mesh is sound enough to discretise the equations on (xc-meshqa)."),
    ("Solution verification", "AIAA G-077 solution verification",
     "Numerical error is bounded: iteration, residual and grid behaviour."),
    ("Validation evidence", "AIAA G-077 / ASME V&V 40 validation activities",
     "Comparison against experiment for the quantities of interest."),
    ("Provenance and traceability", "xc-ledger",
     "Every input is identified by content, and drift is detectable."),
)

EVIDENCED, PARTIAL, GAP = "evidenced", "partial", "gap"


@dataclass
class Row:
    """One activity with the evidence found for it -- or the gap left open."""

    name: str
    basis: str
    purpose: str
    status: str
    detail: str


def _row(index: int, status: str, detail: str) -> Row:
    """Build a row from the activity table by position, naming every field at use."""
    name, basis, purpose = ACTIVITIES[index]
    return Row(name=name, basis=basis, purpose=purpose, status=status, detail=detail)


def build_rows(payload: dict, gate_list: list[gates_mod.GateEvidence]) -> list[Row]:
    """Derive every row from the record and the gates attached to it."""
    rows: list[Row] = []
    systems = payload.get("systems", []) or []
    qois = payload.get("qois", []) or []
    findings = payload.get("findings", []) or []

    model_gates = [g for g in gate_list if g.tool == "xc-modelqa"]
    mesh_gates = [g for g in gate_list if g.tool == "xc-meshqa"]

    # -- context of use ------------------------------------------------------
    comments = [s.get("comments", "") for s in systems]
    stated = next((c for c in comments if c), "")
    rows.append(_row(0, EVIDENCED if stated else GAP,
                     stated or "no question recorded in Meta.comments -- supply before review"))

    # -- model formulation ---------------------------------------------------
    if model_gates:
        g = max(model_gates, key=lambda x: x.timestamp)
        m = g.metrics
        rows.append(_row(1, EVIDENCED if g.passed else PARTIAL,
                        f"{g.tool} {g.version} status={g.status_name}; "
                        f"errors={m.get('errors')} warnings={m.get('warnings')}"))
    else:
        rows.append(_row(1, GAP, "no xc-modelqa report attached to this record"))

    # -- discretisation ------------------------------------------------------
    if mesh_gates:
        g = max(mesh_gates, key=lambda x: x.timestamp)
        m = g.metrics
        rows.append(_row(2, EVIDENCED if g.passed else PARTIAL,
                        f"{g.tool} status={g.status_name}; nodes={m.get('nodes')} "
                        f"violations={m.get('criteria_violations')} defects={m.get('defects')}"))
    else:
        rows.append(_row(2, GAP, "no xc-meshqa report attached to this record"))

    # -- solution verification -----------------------------------------------
    # The schema carries iteration and save_interval but no residual history, so an
    # honest dossier cannot claim numerical-error evidence from artifacts alone.
    rows.append(_row(3, GAP,
                    "XC-Messages records iteration counters, not convergence history; "
                    "attach solver residuals or a grid study"))

    # -- validation ----------------------------------------------------------
    if qois:
        criteria = "; ".join(f"{q['pk']} op={q['op']} {q['value']}" for q in qois[:4])
        rows.append(_row(4, PARTIAL,
                        f"{len(qois)} acceptance criterion/criteria defined ({criteria}); "
                        "no experimental comparison linked"))
    else:
        rows.append(_row(4, GAP, "no Rule-derived quantities of interest to validate"))

    # -- provenance ----------------------------------------------------------
    drift_notes = [f["message"] for f in findings if f.get("code") == "L203"]
    rows.append(_row(5, EVIDENCED,
                    f"{len(payload.get('inputs', []))} artifact(s) identified by SHA-256 and "
                    f"semantic digest; {len(drift_notes)} drift note(s)"))
    return rows


def handle_text(system: dict) -> str:
    """The session uid as a reviewer should see it; identity.uid_hex uses '-' for unset."""
    value = system.get("uid_session_handle")
    return "(none)" if value in (None, "", "-") else str(value)


def revision_text(system: dict) -> str:
    """Render a reflected Revision as the 'major.minor' an engineer would write."""
    rev = system.get("revision") or {}
    if isinstance(rev, dict) and ("major_rev" in rev or "minor_rev" in rev):
        return f"{rev.get('major_rev', 0)}.{rev.get('minor_rev', 0)}"
    return str(rev) if rev else "-"


def _timestamp(payload: dict) -> datetime.datetime:
    """The ledger's own clock -- never the wall clock, or output stops being stable."""
    try:
        return datetime.datetime.fromisoformat(payload.get("timestamp", ""))
    except ValueError:
        return datetime.datetime(1970, 1, 1)


def to_markdown(payload: dict, gate_list: list[gates_mod.GateEvidence]) -> str:
    """A plain-text dossier: diffable, reviewable in any editor, no tooling needed."""
    rows = build_rows(payload, gate_list)
    status = payload.get("status", {})
    lines = [
        f"# Evidence dossier -- {payload.get('tool', 'xc-ledger')} record",
        "",
        f"* generated {payload.get('timestamp', '?')} by "
        f"{payload.get('tool')} {payload.get('version')}",
        f"* status: **{status.get('name')} ({status.get('code')})**",
        "",
        "## Credibility evidence matrix",
        "",
        "| activity | basis | status | evidence / gap |",
        "|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r.name} | {r.basis} | **{r.status}** | {r.detail} |")

    lines += ["", "### What each activity means", ""]
    for name, basis, purpose in ACTIVITIES:
        lines.append(f"* **{name}** ({basis}) -- {purpose}")

    lines += ["", "## Systems of record", ""]
    for s in payload.get("systems", []):
        lines.append(f"* **{s['qualified_name']}** -- uid handle `{handle_text(s)}`, "
                     f"series `{s.get('series') or '-'}`, revision {revision_text(s)}")

    lines += ["", "## Quantities of interest", ""]
    for q in payload.get("qois", []):
        lines.append(f"* `{q['pk']}` op={q['op']} value={q['value']} -- from {q['origin']}")
    if not payload.get("qois"):
        lines.append("* none recorded")

    lines += ["", "## Gate evidence", ""]
    for g in gate_list:
        matched = ", ".join(Path(p).name for p in g.matched) or "(no artifact match)"
        lines.append(f"* **{g.tool}** {g.version} -- {g.status_name} ({g.status_code}), "
                     f"{g.timestamp}; describes {matched}")
    if not gate_list:
        lines.append("* no gate reports attached")

    lines += ["", "## Artifact inventory", "",
              "| kind | artifact | bytes | sha256 | semantic sha256 |", "|---|---|---|---|---|"]
    for row in payload.get("inputs", []):
        lines.append(f"| {row['kind']} | `{Path(row['path']).name}` | {row['size_bytes']} "
                     f"| `{row['sha256'][:16]}` | `{row['semantic_sha256'][:16]}` |")

    lines += ["", "## Findings", ""]
    for f in payload.get("findings", []):
        lines.append(f"* `[{f['code']}]` {f['level']} -- {f['subject']}: {f['message']}")
    if not payload.get("findings"):
        lines.append("* none")

    lines += ["", "---", "",
              "_Credibility is a judgement for the responsible engineer; this document "
              "assembles evidence and names gaps. It asserts no conformance to any standard._", ""]
    return "\n".join(lines)


def to_pdf(payload: dict, gate_list: list[gates_mod.GateEvidence], out_path: str | Path) -> Path:
    """Render the same dossier as a deterministic PDF -- identical bytes every time."""
    rows = build_rows(payload, gate_list)
    doc = pdfmod.Pdf(title=f"Evidence dossier -- {payload.get('tool')} record",
                     timestamp=_timestamp(payload))
    doc.new_page()

    systems = ", ".join(s["qualified_name"] for s in payload.get("systems", [])) or "no systems"
    status = payload.get("status", {})
    doc.title_block("Evidence Dossier",
                    f"{payload.get('tool')} {payload.get('version')} -- recorded "
                    f"{payload.get('timestamp', '?')} -- status {status.get('name')}")

    doc.heading("Credibility evidence matrix")
    doc.paragraph("Verification asks whether the equations are solved right; validation asks "
                  "whether the right equations are solved. Rows below state what this record "
                  "actually evidences, and where it does not.", size=9)
    doc.spacer(4)
    doc.table(["activity", "status", "evidence / gap"],
              [[r.name, r.status, r.detail] for r in rows], [0.34, 0.12, 0.54], size=8.5)

    doc.heading("Systems of record")
    for s in payload.get("systems", []):
        doc.paragraph(f"{s['qualified_name']} -- uid handle {handle_text(s)}, "
                      f"series {s.get('series') or '-'}, revision {revision_text(s)}", size=9)

    doc.heading("Quantities of interest")
    if payload.get("qois"):
        doc.mono([f"{q['pk']:<24s} op={q['op']:<3d} value={q['value']:<10g} {q['origin']}"
                  for q in payload["qois"]])
    else:
        doc.paragraph("none recorded", size=9)

    doc.heading("Gate evidence")
    if gate_list:
        for g in gate_list:
            matched = ", ".join(Path(p).name for p in g.matched) or "(no artifact match)"
            doc.paragraph(f"{g.tool} {g.version}: {g.status_name} ({g.status_code}) at "
                          f"{g.timestamp}; describes {matched}", size=9)
    else:
        doc.paragraph("no gate reports attached", size=9)

    doc.heading("Artifact inventory")
    doc.table(["kind", "artifact", "bytes", "sha256"],
              [[r["kind"], Path(r["path"]).name, str(r["size_bytes"]), r["sha256"][:16]]
               for r in payload.get("inputs", [])], [0.16, 0.34, 0.12, 0.38])

    doc.heading("Findings")
    if payload.get("findings"):
        doc.mono([f"[{f['code']}] {f['level']:<7s} {Path(f['subject']).name}: {f['message']}"
                  for f in payload["findings"]])
    else:
        doc.paragraph("none", size=9)

    doc.spacer(10)
    doc.rule()
    doc.paragraph("Credibility is a judgement for the responsible engineer; this document "
                  "assembles evidence and names gaps. It asserts no conformance to any standard.",
                  size=8)
    return doc.save(out_path)
