"""
xccopilot.context -- build the LLM context from a System's content & references.

A System (the XC-Messages domain abstraction) carries two kinds of material:

  * **content**    -- its own message fields: meta, models, variables,
                      conditions, couplings, physical constants;
  * **references** -- the external files it names (referenced_files), chiefly
                      *.xcg geometries.

build_brief() folds both into a SystemBrief: a compact, unit-annotated JSON
view of the system that is small enough to sit inside an LLM prompt yet rich
enough for the model to (a) populate the fields the definition is missing and
(b) flag what it cannot determine. For a digital twin -- several systems
coupled together -- each system gets its own brief plus a project-level
coupling map.

Spatial-physical consistency follows the house policy shared with xc-meshqa:
node coordinates stay in the file's *local* length units (user-defined at
runtime); every derived quantity (bounds, measures) is reported in SI meters.
Systems work in SI by default: an undeclared system length unit resolves to
meters. Geometries carry their own local units -- user-specified at runtime
or declared in the file's control block -- which are transformed from local
to global SI space (bounds_local -> bounds_si) at this boundary.
Length-unit resolution order (first hit wins), for system and geometry alike:
  1. explicit argument (source: "argument");
  2. the declaration on the message itself -- meta.length_units for a
     System, the control block for a Topology (source: "meta" /
     "mesh_control" / "grid_control") -- when present and nonzero; proto3
     cannot distinguish 'unset' from 0, so a zero enum is treated as
     undeclared, never as mm;
  3. SI meters, the default (source: "default_SI"); an undeclared geometry
     is flagged in its census notes, since its local->SI transform is then
     an assumption the user should confirm with --length-units.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field

import numpy as np

import concept_pb2   # generated XC-Messages binding (see bindings/python)
import spatial_pb2  # generated XC-Messages binding (see bindings/python)

from .schema_doc import LENGTH_UNIT_FACTORS, LENGTH_UNIT_NAMES, SI_LENGTH_UNITS


class ContextError(ValueError):
    """A referenced file could not be interpreted."""


# --------------------------------------------------------------------------- #
#  System message I/O (*.xcs)                                                  #
# --------------------------------------------------------------------------- #

def load_system(path: str) -> concept_pb2.System:
    """Load a Messages::System from a *.xcs file (protobuf serialization)."""
    if not os.path.isfile(path):
        raise ContextError(f"no such file: {path}")
    with open(path, "rb") as fin:
        sys_msg = concept_pb2.System()
        sys_msg.ParseFromString(fin.read())
    return sys_msg


def save_system(sys_msg: concept_pb2.System, path: str) -> None:
    """Serialize a Messages::System to a *.xcs file."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fout:
        fout.write(sys_msg.SerializeToString())


# --------------------------------------------------------------------------- #
#  geometry census (the 'references' half of the context)                      #
# --------------------------------------------------------------------------- #

@dataclass
class GeometryCensus:
    """What a referenced *.xcg contributes to the system's context."""
    filename: str
    name: str = ""
    ndim: int = 3
    n_nodes: int = 0
    element_counts: dict[str, int] = field(default_factory=dict)   # type name -> count
    region_ids: list[int] = field(default_factory=list)            # sorted unique cell/face ids
    bounds_local: tuple[list[float], list[float]] | None = None    # (min, max) in local units
    bounds_si: tuple[list[float], list[float]] | None = None       # (min, max) in meters
    length_units: int | None = None                                # enum 0-7 or None (unknown)
    unit_source: str = "default_SI"                                # argument|mesh_control|grid_control|default_SI
    notes: list[str] = field(default_factory=list)


def _element_type_names() -> dict[int, str]:
    """Element type codes (xcompute-server common/element_types.h)."""
    return {
        1: "NODE1", 2: "LINE2", 3: "LINE3", 4: "LINE4",
        20: "TRI3", 21: "TRI6", 24: "QUAD4", 25: "QUAD5", 26: "QUAD8",
        30: "TET4", 31: "TET10", 45: "HEX8", 46: "HEX20", 47: "HEX27",
        50: "PYRAMID5", 51: "PRISM6",
    }


def census_geometry(path: str, length_units: int | None = None) -> GeometryCensus:
    """Summarize a *.xcg Topology for the brief (counts, regions, SI bounds).

    Mirrors xc-meshqa's loader leniency and unit policy: a broken reference is
    reported as a census with notes, not an exception, so review can flag it.
    """
    c = GeometryCensus(filename=os.path.basename(path))
    if not os.path.isfile(path):
        c.notes.append("file not found")
        return c
    try:
        with open(path, "rb") as fin:
            topo = spatial_pb2.Topology()
            topo.ParseFromString(fin.read())
    except Exception as exc:  # noqa: BLE001 -- a bad reference must not kill review
        c.notes.append(f"unparseable Topology: {exc}")
        return c

    c.name = topo.name or os.path.basename(path)
    c.ndim = int(topo.ndim) if topo.ndim else 3

    # nodes: positions live in Elements.element_centers (house convention)
    centers = np.asarray(topo.nodes.element_centers, dtype=np.float64)
    n_idx = len(topo.nodes.element_indices)
    if centers.size:
        if n_idx and centers.size % n_idx == 0 and (centers.size // n_idx) in (2, 3):
            stride = centers.size // n_idx
        elif centers.size % c.ndim == 0:
            stride = c.ndim
        else:
            c.notes.append(f"node positions ({centers.size}) inconsistent with ndim={c.ndim}")
            stride = 0
        if stride:
            coords = centers.reshape(-1, stride)
            c.n_nodes = len(coords)
            padded = np.zeros((len(coords), 3))
            padded[:, :stride] = coords
            lo = [float(v) for v in padded.min(axis=0)]
            hi = [float(v) for v in padded.max(axis=0)]
            c.bounds_local = (lo, hi)

    # element sets: cells > faces > edges, whichever carry connectivity
    names = _element_type_names()
    for attr in ("cells", "faces", "edges"):
        es = getattr(topo, attr)
        if not len(es.node_indices):
            continue
        n_el = len(es.element_indices)
        counts: dict[str, int] = {}
        for t in es.element_types[:n_el]:
            key = names.get(int(t), f"TYPE{int(t)}")
            counts[key] = counts.get(key, 0) + 1
        c.element_counts.update(counts)
        c.region_ids.extend(sorted(set(int(i) for i in es.element_ids[:n_el])))

    if c.n_nodes == 0 and not c.element_counts:
        c.notes.append("topology contains no nodes or elements")

    # length units: user-specified local units (see module docstring).
    # The resolution always lands on a concrete enum, so the local->SI
    # transform below is total; 'default_SI' marks the meters fallback.
    if length_units is not None:
        if int(length_units) not in range(8):
            raise ContextError(f"length_units must be 0-7, got {int(length_units)}")
        c.length_units = int(length_units)
        c.unit_source = "argument"
    elif topo.HasField("mesh_control") and topo.mesh_control.length_units != 0:
        c.length_units = int(topo.mesh_control.length_units)
        c.unit_source = "mesh_control"
    elif topo.HasField("grid_control") and topo.grid_control.length_units != 0:
        c.length_units = int(topo.grid_control.length_units)
        c.unit_source = "grid_control"
    else:
        c.length_units = SI_LENGTH_UNITS
        c.unit_source = "default_SI"
        c.notes.append(
            "length units not declared; SI meters assumed -- pass "
            "--length-units if the geometry uses other local units"
        )

    # SI bounds: local coordinates scaled by the resolved unit factor
    if c.bounds_local is not None:
        m_per_unit = LENGTH_UNIT_FACTORS[LENGTH_UNIT_NAMES[c.length_units]]   # [m per local unit]
        lo, hi = c.bounds_local
        c.bounds_si = ([v * m_per_unit for v in lo], [v * m_per_unit for v in hi])
    return c


# --------------------------------------------------------------------------- #
#  the brief (content + references)                                            #
# --------------------------------------------------------------------------- #

@dataclass
class SystemBrief:
    """The LLM-facing view of one System: content folded with its references."""
    name: str
    comments: str = ""
    series: str = ""
    length_units: int = SI_LENGTH_UNITS      # enum 0-7; SI meters when undeclared
    unit_source: str = "argument"            # argument|meta|default_SI
    models: list[dict] = field(default_factory=list)
    n_scripts: int = 0
    variables: dict[str, dict] = field(default_factory=dict)   # kind -> {name: {value, description}}
    conditions: list[dict] = field(default_factory=list)
    couplings: list[dict] = field(default_factory=list)
    physical_constants: dict[str, float] = field(default_factory=dict)
    referenced_files: list[str] = field(default_factory=list)
    geometry: list[GeometryCensus] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    # -- content ---------------------------------------------------------- #

    @staticmethod
    def _zip_variables(sys_msg: concept_pb2.System) -> dict[str, dict]:
        """Zip the parallel Variables arrays into {kind: {name: {value, description}}}.

        Solver variables live on the script(s) (Script.variables), not on the
        System itself. A name with no value is reported as value None -- that
        is precisely the 'field to populate' signal the setup flow looks for.
        A NaN double is the unfilled-slot placeholder written by
        populate._rewrite_variables and reads back the same way: as a gap.
        """
        out: dict[str, dict] = {}
        for scr in sys_msg.script:
            v = scr.variables
            for kind, names, values, descs in (
                ("double", v.double_names, v.double_values, v.double_descriptions),
                ("string", v.string_names, v.string_values, v.string_descriptions),
                ("bool", v.bool_names, v.bool_values, v.bool_descriptions),
                ("int", v.int_names, v.int_values, v.int_descriptions),
            ):
                for i, nm in enumerate(names):
                    value = values[i] if i < len(values) else None
                    if kind == "double" and isinstance(value, float) and math.isnan(value):
                        value = None  # NaN placeholder: unfilled slot
                    desc = descs[i] if i < len(descs) else ""
                    out.setdefault(kind, {}).setdefault(
                        nm, {"value": value, "description": desc})
        return out

    @staticmethod
    def _record64_keys(rec) -> dict[str, float]:
        """Flatten a Record64 (e.g. physical_constants) to {pk: value}."""
        out: dict[str, float] = {}
        for vec in rec.data:
            if len(vec.values):
                out[vec.name or "unnamed"] = float(vec.values[0])
        return out

    def to_dict(self) -> dict:
        """JSON-able view (also the unit-test surface)."""
        return {
            "name": self.name,
            "comments": self.comments,
            "series": self.series,
            "length_units": LENGTH_UNIT_NAMES[self.length_units],
            "unit_source": self.unit_source,
            "models": self.models,
            "n_scripts": self.n_scripts,
            "variables": self.variables,
            "conditions": self.conditions,
            "couplings": self.couplings,
            "physical_constants": self.physical_constants,
            "referenced_files": self.referenced_files,
            "geometry": [
                {
                    "filename": g.filename, "name": g.name, "ndim": g.ndim,
                    "n_nodes": g.n_nodes, "element_counts": g.element_counts,
                    "region_ids": g.region_ids,
                    "bounds_local": g.bounds_local, "bounds_si": g.bounds_si,
                    "length_units": LENGTH_UNIT_NAMES[g.length_units],
                    "unit_source": g.unit_source, "notes": g.notes,
                }
                for g in self.geometry
            ],
            "notes": self.notes,
        }

    def to_prompt(self) -> str:
        """Compact JSON text for LLM prompts (indent=1 keeps tokens low)."""
        return json.dumps(self.to_dict(), indent=1, ensure_ascii=False)


def build_brief(sys_msg: concept_pb2.System, base_dir: str | None = None,
                length_units: int | None = None) -> SystemBrief:
    """Fold a System's content and its referenced files into a SystemBrief.

    base_dir resolves relative referenced_files (default: the system message's
    meta.directory, else the current working directory).
    """
    b = SystemBrief(name=sys_msg.meta.name or "unnamed")
    b.comments = sys_msg.meta.comments
    b.series = sys_msg.meta.series

    # length units of the *system*: explicit argument > meta declaration >
    # SI meters. Systems work in SI by default (meta.length_units == 0 is
    # ambiguous under proto3; a zero enum reads as undeclared, never mm).
    if length_units is not None:
        b.length_units = int(length_units)
        b.unit_source = "argument"
    elif sys_msg.meta.length_units != 0:
        b.length_units = int(sys_msg.meta.length_units)
        b.unit_source = "meta"
    else:
        b.length_units = SI_LENGTH_UNITS
        b.unit_source = "default_SI"

    base = base_dir or sys_msg.meta.directory or os.getcwd()

    # -- content: models --------------------------------------------------- #
    for m in sys_msg.models:
        b.models.append({
            "name": m.name,
            "dofs": list(m.dofs),
            "algorithms": list(m.algorithms),
            "available_outputs": list(m.available_outputs),
            "default_data_keys": sorted(b._record64_keys(m.default_data).keys()) if m.HasField("default_data") else [],
        })

    # -- content: variables, conditions, couplings, constants -------------- #
    b.n_scripts = len(sys_msg.script)
    b.variables = SystemBrief._zip_variables(sys_msg)
    for c in sys_msg.conditions:
        b.conditions.append({
            "function": c.function.name if c.HasField("function") else "",
            "region_type": int(c.region_type),
            "region_id": int(c.region_id),
        })
    for cp in sys_msg.couplings:
        b.couplings.append({
            "source_system": cp.source_system,
            "target_system": cp.target_system,
            "dofs": list(cp.dofs),
            "forward": bool(cp.forward),
            "reverse": bool(cp.reverse),
            "enabled": bool(cp.enabled),
        })
    if sys_msg.HasField("physical_constants"):
        b.physical_constants = SystemBrief._record64_keys(sys_msg.physical_constants)

    # -- references: geometry censuses -------------------------------------- #
    b.referenced_files = list(sys_msg.referenced_files)
    for ref in sys_msg.referenced_files:
        path = ref if os.path.isabs(ref) else os.path.join(base, ref)
        if ref.lower().endswith(".xcg") or not os.path.splitext(ref)[1]:
            b.geometry.append(census_geometry(path, length_units))
    return b


def length_unit_name(enum: int | None) -> str:
    """Enum 0-7 -> unit name; None -> the SI default, meters."""
    if enum is None:
        return LENGTH_UNIT_NAMES[SI_LENGTH_UNITS]
    return LENGTH_UNIT_NAMES[enum]
