"""
xccopilot.report -- rendering and status mapping.

Exit codes mirror the platform Status semantics shared with xc-meshqa:
    0 Complete -- no findings, or info only
    3 Warning  -- warnings present, no errors
    1 Error    -- at least one error-severity finding
"""

from __future__ import annotations

import json

STATUS_NAMES = {0: "Complete", 1: "Error", 3: "Warning"}
_SEV_ORDER = {"error": 0, "warning": 1, "info": 2}


def status_of(findings: list) -> int:
    """Map a finding list to the platform status code (see module docstring)."""
    sevs = {f.severity for f in findings}
    if "error" in sevs:
        return 1
    if "warning" in sevs:
        return 3
    return 0


def render_report(title: str, findings: list, summary: str = "",
                  extra_lines: list[str] | None = None) -> str:
    """Console rendering: severity-sorted findings with a status footer."""
    lines = [f"== {title} ==", ""]
    if extra_lines:
        lines += [f"  {l}" for l in extra_lines]
        lines.append("")
    ordered = sorted(findings, key=lambda f: (_SEV_ORDER.get(f.severity, 3), f.check))
    if not ordered:
        lines.append("  (no findings)")
    for f in ordered:
        tag = {"error": "ERROR  ", "warning": "WARNING", "info": "INFO   "}[f.severity]
        src = "" if f.source == "deterministic" else " [llm]"
        loc = f"  ({f.field})" if f.field else ""
        lines.append(f"  {tag} {f.check}{src}{loc}")
        lines.append(f"         {f.message}")
    if summary:
        lines += ["", f"  LLM summary: {summary}"]
    status = status_of(findings)
    lines += ["", f"status: {STATUS_NAMES[status]} (exit {status})"]
    return "\n".join(lines)


def write_json(path: str, payload: dict) -> None:
    """JSON artifact for downstream tooling (and the demo's verification)."""
    import os
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fout:
        json.dump(payload, fout, indent=2, ensure_ascii=False)
        fout.write("\n")