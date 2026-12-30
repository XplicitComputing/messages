"""Report rendering for findings and coupling tables (json / csv / md / text)."""
from __future__ import annotations

import csv
import io
import json

from .codes import Finding, Severity
from .couplings import CouplingView
from .modes import mode_name

_SEV_ORDER = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


def sorted_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (_SEV_ORDER[f.severity], f.code, f.subject))


def findings_json(findings: list[Finding]) -> str:
    return json.dumps([f.to_dict() for f in sorted_findings(findings)], indent=2) + "\n"


def findings_csv(findings: list[Finding]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["code", "severity", "subject", "message", "recommendation"])
    for f in sorted_findings(findings):
        writer.writerow([f.code, f.severity.name, f.subject, f.message, f.recommendation])
    return buf.getvalue()


def findings_md(findings: list[Finding], views=None, scores=None) -> str:
    lines = ["# xc-crosstalk check", ""]
    if views is not None and scores is not None:
        lines += ["| coupling | owner | mode | score | verdict |",
                  "|---|---|---|---|---|"]
        for v in sorted(views, key=lambda v: v.name):
            s, verdict = scores.get(v.name, (None, "?"))
            lines.append(f"| {v.name} | {v.owner.name} | {mode_name(v.mode)} | {s} | {verdict} |")
        lines.append("")
    if not findings:
        lines.append("No findings. Every coupling resolves and passes its mode checks.")
        return "\n".join(lines) + "\n"
    lines += ["| code | severity | subject | message |", "|---|---|---|---|"]
    for f in sorted_findings(findings):
        msg = f.message.replace("|", "\\|")
        lines.append(f"| {f.code} | {f.severity.name} | {f.subject} | {msg} |")
    recs = [f for f in sorted_findings(findings) if f.recommendation]
    if recs:
        lines += ["", "## Recommendations"]
        for f in recs:
            lines.append(f"- **{f.code}** ({f.subject}): {f.recommendation}")
    return "\n".join(lines) + "\n"


def coupling_table(views: list[CouplingView], scores: dict[str, tuple[int, str]] | None = None) -> str:
    header = f"{'coupling':<28} {'owner':<14} {'mode':<13} {'src zone':<22} {'tgt zone':<22} score"
    rows = [header, "-" * len(header)]
    for v in sorted(views, key=lambda v: v.name):
        src = f"{v.coupling.source_region.name or '?'}#{v.coupling.source_region.id}"
        tgt = f"{v.coupling.target_region.name or '?'}#{v.coupling.target_region.id}"
        score = f"{scores[v.name][0]}/100 {scores[v.name][1]}" if scores and v.name in scores else "-"
        rows.append(f"{v.name:<28} {v.owner.name:<14} {mode_name(v.mode):<13} "
                    f"{src:<22} {tgt:<22} {score}")
    return "\n".join(rows)
