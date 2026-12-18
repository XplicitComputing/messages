"""
xcmq.system -- loading and structural views over an XC-Messages System.

A *.xcs file is a serialized Messages::System (concept.proto): the domain
setup, its solver scripts, physical models, conditions, couplings, and
physical constants. This module turns the raw protobuf into auditable views:

  * a census of every structural element (scripts, models, commands,
    variables, couplings, referenced files);
  * a flat inventory of every Vector64/Vector32 reachable from the System,
    each tagged with its location path and its unit string literal -- the
    raw material for whole-system dimensional analysis;
  * length-unit resolution following the ecosystem convention (explicit
    override > Meta.length_units when nonzero > SI assumption).

Node coordinates and geometry stay in their local length units; every derived
quantity this package reports is expressed in SI.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import concept_pb2  # generated XC-Messages bindings (see bindings/python)
import meta_pb2
import spatial_pb2
import vector_pb2

from .units import LENGTH_UNIT_NAMES, UnitsError, length_unit_name, meters_per_length_unit


class SystemError(Exception):
    """A *.xcs file could not be loaded as a Messages::System."""


# --------------------------------------------------------------------------- #
#  views                                                                       #
# --------------------------------------------------------------------------- #

@dataclass
class VectorRef:
    """One Vector64/Vector32 reachable from the System, with its provenance.

    path   : dotted location, e.g. 'script[0].command[2].data.T'
    name   : the vector's name (often a property key)
    units  : the unit string literal as stored ('' = unannotated)
    n      : number of scalar values
    is64   : True for Vector64, False for Vector32
    values : reference to the packed value container (no copy; audit-only)
    """
    path: str
    name: str
    units: str
    n: int
    is64: bool
    values: list = field(default_factory=list)


@dataclass
class ScriptView:
    index: int
    name: str
    n_commands: int
    command_ids: list[int]
    var_int: int
    var_bool: int
    var_double: int
    var_string: int
    variable_names: set[str] = field(default_factory=set)


@dataclass
class ModelView:
    index: int          # position in the flattened model list (top-level first, depth-first)
    path: str           # e.g. 'model[1].sub[0]'
    name: str
    n_dofs: int
    algorithms: list[str]
    available_outputs: list[str]
    extra_properties: list[str]
    compatible_conditions: list[str]
    n_default_vectors: int


@dataclass
class SystemView:
    """Auditable view over a Messages::System message."""
    system: concept_pb2.System
    path: str = "<memory>"
    scripts: list[ScriptView] = field(default_factory=list)
    models: list[ModelView] = field(default_factory=list)
    vectors: list[VectorRef] = field(default_factory=list)
    function_names: dict[str, list[str]] = field(default_factory=dict)  # name -> [locations]
    n_couplings: int = 0
    n_conditions: int = 0
    length_units_enum: int | None = None   # resolved geometric length units (None = SI assumed)
    length_units_source: str = "assumed-SI"

    # -- derived ------------------------------------------------------------ #

    @property
    def meta(self) -> meta_pb2.Meta:
        return self.system.meta

    @property
    def children(self) -> list[str]:
        return list(self.system.children)

    @property
    def referenced_files(self) -> list[str]:
        return list(self.system.referenced_files)

    @property
    def n_commands(self) -> int:
        return sum(s.n_commands for s in self.scripts)

    @property
    def n_variables(self) -> int:
        return sum(s.var_int + s.var_bool + s.var_double + s.var_string for s in self.scripts)

    def variable_names_all(self) -> set[str]:
        names: set[str] = set()
        for s in self.scripts:
            names |= s.variable_names
        return names


# --------------------------------------------------------------------------- #
#  construction                                                                #
# --------------------------------------------------------------------------- #

def _walk_models(models, prefix: str, out: list[ModelView], vecs: list[VectorRef]) -> None:
    for i, m in enumerate(models):
        path = f"model[{i}]" if not prefix else f"{prefix}.sub[{i}]"
        out.append(ModelView(
            index=len(out),
            path=path,
            name=m.name,
            n_dofs=len(m.dofs),
            algorithms=list(m.algorithms),
            available_outputs=list(m.available_outputs),
            extra_properties=list(m.extra_properties),
            compatible_conditions=list(m.compatible_conditions),
            n_default_vectors=len(m.default_data.data),
        ))
        if m.default_data.data:
            _collect_record_vectors(m.default_data, path, vecs)
        if m.sub_models:
            _walk_models(m.sub_models, path, out, vecs)


def _collect_record_vectors(record: vector_pb2.Record64, prefix: str, out: list[VectorRef]) -> None:
    for k, v in enumerate(record.data):
        out.append(VectorRef(f"{prefix}.data[{k}]", v.name, v.units, len(v.values), True, list(v.values)))


def _collect_function_vectors(fn: concept_pb2.Function, prefix: str, out: list[VectorRef]) -> None:
    for k, v in enumerate(fn.data):
        out.append(VectorRef(f"{prefix}.data[{k}]", v.name, v.units, len(v.values), True, list(v.values)))


def build_view(sys: concept_pb2.System, path: str = "<memory>") -> SystemView:
    """Build a SystemView from a parsed Messages::System message."""
    view = SystemView(system=sys, path=path)

    # scripts: census + variable names + bound function names
    for i, sc in enumerate(sys.script):
        sv = ScriptView(
            index=i,
            name=sc.name,
            n_commands=len(sc.sequence),
            command_ids=[c.id for c in sc.sequence],
            var_int=len(sc.variables.int_names),
            var_bool=len(sc.variables.bool_names),
            var_double=len(sc.variables.double_names),
            var_string=len(sc.variables.string_names),
        )
        sv.variable_names = set(sc.variables.int_names) | set(sc.variables.bool_names) \
            | set(sc.variables.double_names) | set(sc.variables.string_names)
        view.scripts.append(sv)
        for j, cmd in enumerate(sc.sequence):
            loc = f"script[{i}].command[{j}]"
            if cmd.function.name:
                view.function_names.setdefault(cmd.function.name, []).append(loc)
            _collect_function_vectors(cmd.function, loc, view.vectors)
            if cmd.data.data:
                _collect_record_vectors(cmd.data, loc, view.vectors)

    # models (including sub-models; their default_data vectors are collected in the walk)
    _walk_models(sys.models, "", view.models, view.vectors)

    # physical constants
    if sys.physical_constants.data:
        _collect_record_vectors(sys.physical_constants, "physical_constants", view.vectors)

    # client-side staged media (Vector32 extras), when present in the file
    for j, vis in enumerate(sys.meta.media):
        for k, v in enumerate(vis.extras):
            view.vectors.append(
                VectorRef(f"meta.media[{j}].extras[{k}]", v.name, v.units, len(v.values), False,
                         list(v.values))
            )

    view.n_couplings = len(sys.couplings)
    view.n_conditions = len(sys.conditions)

    # length-unit resolution (first hit wins; 0 is ambiguous in proto3)
    lu = sys.meta.length_units
    if lu:
        view.length_units_enum = lu
        view.length_units_source = "meta.length_units"
    elif sys.meta.geometric_length_units:
        view.length_units_enum = sys.meta.geometric_length_units
        view.length_units_source = "meta.geometric_length_units"
    else:
        view.length_units_enum = None
        view.length_units_source = "assumed-SI"
    return view


def load_system(path: str) -> SystemView:
    """Load a *.xcs file as a Messages::System and build its view."""
    if not os.path.isfile(path):
        raise SystemError(f"no such file: {path}")
    sys = concept_pb2.System()
    with open(path, "rb") as fin:
        blob = fin.read()
    try:
        sys.ParseFromString(blob)
    except Exception as exc:  # DecodeError
        raise SystemError(f"{path}: not a valid serialized Messages::System ({exc})") from exc
    return build_view(sys, path)


def load_topology(path: str) -> spatial_pb2.Topology:
    """Load a *.xcg file (used for cross-file length-unit consistency)."""
    if not os.path.isfile(path):
        raise SystemError(f"no such file: {path}")
    topo = spatial_pb2.Topology()
    with open(path, "rb") as fin:
        blob = fin.read()
    try:
        topo.ParseFromString(blob)
    except Exception as exc:
        raise SystemError(f"{path}: not a valid serialized Messages::Topology ({exc})") from exc
    return topo


def topology_length_units(topo: spatial_pb2.Topology) -> list[tuple[str, int]]:
    """Every length_units annotation carried by a Topology's control blocks.

    Returns [(block_name, enum), ...] for the nonzero entries only -- proto3
    cannot distinguish 'unset' from zero, and 0 (mm) is the enumeration's
    first value, so a zero here is ambiguous and reported separately.
    """
    found = []
    for block_name in ("grid_control", "mesh_control", "tree_control"):
        block = getattr(topo, block_name)
        lu = block.length_units
        if lu:
            found.append((block_name, lu))
    return found
