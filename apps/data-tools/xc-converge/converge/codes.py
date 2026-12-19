"""Finding codes: stable, hierarchical, greppable.  Ranges are reserved forever."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Severity(IntEnum):
    INFO = 0        # observation only; does not move the exit code
    WARNING = 3     # usable result, but a human should look
    ERROR = 1       # must not be trusted as-is


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Severity
    message: str                   # units always explicit
    subject: str = ""
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": int(self.severity), "message": self.message,
                "subject": self.subject, "detail": self.detail}


CATALOG: dict[str, str] = {
    # units & consistency
    "U102": "declared length unit disagrees with data-derived scale",
    "U103": "child geometry scale inconsistent with ancestor global bounds",
    "U104": "quantity units string could not be parsed dimensionally",
    "U105": "geometric_length_units disagrees with the scale of stored coordinates",
    "U106": "info-string length unit disagrees with the enum (legacy provenance)",
    "U107": "a file saved after the SI-first change still shows legacy units",
    "U108": "field carries registry dimensions known to be wrong; server patch pending",
    # topology integrity
    "T201": "element measures absent; areas recomputed from coordinates",
    "T202": "surface is unwelded (one vertex triple per triangle)",
    "T203": "Euler characteristic deviates from 2 for a closed surface",
    "T204": "face connectivity references nodes outside the node array",
    "T205": "ndim disagrees with populated entity sets",
    # property keys & extraction
    "Q301": "weights or alignment inconsistent; reduction skipped or approximate",
    "Q303": "requested entity dimensionality is empty for this system",
    "Q304": "Vector64.interleaved flag disagrees with the writer's row-major layout",
    "Q305": "component count / geometry cross-check result",
    "Q306": "property or modifier name is not in the known vocabulary",
    # convergence
    "C401": "fewer than three refinement levels supplied",
    "C402": "observed order outside plausible range",
    "C403": "not in asymptotic range; GCI reported with caution",
    "C404": "oscillatory (non-monotonic) convergence detected",
    "C405": "refinement ratios non-uniform; general-order formulation used",
    "C406": "quantity of interest could not be extracted from a level",
    "C408": "fewer than three distinct characteristic lengths supplied",
    # validation
    "V501": "no reference datum supplied for this quantity",
    "V502": "reference lacks uncertainty; comparison is indicative only",
    "V503": "comparison error exceeds the combined uncertainty band",
    "V504": "validation passes within the combined uncertainty band",
    # evidence & provenance
    "E601": "input hash recorded but schema revision unknown",
    "E602": "fallback (dot-prefixed) state used in place of current state",
    "E603": "iteration series discovered; per-iteration snapshots present",
    "E604": "an input recorded in the evidence is missing",
    "E605": "a recorded input changed after the study was written",
    "E606": "every recorded input verified against its hash",
}


def exit_code(findings: list[Finding]) -> int:
    """House contract: 0 Complete, 3 Warning, 1 Error."""
    if any(f.severity is Severity.ERROR for f in findings):
        return int(Severity.ERROR)
    if any(f.severity is Severity.WARNING for f in findings):
        return int(Severity.WARNING)
    return int(Severity.INFO)
