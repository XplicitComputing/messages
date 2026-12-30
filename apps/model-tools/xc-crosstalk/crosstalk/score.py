"""Readiness scoring: one 0-100 number per coupling, with a verdict band.

Deductions are severity-driven (ERROR -25, WARNING -8, INFO -1) plus two metric
penalties that findings alone understate: poor bounding-box overlap and an
h-ratio outside the strict band. Deterministic; identical inputs score identically.
"""
from __future__ import annotations

from .codes import Finding, Severity
from .couplings import CouplingView
from .modes import MODE_GUIDANCE

_DEDUCTION = {Severity.ERROR: 25, Severity.WARNING: 8, Severity.INFO: 1}


def verdict(score: int) -> str:
    if score >= 90:
        return "Ready"
    if score >= 70:
        return "Conditional"
    if score >= 40:
        return "At risk"
    return "Blocked"


def score_coupling(view: CouplingView, findings: list[Finding]) -> tuple[int, str]:
    score = 100
    for f in findings:
        if f.subject == view.name:
            score -= _DEDUCTION[f.severity]
    overlap = view.metrics.get("overlap_fraction")
    if overlap is not None and overlap < 0.5:
        score -= round(10 * (1 - overlap))
    hr = view.metrics.get("h_ratio")
    if hr is not None and not (0.5 <= hr <= 2.0):
        score -= 5
    # Continuous gap penalty for zero/small-gap modes: readiness degrades smoothly
    # with separation instead of stepping only when a finding fires.
    gap = view.metrics.get("min_gap")
    if gap is not None and MODE_GUIDANCE.get(view.mode, {}).get("gap_class") in ("zero", "small"):
        hs = view.src_geom.characteristic_h if view.src_geom else None
        ht = view.tgt_geom.characteristic_h if view.tgt_geom else None
        h_min = min((h for h in (hs, ht) if h), default=None)
        if h_min:
            score -= round(20 * gap / (gap + 0.05 * h_min))
    return max(0, min(100, score)), verdict(max(0, min(100, score)))
