"""Convergence studies: a family of runs, one quantity of interest, defensible numbers.

A refinement family is NOT an iteration series.  Iterations advance time; levels change h.
Conflating them would manufacture convergence out of transient behaviour, so levels are
supplied explicitly and h is MEASURED from each level's own topology rather than assumed
uniform -- when ratios disagree we say so (C405) and use the general-order formulation.

Heavy work stays with xcompute-server; this module reads XC files, reduces them with
server-consistent quadrature, and reasons about the result.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from .codes import Finding, Severity, exit_code
from . import propertykey as pk
from . import quadrature as quad
from . import standards as std
from . import topology as topo
from . import units as U
from . import vectorio
from .xcschema import SeriesState, _state


@dataclass
class Level:
    """One run in the family: a mesh, its measured h, and one reduced quantity."""

    label: str
    path: Path
    h: float                       # characteristic length [local units]
    h_source: str
    length_unit: str
    qoi: float | None = None
    qoi_units: str = ""
    dimensions: tuple[int, ...] | None = None
    findings: list[Finding] = field(default_factory=list)


@dataclass
class Study:
    """The analysed family plus every standard's verdict on it."""

    qoi_key: str
    domain: str
    levels: list[Level]
    order: float = math.nan
    extrapolated: float = math.nan
    ratios: tuple[float, ...] = ()
    uniform: bool = True
    gci: dict[str, float] = field(default_factory=dict)
    asymptotic: float = math.nan
    findings: list[Finding] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return exit_code(self.findings)


def _parse_topo(path: Path):
    import spatial_pb2
    t = spatial_pb2.Topology()
    t.ParseFromString(Path(path).read_bytes())
    return t


def load_level(path: Path, qoi_key: str, domain: str, weights: str = "lumped") -> Level:
    """Measure h and reduce one quantity of interest from a single run directory."""
    path = Path(path)
    stem = path.name
    state: SeriesState = _state(path, stem, 0)
    findings: list[Finding] = []

    import concept_pb2
    message = concept_pb2.System()
    if state.xcs is not None:
        message.ParseFromString(state.xcs.read_bytes())
    lu_symbol = U.LENGTH_UNITS.get(int(message.meta.length_units), "?")

    if state.topology is None:
        findings.append(Finding("C406", Severity.ERROR, f"no topology in {path}", subject=stem))
        return Level(stem, path, math.nan, "unavailable", lu_symbol, None, "", None, findings)

    topology_msg = _parse_topo(state.topology)          # parsed once, used twice
    mesh = topo.read_topology(topology_msg)
    h, h_source = topo.characteristic_length(mesh)
    findings += topo.audit_topology(topology_msg, mesh, name=stem)

    w, dom, qfind = quad.nodal_weights(mesh, weights)
    findings += qfind + quad.check_weights(w, mesh, dom)

    value, vunits, vdims = _reduce(state, qoi_key, w, domain, findings, stem)
    return Level(stem, path, h, h_source, lu_symbol, value, vunits, vdims, findings)


def _reduce(state: SeriesState, qoi_key: str, weights, domain: str,
            findings: list[Finding], stem: str):
    """Find the requested key among this level's fields and integrate it."""
    import vector_pb2
    for fp in state.fields:
        v = vector_pb2.Vector64()
        v.ParseFromString(Path(fp).read_bytes())
        fld, fnd = vectorio.decode(v)
        findings += fnd
        if pk.parse(fld.name).phrase != pk.parse(qoi_key).phrase:
            continue

        values = (fld.values[:, 0] if fld.is_vector else
                  (fld.values.ravel() if fld.values.ndim == 2 else fld.values))
        if weights is not None and len(values) != len(weights):
            findings.append(Finding("C406", Severity.ERROR,
                                    f"'{qoi_key}' has {len(values)} records but the mesh yields "
                                    f"{len(weights)} nodal measures", subject=str(fp)))
            return None, fld.units, None

        value = quad.integral(values, weights if domain != quad.SCALAR else None)
        dims = list(pk.parse(qoi_key).dimensions() or (0,) * 7)
        if domain == quad.SURFACE:
            dims[1] += 2                                   # [L^2] from dA
        elif domain == quad.VOLUME:
            dims[1] += 3                                   # [L^3] from dV
        return value, fld.units, tuple(dims)

    findings.append(Finding("C406", Severity.ERROR, f"no field named '{qoi_key}' in {stem}",
                            subject=stem, detail={"available": [f.name for f in state.fields]}))
    return None, "", None


def analyse(levels: list[Level], standards: tuple[str, ...] = ("asme-vv20",),
            qoi_key: str = "", domain: str = quad.SURFACE) -> Study:
    """Order, extrapolation and GCI for one quantity across the family.

    Levels sort coarse to fine by measured h, so r > 1 always means genuine refinement;
    the three finest carry the verdict -- p from their differences, f_ext from the two
    finest, GCI on the fine grid.
    """
    study_findings: list[Finding] = []
    usable = [lv for lv in levels if lv.qoi is not None and math.isfinite(lv.h) and lv.h > 0]
    for lv in levels:
        study_findings += lv.findings

    if len(usable) < 3:
        study_findings.append(Finding("C401", Severity.WARNING,
                                      f"{len(usable)} usable level(s); three or more are needed "
                                      f"for an observed order of accuracy", subject="study"))
        return Study(qoi_key or (levels[0].label if levels else ""), domain, levels,
                     findings=study_findings)

    usable.sort(key=lambda lv: -lv.h)                 # coarse -> fine
    hs = [lv.h for lv in usable]
    if len({round(h, 12) for h in hs}) < 3:
        study_findings.append(Finding("C408", Severity.WARNING,
                                      "levels do not present three distinct characteristic lengths",
                                      subject="study", detail={"h": hs}))

    r21, r32 = hs[0] / hs[1], hs[1] / hs[2]           # coarse->mid, mid->fine [-]
    uniform = abs(r21 - r32) <= 1e-6 * max(r21, r32)
    if not uniform:
        study_findings.append(Finding("C405", Severity.INFO,
                                      f"refinement ratios differ ({r21:.4g} vs {r32:.4g}); "
                                      f"general-order formulation used",
                                      subject="study", detail={"r21": r21, "r32": r32}))

    coarse_val, middle_val, fine_val = (lv.qoi for lv in usable[:3])
    p = (std.observed_order(fine_val, middle_val, coarse_val, r32) if uniform
         else std.observed_order_general(fine_val, middle_val, coarse_val, r21, r32))

    if math.isnan(p):
        study_findings.append(Finding("C404", Severity.WARNING,
                                      "successive differences change sign or vanish; no observed "
                                      "order can be assigned (oscillatory or exact agreement)",
                                      subject="study", detail={"values": [fine_val, middle_val, coarse_val]}))
        return Study(qoi_key or usable[0].label, domain, levels, order=p, ratios=(r21, r32),
                     uniform=uniform, findings=study_findings)

    if not (0.0 < p <= 12.0):
        study_findings.append(Finding("C402", Severity.WARNING,
                                      f"observed order p = {p:.4g} lies outside the plausible range "
                                      f"(0, 12]; treat GCI as indicative", subject="study", detail={"p": p}))

    f_ext = std.richardson_general(fine_val, middle_val, p, r32)

    gci: dict[str, float] = {}
    for key in standards:
        s = std.STANDARDS.get(key)
        if s is not None:
            gci[key] = std.gci(fine_val, middle_val, p, r32, std.factor_of_safety(s, len(usable)))

    primary = standards[0] if standards and standards[0] in std.STANDARDS else None
    gci_fine = gci.get(primary, math.nan) if primary else math.nan
    gci_coarse = (std.gci(middle_val, coarse_val, p, r21, std.STANDARDS[primary].fs_many_grid)
                  if primary else math.nan)
    asymptotic = std.asymptotic_ratio(gci_coarse, gci_fine, p, r21)

    if not math.isnan(asymptotic) and abs(asymptotic - 1.0) > 0.3:
        study_findings.append(Finding("C403", Severity.WARNING,
                                      f"asymptotic ratio {asymptotic:.4g} deviates from unity; the "
                                      f"three levels are not all in the asymptotic range",
                                      subject="study", detail={"ratio": asymptotic}))

    return Study(qoi_key or usable[0].label, domain, levels, order=p, extrapolated=f_ext,
                 ratios=(r21, r32), uniform=uniform, gci=gci, asymptotic=asymptotic,
                 findings=study_findings)


def render(study: Study) -> str:
    lines = [f"quantity of interest : {study.qoi_key}  (domain={study.domain})", "",
             f"{'level':<28}{'h [unit]':>12}{'value':>16}   h-source"]
    for lv in sorted(study.levels, key=lambda x: -(x.h if math.isfinite(x.h) else 0)):
        val = "n/a" if lv.qoi is None else f"{lv.qoi:+.9g}"
        lines.append(f"{lv.label:<28}{lv.h:>12.6g}{val:>16}   {lv.h_source}")

    tail = ["", f"refinement ratios  : r(coarse->mid) = {study.ratios[0]:.6g}, "
                f"r(mid->fine) = {study.ratios[1]:.6g}" + ("" if study.uniform else "   [non-uniform]")]
    tail.append(f"observed order p : {study.order:.9g}" if math.isfinite(study.order)
                else "observed order p : unavailable")
    tail.append(f"extrapolated     : {study.extrapolated:+.9g}" if math.isfinite(study.extrapolated)
                else "extrapolated     : unavailable")
    lines += tail

    if study.gci:
        lines += ["", f"{'standard':<40}{'Fs':>6}{'GCI_fine [%]':>15}"]
        for key, val in study.gci.items():
            s = std.STANDARDS[key]
            lines.append(f"{s.label:<40}{std.factor_of_safety(s, len(study.levels)):>6.2f}{val:>15.5g}")
        if math.isfinite(study.asymptotic):
            lines += ["", f"asymptotic ratio  : {study.asymptotic:.6g}  (unity = all levels asymptotic)"]

    for f in sorted(study.findings, key=lambda f: (f.code, f.subject)):
        lines.append(f"[{f.severity.name:<7}] {f.code}  {(f.subject or '-'):<24} {f.message}")
    return "\n".join(lines)


def to_json(study: Study) -> dict:
    """Machine-readable record; the seed of the M4 evidence package."""
    return {"tool": "xc-converge", "quantity_of_interest": study.qoi_key, "domain": study.domain,
            "levels": [{"label": lv.label, "path": str(lv.path), "h": lv.h, "h_source": lv.h_source,
                        "length_unit": lv.length_unit, "qoi": lv.qoi, "units": lv.qoi_units}
                       for lv in study.levels],
            "ratios": {"r21": study.ratios[0] if study.ratios else None,
                       "r32": study.ratios[1] if len(study.ratios) > 1 else None,
                       "uniform": study.uniform},
            "observed_order": study.order, "extrapolated": study.extrapolated,
            "gci_percent": study.gci, "asymptotic_ratio": study.asymptotic,
            "findings": [f.as_dict() for f in study.findings], "exit_code": study.exit_code,
            "status": {"code": {0: 21, 3: 3}.get(study.exit_code, 1),
                       "name": {0: "Complete", 3: "Warning"}.get(study.exit_code, "Error"),
                       "exit_code": study.exit_code}}


def write_json(study: Study, path: Path) -> None:
    Path(path).write_text(json.dumps(to_json(study), indent=2, sort_keys=True) + "\n")
