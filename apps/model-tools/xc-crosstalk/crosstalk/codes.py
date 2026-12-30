"""Finding codes and platform exit semantics for xc-crosstalk.

Exit codes follow the AHI convention used by every app in the deck:
    0 Complete, 3 Warning (findings present but no errors), anything else Error.
Coupling findings live in the I8xx range, clear of the other apps' bands
(U/T/Q/C/V/E/M).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Severity(IntEnum):
    INFO = 0
    WARNING = 1
    ERROR = 2

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.name.capitalize()


@dataclass
class Finding:
    code: str
    severity: Severity
    message: str
    subject: str = ""                       # coupling name or system path
    detail: dict = field(default_factory=dict)
    recommendation: str = ""                # how the user fixes it (the guidance half)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity.name,
            "message": self.message,
            "subject": self.subject,
            "detail": self.detail,
            "recommendation": self.recommendation,
        }


def exit_code(findings: list[Finding]) -> int:
    if any(f.severity == Severity.ERROR for f in findings):
        return 1
    if any(f.severity == Severity.WARNING for f in findings):
        return 3
    return 0
