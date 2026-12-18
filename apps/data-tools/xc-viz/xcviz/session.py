"""
xcviz.session -- open an XC-Messages visual session from disk.

Two entry points, mirroring the two XCOMPUTE data layouts:

  system mode   one *.xcs (Messages::System) setup file; geometry is resolved
                from system.referenced_files / meta.directory / siblings, and
                iteration data lives in  <base>/_system_data/<iteration>/*.xco

  geometry mode one *.xcg (Messages::Topology) loaded directly; iteration data
                lives in  <base>/_geometry_data/<iteration>/*.xco

An "iteration" is any numerically-named subdirectory of the data root, sorted
by its integer value. Each iteration directory may hold several *.xco files;
fields are grouped by their Vector64 name into per-iteration series so the
GUI can seek through time while keeping one consistent field selection.

Spatial-physical consistency: node coordinates stay in the file's local
length units on the Mesh; everything derived for display (surface geometry,
axis extents) is converted to SI meters via mesh.nodes_si / m_per_unit.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field as dc_field

import numpy as np

import vector_pb2  # generated XC-Messages binding (see bindings/python)

from .fields import Field, load_field
from .mesh import Mesh, load_topology
from .units import Unit, parse_units

SYSTEM_DATA_DIR = "_system_data"      # iteration root for system mode
GEOMETRY_DATA_DIR = "_geometry_data"  # iteration root for geometry mode

_ITER_RE = re.compile(r"^\d+$")      # iteration directories are plain integers


class SessionError(ValueError):
    """A session could not be opened from the given files."""


@dataclass
class Note:
    """A non-fatal observation recorded while opening a session."""
    level: str            # "info" | "warn"
    text: str


@dataclass
class FieldSeries:
    """One named field observed across iterations.

    name     : Vector64.name (falls back to the file stem)
    units    : unit string literal carried by the schema ("" if unset)
    frames   : {iteration -> Field}, only iterations where the file existed
               and matched the mesh node count
    """
    name: str
    units: str = ""
    components: int = 1
    frames: dict[int, Field] = dc_field(default_factory=dict)

    @property
    def iterations(self) -> list[int]:
        return sorted(self.frames)


class Session:
    """An opened visual session: one mesh plus any number of field series."""

    def __init__(self):
        self.mode: str = "geometry"          # "system" | "geometry"
        self.source_path: str = ""           # the .xcs or .xcg that was opened
        self.system = None                   # concept_pb2.System, system mode only
        self.mesh: Mesh | None = None
        self.iterations: list[int] = []      # sorted iteration numbers found
        self.series: dict[str, FieldSeries] = {}
        self.notes: list[Note] = []

    # -- convenience ------------------------------------------------------- #

    @property
    def has_fields(self) -> bool:
        return any(s.frames for s in self.series.values())

    def field_names(self) -> list[str]:
        return sorted(self.series)

    def frame(self, name: str, iteration: int) -> Field | None:
        s = self.series.get(name)
        return s.frames.get(iteration) if s else None

    def system_summary(self) -> dict | None:
        """Parsed Messages::System metadata for the System info view.

        Pulls meta identity, referenced geometry, models/algorithms and the
        physical constants (Record64 -> Vector64 literals with unit strings).
        Returns None for geometry-only sessions.
        """
        if self.system is None:
            return None
        m = self.system.meta
        info = {
            "name": m.name,
            "owner": m.owner,
            "comments": m.comments,
            "referenced_files": list(self.system.referenced_files),
            "notes": list(self.system.notes),
            "models": [{"name": mo.name, "dofs": list(mo.dofs),
                        "algorithms": list(mo.algorithms)}
                       for mo in self.system.models],
            "physical_constants": [
                {"name": v.name, "units": v.units, "values": list(v.values)}
                for v in self.system.physical_constants.data],
        }
        return info

    def summary(self) -> dict:
        return {
            "mode": self.mode,
            "source": self.source_path,
            "mesh": self.mesh.summary() if self.mesh else None,
            "iterations": list(self.iterations),
            "fields": {n: s.iterations for n, s in sorted(self.series.items())},
            "notes": [f"[{x.level}] {x.text}" for x in self.notes],
        }


# --------------------------------------------------------------------------- #
#  discovery helpers                                                          #
# --------------------------------------------------------------------------- #

def _find_iterations(root: str) -> list[int]:
    """Numerically-named subdirectories of root, sorted by integer value."""
    if not os.path.isdir(root):
        return []
    iters = [int(n) for n in os.listdir(root)
             if _ITER_RE.match(n) and os.path.isdir(os.path.join(root, n))]
    return sorted(iters)


def _resolve_geometry_from_system(system, base_dir: str) -> str | None:
    """Locate the *.xcg a system refers to (concept.proto: referenced_files)."""
    candidates: list[str] = []

    for ref in system.referenced_files:
        if ref.lower().endswith(".xcg"):
            candidates.append(ref)

    search_dirs = [base_dir]
    d = str(system.meta.directory or "").strip()
    if d and os.path.isdir(d):
        search_dirs.insert(0, d)

    for name in candidates:
        p = name if os.path.isabs(name) else None
        if p is None:
            for sd in search_dirs:
                cand = os.path.join(sd, name)
                if os.path.isfile(cand):
                    p = cand
                    break
        if p and os.path.isfile(p):
            return p

    # fall back: a lone *.xcg beside the system file
    siblings = sorted(f for f in os.listdir(base_dir) if f.lower().endswith(".xcg"))
    if len(siblings) == 1:
        return os.path.join(base_dir, siblings[0])
    return None


def _read_varint(buf: bytes, i: int) -> tuple[int, int]:
    val = shift = 0
    while True:
        b = buf[i]
        i += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, i
        shift += 7


def _packed_values_bytes(raw: bytes) -> int | None:
    """Raw byte length of the packed 'values' field (tag 10, wire type 2)."""
    i = 0
    while i < len(raw):
        tag, i = _read_varint(raw, i)
        field, wire = tag >> 3, tag & 7
        if wire == 2:
            ln, i = _read_varint(raw, i)
            if field == 10:
                return ln
            i += ln
        elif wire == 0:
            _, i = _read_varint(raw, i)
        elif wire == 5:
            i += 4
        elif wire == 1:
            i += 8
        else:
            return None
    return None


def _looks_fp32(v64, raw: bytes) -> bool:
    """Sniff FP32 vs FP64 packed values deterministically.

    The packed payload occupies 8N bytes (Vector64) or 4N (Vector32). With the
    size_hint [n, c] pair -- written by the schema's own writers -- N is known,
    so comparing the wire length of field 10 against 4N vs 8N decides it.
    Without a hint there is no reliable discriminator and Vector64 wins.
    """
    hint = list(v64.size_hint)
    if len(hint) != 2 or hint[0] * hint[1] <= 0:
        return False
    ln = _packed_values_bytes(raw)
    return ln is not None and ln == 4 * (hint[0] * hint[1])


def _load_xco(path: str, mesh: Mesh | None) -> Field | None:
    """Load one *.xco; prefer Vector64, fall back to Vector32 (client-side)."""
    with open(path, "rb") as fin:
        raw = fin.read()
    v64 = vector_pb2.Vector64()
    try:
        v64.ParseFromString(raw)
        fp32 = _looks_fp32(v64, raw)
    except Exception:
        fp32 = True      # not a valid Vector64 stream: try the client-side type
    if not fp32:
        try:
            return load_field(path, mesh=mesh)
        except Exception:
            pass
    v32 = vector_pb2.Vector32()
    v32.ParseFromString(raw)
    if not len(v32.values):
        return None
    f = Field()
    f.name = v32.name or os.path.splitext(os.path.basename(path))[0]
    f.components = int(v32.components) if v32.components else 1
    try:
        f.units = parse_units(v32.units) if v32.units else Unit()
    except Exception:
        f.units = Unit()
    flat = np.asarray(v32.values, dtype=np.float64)
    n = flat.size // f.components
    f.values = flat.reshape(n, f.components)
    f.layout = "interleaved"
    return f


def _scan_iteration_dir(path: str, mesh: Mesh | None, session: Session,
                        iteration: int) -> None:
    """Load every *.xco in one iteration directory into the session series."""
    for fname in sorted(os.listdir(path)):
        if not fname.lower().endswith(".xco"):
            continue
        fpath = os.path.join(path, fname)
        try:
            f = _load_xco(fpath, mesh)
        except Exception as exc:
            session.notes.append(Note("warn", f"iteration {iteration}: {fname}: {exc}"))
            continue
        if f is None:
            session.notes.append(Note("warn", f"iteration {iteration}: {fname}: no values"))
            continue
        if mesh is not None and f.n_nodes != mesh.n_nodes:
            session.notes.append(Note(
                "warn",
                f"iteration {iteration}: {fname} has {f.n_nodes} nodes but the mesh "
                f"has {mesh.n_nodes}; skipped"))
            continue
        s = session.series.setdefault(f.name, FieldSeries(name=f.name))
        if not s.units and f.units.to_string():
            s.units = f.units.to_string()
            s.components = f.components
        s.frames[iteration] = f


# --------------------------------------------------------------------------- #
#  public entry points                                                        #
# --------------------------------------------------------------------------- #

def open_session(system_path: str | None = None,
                 geometry_path: str | None = None,
                 length_units: int | None = None) -> Session:
    """Open a session from exactly one of *.xcs or *.xcg.

    length_units : optional explicit enum override for the geometry (see
                   xcviz.mesh.load_topology for the resolution order).
    """
    if bool(system_path) == bool(geometry_path):
        raise SessionError("provide exactly one of system_path (.xcs) or geometry_path (.xcg)")

    session = Session()

    if system_path:
        session.mode = "system"
        session.source_path = os.path.abspath(system_path)
        import concept_pb2
        with open(system_path, "rb") as fin:
            sysmsg = concept_pb2.System()
            sysmsg.ParseFromString(fin.read())
        session.system = sysmsg

        base = os.path.dirname(session.source_path) or "."
        geom_path = _resolve_geometry_from_system(sysmsg, base)
        if geom_path is None:
            raise SessionError(
                f"{system_path}: no *.xcg geometry found (checked referenced_files, "
                f"meta.directory, and sibling files)")
        session.mesh = load_topology(geom_path, length_units=length_units)

        data_root = os.path.join(base, SYSTEM_DATA_DIR)
    else:
        session.mode = "geometry"
        session.source_path = os.path.abspath(geometry_path)
        base = os.path.dirname(session.source_path) or "."
        session.mesh = load_topology(geometry_path, length_units=length_units)
        data_root = os.path.join(base, GEOMETRY_DATA_DIR)

    # -- iterations and their fields ---------------------------------------- #
    session.iterations = _find_iterations(data_root)
    if not session.iterations:
        session.notes.append(Note(
            "info", f"no iteration directories under {data_root}; geometry only"))
    for it in session.iterations:
        _scan_iteration_dir(os.path.join(data_root, str(it)),
                            session.mesh, session, it)

    if session.mesh is not None:
        for note_text in session.mesh.notes:
            session.notes.append(Note("info", f"mesh: {note_text}"))
    return session
