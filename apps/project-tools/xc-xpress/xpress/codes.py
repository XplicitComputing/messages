"""Finding codes: stable, hierarchical, greppable. Ranges are reserved forever.

Severity follows platform Status semantics: 0 Complete, 3 Warning, else Error.
INFO findings never move the exit code; X-codes describe completeness and
ambiguity of evidence, never quality verdicts (those belong to the gate apps).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Severity(IntEnum):
    INFO = 0
    WARNING = 3
    ERROR = 1


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Severity
    message: str                   # units always explicit where a quantity is named
    subject: str = ""
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": int(self.severity),
                "message": self.message, "subject": self.subject,
                "detail": self.detail}


def exit_code(findings: list[Finding]) -> int:
    if any(f.severity == Severity.ERROR for f in findings):
        return 1
    if any(f.severity == Severity.WARNING for f in findings):
        return 3
    return 0
