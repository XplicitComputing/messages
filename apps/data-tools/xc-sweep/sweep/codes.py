"""Finding codes S1xx–S6xx (spec §8) and exit semantics 0/3/1.

Severity is a default per code; the legacy-units rule (§6) may demote specific
findings to INFO so known-legacy trees like Demo4a audit exit 0 — exit codes stay
reserved for real problems in current data (converge precedent).
"""
from __future__ import annotations

from dataclasses import dataclass

INFO, WARN, ERROR = "INFO", "WARN", "ERROR"

# code: (default severity, one-line meaning)
CODES: dict[str, tuple[str, str]] = {
    # S1xx — study spec & entry points
    "S101": (WARN,  "unknown key ignored (forward compatibility)"),
    "S102": (ERROR, "baseline system missing or unreadable"),
    "S103": (WARN,  "entry-point dataset absent"),
    "S104": (INFO,  "malformed cfg line skipped"),
    "S105": (ERROR, "required study.cfg key missing or empty"),
    # S2xx — sampling plan validity
    "S201": (ERROR, "bounds inverted (min > max)"),
    "S202": (WARN,  "degenerate factor (min == max)"),
    "S203": (WARN,  "runs below Morris minimum r*(k+1)"),
    "S204": (INFO,  "refinement window widened to minimum non-degenerate width"),
    # S3xx — materialization
    "S301": (ERROR, "override type mismatch with target bucket; run failed"),
    "S302": (INFO,  "geometry ref unresolvable — preserved verbatim"),
    "S303": (ERROR, "variant write failure"),
    "S304": (WARN,  "script.variables override path deferred to M2 (needs solved-project fixture)"),
    # S4xx — harvest completeness
    "S401": (WARN,  "_system_data missing or empty at harvest"),
    "S402": (WARN,  "stale outputs detected"),
    "S403": (WARN,  "QoI key absent from results"),
    "S404": (INFO,  "unknown unit string — value recorded raw, not normalized"),
    # S5xx — statistical validity
    "S501": (WARN,  "too few runs for sigma interpretation"),
    "S502": (INFO,  "non-monotone CDF anomaly flag"),
    # S6xx — evidence & provenance
    "S601": (ERROR, "digest mismatch on verify — input changed since identity"),
    "S602": (ERROR, "identity drift after spec edit"),
}


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str

    def __str__(self) -> str:
        return f"[{self.code}|{self.severity}] {self.message}"


def finding(code: str, message: str = "", severity: str | None = None) -> Finding:
    default, meaning = CODES[code]
    return Finding(code, severity or default, message or meaning)


def aggregate_exit(findings) -> int:
    """0 Complete, 3 Warning, else Error — platform convention (Status enum; clean = 21)."""
    sevs = {f.severity for f in findings}
    if ERROR in sevs:
        return 1
    if WARN in sevs:
        return 3
    return 0
