"""Validation: comparison error against a reference, with an honest uncertainty band.

Inputs are XC-native by decision -- real-world data reaches this app already standardised
by whatever mechanism brought it in, so there is no bespoke CSV/DAQ path here.  A
reference datum is a Vector64 (.xco) carrying the same property key as the simulation QoI;
its uncertainty arrives through application parameters (Messages::Variables / *.cfg).

The metric follows ASME V&V 20 in spirit:

    E      = S - D                       comparison error, same units as the QoI
    u_num  = numerical uncertainty       from the convergence study (GCI on the fine grid)
    u_val  = reference uncertainty       from Variables when supplied
    band   = k * sqrt(u_val^2 + u_num^2) combined coverage band

E inside the band is NOT evidence of model error; E outside it is.  With no u_val the
comparison stays indicative (V502) rather than pretending to a verdict it cannot support.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from .codes import Finding, Severity
from . import config as cfg
from . import propertykey as pk
from . import standards as std
from . import vectorio

# Accepted spellings for a reference uncertainty parameter.
UNCERTAINTY_SUFFIXES = (".uncertainty", "_uncertainty", "|Uncertainty", ".u")


@dataclass
class Validation:
    qoi_key: str
    simulated: float | None
    reference: float | None
    units: str = ""
    u_num: float = math.nan          # numerical uncertainty [QoI units]
    u_val: float | None = None       # reference uncertainty  [QoI units]
    k: float = 1.645                 # coverage factor [-]
    band: float = math.nan
    error: float = math.nan
    findings: list[Finding] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        from .codes import exit_code
        return exit_code(self.findings)


def read_reference(path: Path | str, qoi_key: str) -> tuple[float | None, str, list[Finding]]:
    """Load a reference value from an XC field file; XC files are the preferred carrier."""
    import vector_pb2
    out: list[Finding] = []
    path = Path(path)
    v = vector_pb2.Vector64()
    v.ParseFromString(path.read_bytes())
    fld, fnd = vectorio.decode(v)
    out += fnd

    if pk.parse(fld.name).phrase != pk.parse(qoi_key).phrase:
        out.append(Finding("V501", Severity.WARNING,
                           f"reference file carries '{fld.name}', not '{qoi_key}'",
                           subject=str(path), detail={}))
    # A reference is a DATUM, not a field: exactly one record.  Summing or averaging a
    # multi-record Vector64 here would invent a number with no defined meaning, so we
    # refuse instead -- reduce the field first (xc-converge qoi / study) and store the result.
    values = fld.values.ravel() if fld.values.ndim > 1 else fld.values
    if values.size == 0:
        out.append(Finding("V501", Severity.ERROR, f"'{fld.name}' carries no values",
                           subject=str(path)))
        return None, fld.units, out
    if values.size > 1:
        out.append(Finding("V501", Severity.WARNING,
                           f"reference '{fld.name}' holds {values.size} records; a datum must be "
                           f"scalar -- reduce the field first and store one value",
                           subject=str(path), detail={"records": int(values.size)}))
        return None, fld.units, out
    value = float(values[0])

    # dimensional agreement between reference and simulation key
    ref_dims = pk.parse(fld.name).dimensions()
    sim_dims = pk.parse(qoi_key).dimensions()
    if ref_dims is not None and sim_dims is not None and ref_dims != sim_dims:
        out.append(Finding("U104", Severity.WARNING,
                           f"reference dimensions {pk.format_dimensions(ref_dims)} disagree with "
                           f"simulation {pk.format_dimensions(sim_dims)}",
                           subject=str(path), detail={}))
    return value, fld.units, out


def uncertainty_from(params: dict[str, object], qoi_key: str) -> float | None:
    """Find the reference uncertainty among application parameters, by naming convention."""
    for suffix in UNCERTAINTY_SUFFIXES:
        for key, value in params.items():
            if key.lower().endswith(suffix.lower()) and \
               key[: -len(suffix)].lower() == qoi_key.split("|")[0].lower():
                return float(value)
    return None


def validate(qoi_key: str, simulated: float | None, reference_path: Path | str,
             params: dict[str, object] | None = None, standard: str = "asme-vv20",
             u_num_percent: float | None = None) -> Validation:
    """Compare one simulation value against one XC reference datum."""
    findings: list[Finding] = []
    s_std = std.STANDARDS.get(standard, std.STANDARDS["asme-vv20"])

    ref_value, units, rf = read_reference(reference_path, qoi_key)
    findings += rf

    result = Validation(qoi_key=qoi_key, simulated=simulated, reference=ref_value,
                        units=units, k=s_std.coverage_k, findings=findings)
    if simulated is None or ref_value is None:
        findings.append(Finding("V501", Severity.ERROR,
                                "simulation or reference value unavailable; nothing to compare",
                                subject=qoi_key))
        return result

    result.error = simulated - ref_value

    # numerical uncertainty: GCI percent of the simulated magnitude when supplied
    if u_num_percent is not None and math.isfinite(u_num_percent):
        result.u_num = abs(simulated) * u_num_percent / 100.0

    params = params or {}
    result.u_val = uncertainty_from(params, qoi_key)

    if result.u_val is None:
        findings.append(Finding("V502", Severity.WARNING,
                                f"no reference uncertainty for '{qoi_key}' in application "
                                f"parameters; comparison error {result.error:+.6g} {units or ''} "
                                f"is indicative only",
                                subject=qoi_key, detail={"error": result.error}))
        return result

    band = std.validation_band(result.u_val, result.u_num if math.isfinite(result.u_num) else 0.0,
                               s_std.coverage_k)
    result.band = band
    if abs(result.error) <= band:
        findings.append(Finding("V504", Severity.INFO,
                                f"validation passes: |E| = {abs(result.error):.6g} <= "
                                f"k*sqrt(u_val^2+u_num^2) = {band:.6g} (k={s_std.coverage_k})",
                                subject=qoi_key, detail={"error": result.error, "band": band}))
    else:
        findings.append(Finding("V503", Severity.WARNING,
                                f"comparison error exceeds the combined uncertainty band: "
                                f"|E| = {abs(result.error):.6g} > {band:.6g}",
                                subject=qoi_key, detail={"error": result.error, "band": band}))
    return result


def render(v: Validation) -> str:
    lines = [f"validation of '{v.qoi_key}'  [{v.units or 'units unknown'}]", ""]
    lines.append(f"  simulated      : {v.simulated!s:>16}")
    lines.append(f"  reference      : {v.reference!s:>16}")
    lines.append(f"  comparison E   : {v.error:+.9g}" if math.isfinite(v.error) else "  comparison E   : n/a")
    lines.append(f"  u_num          : {v.u_num:.9g}" if math.isfinite(v.u_num) else "  u_num          : not supplied")
    lines.append(f"  u_val          : {v.u_val!s:>16}")
    lines.append(f"  band (k={v.k})     : {v.band:.9g}" if math.isfinite(v.band) else "  band           : n/a")
    for f in sorted(v.findings, key=lambda f: (f.code, f.subject)):
        lines.append(f"[{f.severity.name:<7}] {f.code}  {(f.subject or '-'):<20} {f.message}")
    return "\n".join(lines)


def load_parameters(source: Path | str) -> dict[str, object]:
    """Application parameters from a .cfg file or an XC System's Script.variables."""
    source = Path(source)
    if source.suffix == ".cfg":
        return cfg.load_cfg(source)
    import concept_pb2
    system = concept_pb2.System()
    system.ParseFromString(source.read_bytes())
    return cfg.system_variables(system)
