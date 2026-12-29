"""Field reduction and association classification.

Reductions are single-pass statistics over per-record magnitudes (the scalar
value itself when components == 1), computed in the field's stored units —
dimensions are never silently converted. Association is classified only from
stored facts: topology counts and size_hint. Anything matching more than one
count, or none without a size_hint, is unclassified — never guessed from the
series directory or a name prefix (HANDOFF Issue C).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from .codes import Finding, Severity
from .loaders import FieldRecord, LoadError, load_field

SERIES_SYSTEM = "_system_data"
SERIES_GEOMETRY = "_geometry_data"


@dataclass
class FieldReport:
    series: str                     # _system_data | _geometry_data
    iteration: int
    path: Path
    kind: str                       # Vector64 | Vector32
    name: str
    components: int
    units: str                      # verbatim as stored
    size_hint: list[int]
    records: int
    association: str                # node-indexed | element-indexed | face-indexed | summary | unclassified
    stats: dict                     # min/max/mean/rms over per-record magnitudes, stored units
    findings: list[Finding] = dc_field(default_factory=list)


def reduce_field(values: list[float], components: int) -> dict:
    """min/max/mean/rms of per-record magnitudes. Empty input -> all zeros."""
    if not values or components <= 0:
        return {"min": 0.0, "max": 0.0, "mean": 0.0, "rms": 0.0}
    mags = []
    for i in range(0, len(values) - components + 1, components):
        mags.append(math.sqrt(sum(v * v for v in values[i:i + components])))
    if not mags:  # trailing partial record — reported by the caller as X403
        return {"min": 0.0, "max": 0.0, "mean": 0.0, "rms": 0.0}
    total = math.fsum(mags)
    return {"min": min(mags), "max": max(mags), "mean": total / len(mags),
            "rms": math.sqrt(math.fsum(m * m for m in mags) / len(mags))}


def classify(records: int, counts: dict[str, int], has_size_hint: bool) -> tuple[str, list[str]]:
    """Return (association, candidate labels). Ambiguity is reported, not resolved."""
    matches = [label for label, n in counts.items() if n and records == n]
    if len(matches) == 1:
        return matches[0], matches
    if not matches and has_size_hint and records <= 64:
        # A short vector matching no topology count is a summary (e.g. histogram).
        return "summary", []
    return "unclassified", matches


def _iterations(directory: Path, series: str) -> list[int]:
    base = directory / series
    if not base.is_dir():
        return []
    return sorted(int(p.name) for p in base.iterdir() if p.is_dir() and p.name.isdigit())


def inventory_fields(directory: Path, counts: dict[str, int]) -> list[FieldReport]:
    """Every .xco under _system_data/<i> and _geometry_data/<i>, sorted by series/iteration/name."""
    out: list[FieldReport] = []
    for series in (SERIES_SYSTEM, SERIES_GEOMETRY):
        for idx in _iterations(directory, series):
            data_dir = directory / series / str(idx)
            for path in sorted(data_dir.glob("*.xco")):
                if path.name.startswith("."):
                    continue
                out.append(_load_one(path, series, idx, counts))
    return out


def _load_one(path: Path, series: str, iteration: int,
              counts: dict[str, int]) -> FieldReport:
    try:
        rec: FieldRecord = load_field(path)
    except LoadError as exc:
        return FieldReport(series=series, iteration=iteration, path=path, kind="?",
                           name=path.stem, components=0, units="", size_hint=[],
                           records=0, association="unclassified",
                           stats={"min": 0.0, "max": 0.0, "mean": 0.0, "rms": 0.0},
                           findings=[Finding("X405", Severity.ERROR, str(exc),
                                             subject=str(path))])
    findings: list[Finding] = []
    if rec.components and len(rec.values) % rec.components:
        findings.append(Finding("X403", Severity.ERROR,
                                f"{rec.name}: {len(rec.values)} values not divisible by "
                                f"components={rec.components}", subject=str(path)))
    if not rec.size_hint:
        findings.append(Finding("X402", Severity.WARNING,
                                f"{rec.name}: size_hint absent; record count derived from "
                                f"len(values)/components only", subject=str(path)))
    elif len(rec.size_hint) >= 2 and (rec.size_hint[0] != rec.records or
                                      rec.size_hint[1] != rec.components):
        findings.append(Finding("X402", Severity.WARNING,
                                f"{rec.name}: size_hint={rec.size_hint} disagrees with "
                                f"records={rec.records}, components={rec.components}",
                                subject=str(path)))
    assoc, candidates = classify(rec.records, counts, bool(rec.size_hint))
    if assoc == "unclassified":
        findings.append(Finding("X404", Severity.WARNING,
                                f"{rec.name}: {rec.records} records match topology counts "
                                f"{counts} ambiguously (candidates: {candidates or 'none'})",
                                subject=str(path)))
    return FieldReport(series=series, iteration=iteration, path=path, kind=rec.kind,
                       name=rec.name, components=rec.components, units=rec.units,
                       size_hint=list(rec.size_hint), records=rec.records,
                       association=assoc, stats=reduce_field(rec.values, rec.components),
                       findings=findings)
