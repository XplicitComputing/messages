"""
xcmq.audit -- the model-quality checks for an XC-Messages System.

xc-modelqa solves no physics. It is the pre-solve *model gate*: it verifies
that a serialized System (*.xcs) is structurally sound, that its internal
cross-references resolve, that its IEEE-754 payloads are finite, and -- using
the unit string literals the schema carries on every vector -- that the same
physical quantity is not used with two different dimensions anywhere in the
system. A model that fails this gate will mislead a solver in ways that are
far more expensive to debug than the audit itself.

Findings carry stable codes so scripts and reports can rely on them:

  M1xx  structure      parallel arrays, duplicate names/ids, required fields
  M2xx  references     algorithms, property keys, couplings, file references
  M3xx  dimensional    unit-string parsing, per-key dimension collisions,
                       geometric length-unit consistency
  M4xx  IEEE-754       NaN / Inf in numeric payloads
  M5xx  plausibility   advisory physical sanity (clearly labeled as such)
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

import spatial_pb2

from .system import SystemView, topology_length_units
from .units import UnitsError, length_unit_name, parse_units

# --------------------------------------------------------------------------- #
#  findings                                                                    #
# --------------------------------------------------------------------------- #

SEV_ERROR = "ERROR"
SEV_WARNING = "WARNING"
SEV_INFO = "INFO"


@dataclass
class Finding:
    severity: str      # ERROR | WARNING | INFO
    code: str          # stable finding code (M1xx ... M5xx)
    message: str
    location: str = ""  # dotted path into the System, when applicable

    def to_dict(self) -> dict:
        return {"severity": self.severity, "code": self.code,
                "message": self.message, "location": self.location}


@dataclass
class AuditResult:
    findings: list[Finding] = field(default_factory=list)
    summary: dict = field(default_factory=dict)

    def add(self, severity: str, code: str, message: str, location: str = "") -> None:
        self.findings.append(Finding(severity, code, message, location))

    @property
    def n_error(self) -> int:
        return sum(1 for f in self.findings if f.severity == SEV_ERROR)

    @property
    def n_warning(self) -> int:
        return sum(1 for f in self.findings if f.severity == SEV_WARNING)

    @property
    def n_info(self) -> int:
        return sum(1 for f in self.findings if f.severity == SEV_INFO)

    @property
    def status_code(self) -> int:
        """Platform Status code for this audit (common/status.h semantics)."""
        if self.n_error:
            return 1   # Error
        if self.n_warning:
            return 3   # Warning
        return 21      # Complete

    def by_code(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.code] = out.get(f.code, 0) + 1
        return out


# --------------------------------------------------------------------------- #
#  M1xx -- structure                                                           #
# --------------------------------------------------------------------------- #

_VAR_BLOCKS = ("int", "bool", "double", "string")


def check_structure(view: SystemView, res: AuditResult) -> None:
    for sv in view.scripts:
        sc = view.system.script[sv.index]
        loc = f"script[{sv.index}]"
        # M103: required identifiers
        if not sc.name:
            res.add(SEV_ERROR, "M103", "script has an empty name (scripts are referenced by name)", loc)
        # M101: parallel arrays -- names/values must agree; descriptions may be omitted
        for kind in _VAR_BLOCKS:
            n_names = len(getattr(sc.variables, f"{kind}_names"))
            n_values = len(getattr(sc.variables, f"{kind}_values"))
            n_desc = len(getattr(sc.variables, f"{kind}_descriptions"))
            if n_names != n_values:
                res.add(SEV_ERROR, "M101",
                        f"variables.{kind}: {n_names} names vs {n_values} values (parallel arrays must agree)",
                        loc)
            elif n_desc and n_desc != n_names:
                res.add(SEV_WARNING, "M101",
                        f"variables.{kind}: {n_names} names vs {n_desc} descriptions",
                        loc)
        # M102: duplicate variable names
        for kind in _VAR_BLOCKS:
            names = list(getattr(sc.variables, f"{kind}_names"))
            seen: set[str] = set()
            for nm in names:
                if nm in seen:
                    res.add(SEV_ERROR, "M102", f"duplicate {kind} variable name {nm!r}", loc)
                seen.add(nm)
        all_names: list[tuple[str, str]] = []
        for kind in _VAR_BLOCKS:
            all_names.extend((kind, nm) for nm in getattr(sc.variables, f"{kind}_names"))
        by_name: dict[str, list[str]] = {}
        for kind, nm in all_names:
            by_name.setdefault(nm, []).append(kind)
        for nm, kinds in by_name.items():
            if len(kinds) > 1 and len(set(kinds)) > 1:
                res.add(SEV_WARNING, "M102",
                        f"variable name {nm!r} declared in multiple types: {', '.join(kinds)}", loc)
        # M104: duplicate nonzero command ids
        seen_ids: set[int] = set()
        for j, cid in enumerate(sv.command_ids):
            if cid and cid in seen_ids:
                res.add(SEV_ERROR, "M104", f"duplicate command id {cid} at sequence[{j}]",
                        f"{loc}.command[{j}]")
            if cid:
                seen_ids.add(cid)
        # M105/M106/M107: per-command checks
        for j, cmd in enumerate(sc.sequence):
            cloc = f"{loc}.command[{j}]"
            has_id = cmd.region_id != 0
            has_type = cmd.region_type != 0
            if has_id != has_type:
                which = "region_id" if has_id else "region_type"
                res.add(SEV_WARNING, "M105", f"{which} set without its pair (region_type/region_id)", cloc)
            if not cmd.function.name:
                sev = SEV_ERROR if (cmd.args_are_set or cmd.is_ready) else SEV_WARNING
                res.add(sev, "M106",
                        f"command has an empty function name"
                        + (" but claims args_are_set/is_ready" if (cmd.args_are_set or cmd.is_ready) else ""),
                        cloc)
            fn = cmd.function
            if len(fn.argument_types) != len(fn.argument_descriptions):
                res.add(SEV_WARNING, "M107",
                        f"function {fn.name!r}: {len(fn.argument_types)} argument types vs "
                        f"{len(fn.argument_descriptions)} descriptions", cloc)
            if len(fn.optional_types) != len(fn.optional_descriptions):
                res.add(SEV_WARNING, "M107",
                        f"function {fn.name!r}: {len(fn.optional_types)} optional types vs "
                        f"{len(fn.optional_descriptions)} descriptions", cloc)

    for mv in view.models:
        if not mv.name:
            res.add(SEV_ERROR, "M103", "model has an empty name (models are referenced by name)", mv.path)


# --------------------------------------------------------------------------- #
#  M2xx -- references                                                          #
# --------------------------------------------------------------------------- #

SAMPLING_MODE_MAX = 8  # concept.proto: enum(0:8) default..immersed


def _command_data_names(cmd) -> set[str]:
    return {v.name for v in cmd.data.data}


def check_references(view: SystemView, res: AuditResult, check_files: bool = False) -> None:
    sys = view.system
    known_functions = set(view.function_names)
    system_name = sys.meta.name

    # M201/M204: model-level name references (soft: server built-ins exist)
    for mv in view.models:
        for alg in mv.algorithms:
            if alg not in known_functions:
                res.add(SEV_WARNING, "M201",
                        f"model {mv.name!r} lists algorithm {alg!r}, not bound to any command "
                        f"in this system (may be a server built-in)", mv.path)
        for cond in mv.compatible_conditions:
            if cond not in known_functions:
                res.add(SEV_WARNING, "M204",
                        f"model {mv.name!r} lists condition {cond!r}, not bound to any command "
                        f"in this system (may be a server built-in)", mv.path)

    # M202/M203: per-command property-key binding
    for sv in view.scripts:
        sc = view.system.script[sv.index]
        for j, cmd in enumerate(sc.sequence):
            cloc = f"script[{sv.index}].command[{j}]"
            fn = cmd.function
            data_names = _command_data_names(cmd)
            for pk in fn.inputs:
                if pk not in sv.variable_names and pk not in data_names:
                    res.add(SEV_ERROR, "M202",
                            f"function {fn.name!r} requires input {pk!r}, bound neither in script "
                            f"variables nor command data (unbound input)", cloc)
            for pk in list(fn.constants) + list(fn.to_be_defined):
                if pk not in sv.variable_names and pk not in data_names:
                    res.add(SEV_WARNING, "M203",
                            f"function {fn.name!r} references {pk!r}, absent from script variables "
                            f"and command data (may be set at runtime)", cloc)

    # M205..M208: couplings
    known_systems = set(view.children) | ({system_name} if system_name else set())
    for k, cp in enumerate(sys.couplings):
        cloc = f"coupling[{k}]"
        for end, name in (("source", cp.source_system), ("target", cp.target_system)):
            if name and name not in known_systems:
                sev = SEV_ERROR if cp.enabled else SEV_WARNING
                res.add(sev, "M205",
                        f"{end}_system {name!r} matches neither the system name nor a declared child",
                        cloc)
        if cp.sampling_mode > SAMPLING_MODE_MAX:
            res.add(SEV_ERROR, "M206",
                    f"sampling_mode {cp.sampling_mode} out of range 0-{SAMPLING_MODE_MAX}", cloc)
        if cp.enabled and not (cp.forward or cp.reverse):
            res.add(SEV_WARNING, "M207", "enabled coupling has neither forward nor reverse set", cloc)
        if cp.enabled:
            for end, zone in (("source_region", cp.source_region), ("target_region", cp.target_region)):
                if not zone.name:
                    res.add(SEV_WARNING, "M208", f"enabled coupling has an empty {end} name", cloc)

    # M209: referenced files on disk (opt-in; paths are relative to the .xcs file)
    if check_files and view.path and view.path != "<memory>":
        base = os.path.dirname(os.path.abspath(view.path))
        for rf in sys.referenced_files:
            p = rf if os.path.isabs(rf) else os.path.join(base, rf)
            if not os.path.isfile(p):
                res.add(SEV_WARNING, "M209", f"referenced file not found: {rf}", "system")

    # M210: meta property keys vs the vector inventory (soft; runtime-resolvable)
    known_vectors = {v.name for v in view.vectors if v.name}
    for pk in sys.meta.properties:
        if pk not in known_vectors:
            res.add(SEV_INFO, "M210", f"meta property key {pk!r} matches no vector in this system "
                                      f"(may resolve at runtime)", "meta")


# --------------------------------------------------------------------------- #
#  M3xx -- dimensional analysis                                                #
# --------------------------------------------------------------------------- #


def check_dimensional(view: SystemView, res: AuditResult,
                      geometry: spatial_pb2.Topology | None = None) -> None:
    # M301/M302/M303: parse every annotated unit string; group by vector name
    by_name: dict[str, list[tuple[str, str, object]]] = {}  # name -> [(path, units, Unit)]
    n_annotated = 0
    for v in view.vectors:
        if not v.units.strip():
            continue
        n_annotated += 1
        try:
            u = parse_units(v.units)
        except UnitsError as exc:
            res.add(SEV_ERROR, "M301", f"unparseable units {v.units!r}: {exc}", v.path)
            continue
        if not v.name:
            continue  # anonymous vectors cannot collide by name
        by_name.setdefault(v.name, []).append((v.path, v.units, u))

    for name, entries in sorted(by_name.items()):
        dims: dict[frozenset, list] = {}
        strings: dict[str, list] = {}
        for path, s, u in entries:
            key = frozenset(u.dims.items())
            dims.setdefault(key, []).append((path, s))
            strings.setdefault(s, []).append(path)
        if len(dims) > 1:  # M302: same quantity, different dimensions
            detail = "; ".join(f"{s} {u.dimension_string()} at {p}" for p, s, u in entries)
            res.add(SEV_ERROR, "M302",
                    f"property key {name!r} used with {len(dims)} different dimensions: {detail}",
                    ", ".join(p for p, _, _ in entries))
        elif len(strings) > 1:  # M303: same dimension, aliased unit strings
            res.add(SEV_INFO, "M303",
                    f"property key {name!r} uses equivalent unit spellings: "
                    + ", ".join(sorted(strings)), ", ".join(p for p, _, _ in entries))

    # M304/M305: geometric length-unit consistency
    lu = view.length_units_enum
    if geometry is not None:
        topo_lu = topology_length_units(geometry)
        for block_name, enum in topo_lu:
            if lu is None:
                res.add(SEV_WARNING, "M304",
                        f"system assumes SI meters but {block_name}.length_units declares "
                        f"{length_unit_name(enum)} (enum {enum})",
                        f"geometry:{block_name}")
            elif enum != lu:
                res.add(SEV_WARNING, "M304",
                        f"length-unit mismatch: system uses {length_unit_name(lu)} (enum {lu}) but "
                        f"{block_name}.length_units declares {length_unit_name(enum)} (enum {enum})",
                        f"geometry:{block_name}")
    if view.length_units_source == "assumed-SI":
        res.add(SEV_INFO, "M305",
                "no nonzero length_units found in meta; SI meters assumed "
                "(proto3 cannot distinguish unset from 0=mm)", "meta")

    res.summary["vectors"] = {
        "total": len(view.vectors),
        "annotated": n_annotated,
        "unannotated": len(view.vectors) - n_annotated,
        "distinct_names": len(by_name),
    }


# --------------------------------------------------------------------------- #
#  M4xx -- IEEE-754 sanity                                                     #
# --------------------------------------------------------------------------- #


def _scan_doubles(res: AuditResult, location: str, values) -> None:
    bad = [i for i, x in enumerate(values) if isinstance(x, float) and (math.isnan(x) or math.isinf(x))]
    if bad:
        first = values[bad[0]]
        kind = "NaN" if math.isnan(first) else "Inf"
        res.add(SEV_ERROR, "M401",
                f"{len(bad)} non-finite value(s) ({kind}); first at index {bad[0]}", location)


def check_ieee754(view: SystemView, res: AuditResult) -> None:
    sys = view.system
    for v in view.vectors:
        _scan_doubles(res, v.path, v.values)
    # sparse matrices bound to commands / models / constants
    for rec_path, rec in _all_records(sys):
        for k, sm in enumerate(rec.matrix):
            _scan_doubles(res, f"{rec_path}.matrix[{k}]", sm.values)
    for field_name in ("local_transform", "local_rate", "local_accel"):
        vals = getattr(sys, field_name)
        if vals:
            _scan_doubles(res, field_name, vals)
    meta = sys.meta
    for field_name in ("global_transform", "global_rate", "global_accel"):
        vals = getattr(meta, field_name)
        if vals:
            _scan_doubles(res, f"meta.{field_name}", vals)


def _all_records(sys):
    """Yield (path, Record64) for every record reachable from the System."""
    for i, sc in enumerate(sys.script):
        for j, cmd in enumerate(sc.sequence):
            yield f"script[{i}].command[{j}]", cmd.data
    for m_i, m in enumerate(sys.models):
        _yield_model_records(m, f"model[{m_i}]")
    if sys.physical_constants.data or sys.physical_constants.matrix:
        yield "physical_constants", sys.physical_constants


def _yield_model_records(m, path):
    if m.default_data.data or m.default_data.matrix:
        yield path, m.default_data
    for k, sub in enumerate(m.sub_models):
        yield from _yield_model_records(sub, f"{path}.sub[{k}]")


# --------------------------------------------------------------------------- #
#  M5xx -- advisory physical plausibility                                      #
# --------------------------------------------------------------------------- #

# key-name patterns for quantities that must be non-negative in any material model.
# Advisory only: a match is a heuristic, and the finding says so.
POSITIVE_KEY_RE = re.compile(
    r"(density|\brho\b|viscosity|conductiv|capacity|modulus|stiffness|mass|thickness)",
    re.IGNORECASE
)


def check_plausibility(view: SystemView, res: AuditResult) -> None:
    sys = view.system
    for v in view.vectors:
        if not v.path.startswith("physical_constants"):
            continue
        if not POSITIVE_KEY_RE.search(v.name or ""):
            continue
        neg = [i for i, x in enumerate(v.values) if isinstance(x, float) and x < 0.0]
        if neg:
            res.add(SEV_WARNING, "M501",
                    f"physical constant {v.name!r} has {len(neg)} negative value(s) "
                    f"(first at index {neg[0]}); advisory: key name implies a non-negative quantity",
                    v.path)


# --------------------------------------------------------------------------- #
#  driver                                                                      #
# --------------------------------------------------------------------------- #


def run_audit(view: SystemView, geometry: spatial_pb2.Topology | None = None,
              check_files: bool = False) -> AuditResult:
    """Run the full audit; findings are ordered by code for stable reports."""
    res = AuditResult()
    check_structure(view, res)
    check_references(view, res, check_files=check_files)
    check_dimensional(view, res, geometry=geometry)
    check_ieee754(view, res)
    check_plausibility(view, res)
    res.findings.sort(key=lambda f: (f.code, f.location))
    res.summary["counts"] = {"error": res.n_error, "warning": res.n_warning, "info": res.n_info}
    res.summary["codes"] = res.by_code()
    return res
