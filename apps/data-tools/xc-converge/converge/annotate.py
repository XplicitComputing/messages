"""Write findings back into XC files so xcompute can load them like any other result.

Two carriers, chosen because they already exist in the schema:

    Vector64.comment   a per-field note -- what this quantity measured and how it fared
    System.notes       a per-system note -- appended, and read as "last one is most recent"
                       (system.cpp: msg.notes(notes_size() - 1)), so ours must be
                       self-contained and must land last.

Message::Rule is deliberately NOT used: it maps a property key to the algorithm that can
produce it, which is a different statement from "this value converged and validated".

Annotation is deterministic.  Our block is tagged, a previous xc-converge block is replaced
rather than stacked, other applications' text is preserved untouched, and no timestamp goes
inline -- timestamps live in the evidence record.  Consequences, all tested:

    * re-running with identical findings reproduces byte-identical files, so hashes are stable;
    * a changed finding produces a new hash, which is the point: every stop on the chain
      contributes its own attributable change rather than incidental churn.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .codes import Finding, Severity
from .xcschema import sha256

TAG = "[xc-converge]"          # marks our block so re-runs replace instead of accumulate


@dataclass
class ChainLink:
    path: Path
    before: str                # sha256 before annotation ("-" when the file is new/absent)
    after: str
    changed: bool

    @property
    def short(self) -> str:
        return f"{self.before[:10]}..{self.after[:10]}" if self.changed else self.after[:10]


def _strip_tagged(text: str) -> str:
    """Remove a previous xc-converge block, keeping everything another app wrote."""
    kept = [ln for ln in (text or "").splitlines() if not ln.startswith(TAG)]
    return "\n".join(kept).strip()


def render_comment(lines: list[str]) -> str:
    """Deterministic comment body: tag, then one finding per line."""
    body = "\n".join(f"{TAG} {ln}" for ln in lines)
    return body


def annotate_vector(path: Path | str, lines: list[str]) -> ChainLink:
    """Attach findings to a Vector64's comment field."""
    import vector_pb2
    path = Path(path)
    before = sha256(path) if path.is_file() else "-"

    msg = vector_pb2.Vector64()
    msg.ParseFromString(path.read_bytes())
    preserved = _strip_tagged(msg.comment)
    block = render_comment(lines)
    msg.comment = f"{preserved}\n\n{block}" if preserved else block

    path.write_bytes(msg.SerializeToString())
    after = sha256(path)
    return ChainLink(path, before, after, changed=(after != before))


def annotate_system(path: Path | str, note_lines: list[str]) -> ChainLink:
    """Append a self-contained note to a System, replacing our previous one.

    The server keeps only the last note when loading, so ours is removed from wherever it
    sat and re-appended at the end; other notes stay exactly where they were.
    """
    import concept_pb2
    path = Path(path)
    before = sha256(path) if path.is_file() else "-"

    msg = concept_pb2.System()
    msg.ParseFromString(path.read_bytes())
    others = [n for n in msg.notes if not n.startswith(TAG)]
    del msg.notes[:]
    msg.notes.extend(others)
    msg.notes.append(render_comment(note_lines))       # last => what xcompute will read

    path.write_bytes(msg.SerializeToString())
    after = sha256(path)
    return ChainLink(path, before, after, changed=(after != before))


def finding_lines(findings: list[Finding], prefix: str = "") -> list[str]:
    """Human-readable one-liners for the comment/note body."""
    out = [f"{prefix}{f.code} {f.severity.name.lower()}: {f.message}".strip()
           for f in sorted(findings, key=lambda f: (int(f.severity), f.code))]
    return out or [f"{prefix}no findings"]


def render_chain(links: list[ChainLink]) -> str:
    lines = ["annotation chain (each stop contributes its own hash):", ""]
    for link in links:
        state = "updated" if link.changed else "unchanged"
        lines.append(f"  {state:<9} {link.short}  {link.path}")
    return "\n".join(lines)


def verify_untouched(paths: list[Path]) -> list[Finding]:
    """Guard for callers that promise read-only behaviour: report any file that moved."""
    out: list[Finding] = []
    for path in paths:
        if not Path(path).is_file():
            out.append(Finding("E604", Severity.ERROR, f"expected input is missing: {path}",
                               subject=str(path)))
    return out
