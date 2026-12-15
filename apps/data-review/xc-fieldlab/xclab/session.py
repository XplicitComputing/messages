"""
xclab.session -- discover an xcompute project tree: systems, series, frames.

A saved xcompute-client session is a directory tree, not a single file:

    <Project>/
      <Project>.xcs            Messages::System   (concept.proto)
      <Project>.json           sidecar mirror of System.meta (human/JSON readers)
      _system_data/<iter>/     the series named by System.meta.series
      <Sub-system>/...         recursive, same shape at every level

Ground truth observed in real client output (Demo4a, 19 systems):
  * ``System.meta.series`` names the data-series directory ("_system_data");
    geometry frames live beside it under "_geometry_data/<iter>/".
  * frame directories are integer-named (iteration index), so a series is an
    ordered list of frames rather than a single snapshot;
  * field files are named by property-key and may contain '|' separators,
    e.g. ``Area|Normal.xco`` -- never split on '|' when resolving paths;
  * dot-prefixed siblings (``.Foo.xcs``, ``.wed_sep_..._2026.json``) are
    auto-save snapshots taken under an earlier project name; they duplicate
    the same uids and are skipped unless explicitly requested.

Discovery is read-only and lazy: only *.xcs headers are parsed to build the
tree; field payloads are opened on demand by the caller.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field as dc_field

import concept_pb2  # generated XC-Messages binding (see bindings/python)

from .units import length_unit_name, meters_per_length_unit

SERIES_DEFAULT = "_system_data"
GEOMETRY_SERIES = "_geometry_data"
_FRAME_DIR = re.compile(r"^\d+$")          # iteration index directories
_SNAPSHOT = re.compile(r"^\.")             # dot-prefixed auto-save siblings


class SessionError(ValueError):
    """A directory could not be interpreted as an xcompute project tree."""


# --------------------------------------------------------------------------- #
#  one system in the tree                                                     #
# --------------------------------------------------------------------------- #

@dataclass
class SystemNode:
    """A single saved system: its message header plus where its data lives."""

    name: str
    path: str                                   # directory holding this system
    uid: int = 0
    series: str = SERIES_DEFAULT                # meta.series, e.g. "_system_data"
    iteration: int = 0                          # meta.iteration at save time
    length_units: int = 0                       # enum 0-8 (m cm mm um km in ft yd mi)
    global_transform: list[float] = dc_field(default_factory=list)   # double16, row-major
    bounds_min: list[float] = dc_field(default_factory=list)         # SI meters (meta.bounds)
    bounds_max: list[float] = dc_field(default_factory=list)
    children: list[str] = dc_field(default_factory=list)             # sub-system names
    referenced_files: list[str] = dc_field(default_factory=list)     # *.xcg, *.stl, ...
    notes: list[str] = dc_field(default_factory=list)                # dimensional audit

    @property
    def m_per_unit(self) -> float:
        """[m per local length unit] for coordinates stored in this system."""
        return meters_per_length_unit(self.length_units)

    def series_dir(self, kind: str | None = None) -> str:
        """Absolute path of a data-series directory (system or geometry)."""
        return os.path.join(self.path, kind or self.series)

    def frames(self, kind: str | None = None) -> list[int]:
        """Iteration indices present on disk, ascending."""
        root = self.series_dir(kind)
        if not os.path.isdir(root):
            return []
        iters = [int(d) for d in os.listdir(root)
                 if _FRAME_DIR.match(d) and os.path.isdir(os.path.join(root, d))]
        return sorted(iters)

    def frame_fields(self, iteration: int, kind: str | None = None) -> list[str]:
        """Property-keys stored in one frame (file stem; '|' is significant)."""
        d = os.path.join(self.series_dir(kind), str(iteration))
        if not os.path.isdir(d):
            return []
        return sorted(os.path.splitext(f)[0] for f in os.listdir(d) if f.endswith(".xco"))

    def field_path(self, prop_key: str, iteration: int, kind: str | None = None) -> str:
        """Path to one *.xco; the property-key is used verbatim (may contain '|')."""
        return os.path.join(self.series_dir(kind), str(iteration), f"{prop_key}.xco")


# --------------------------------------------------------------------------- #
#  header parsing                                                             #
# --------------------------------------------------------------------------- #

def load_system(path: str) -> SystemNode:
    """Parse one *.xcs into a SystemNode, auditing its length-unit story.

    The .xcs message is authoritative; the sibling .json is only a mirror and
    is consulted solely when the binary header is absent or unreadable.
    """
    if not os.path.isfile(path):
        raise SessionError(f"no such system file: {path}")

    sys_msg = concept_pb2.System()
    try:
        with open(path, "rb") as fin:
            sys_msg.ParseFromString(fin.read())
    except Exception as exc:                                  # noqa: BLE001
        raise SessionError(f"{path}: cannot parse System message ({exc})") from exc

    meta = sys_msg.meta
    node = SystemNode(
        name=meta.name or os.path.splitext(os.path.basename(path))[0],
        path=os.path.dirname(os.path.abspath(path)),
        uid=int(meta.uid),
        series=meta.series or SERIES_DEFAULT,
        iteration=int(meta.iteration),
        length_units=int(meta.length_units),
        global_transform=[float(x) for x in meta.global_transform],
        bounds_min=[float(x) for x in meta.bounds.min],
        bounds_max=[float(x) for x in meta.bounds.max],
        children=list(sys_msg.children),
        referenced_files=list(sys_msg.referenced_files),
    )
    _audit_length_units(node, sys_msg)
    return node


def _audit_length_units(node: SystemNode, sys_msg) -> None:
    """Cross-check the declared length-unit enum against the global transform.

    Local geometry stays in the file's units while all derived quantities are
    reported in SI; a declaration that contradicts its own transform would
    silently scale every result, so it is surfaced as a note rather than an
    error (the caller decides whether to override with --length-units).
    """
    declared = node.m_per_unit                                   # [m/unit]
    diag = _transform_scale(node.global_transform)               # [m/unit], if present
    if diag is not None and abs(diag - declared) > 1e-12 * max(declared, 1.0):
        node.notes.append(
            f"length-unit ambiguity: meta.length_units={node.length_units} "
            f"({length_unit_name(node.length_units)}, {declared:g} m/unit) but "
            f"global_transform scales by {diag:g}; pass --length-units to decide")


def _transform_scale(mat: list[float]) -> float | None:
    """Uniform scale of a row-major double16 matrix, else None if not uniform."""
    if len(mat) != 16:
        return None
    scales = [mat[i * 4 + i] for i in range(3)]                  # diagonal entries
    if any(abs(s) <= 0.0 for s in scales):
        return None
    first = abs(scales[0])
    return first if all(abs(abs(s) - first) <= 1e-12 * first for s in scales) else None


# --------------------------------------------------------------------------- #
#  tree discovery                                                             #
# --------------------------------------------------------------------------- #

@dataclass
class Session:
    """A discovered project tree: root system plus every sub-system by name."""

    root: SystemNode
    nodes: dict[str, SystemNode] = dc_field(default_factory=dict)
    skipped_snapshots: list[str] = dc_field(default_factory=list)

    def get(self, name: str) -> SystemNode | None:
        return self.nodes.get(name)

    def walk(self) -> list[SystemNode]:
        """Root first, then sub-systems in discovery order."""
        return [self.root] + [n for k, n in self.nodes.items() if k != self.root.name]

    def with_frames(self, kind: str | None = None) -> list[tuple[SystemNode, list[int]]]:
        """Systems that actually hold data frames, paired with their indices."""
        out = []
        for node in self.walk():
            iters = node.frames(kind)
            if iters:
                out.append((node, iters))
        return out


def discover(root_dir: str, include_snapshots: bool = False) -> Session:
    """Walk a project directory and build the system tree.

    A directory is a system when it holds ``<dirname>.xcs``; recursion follows
    both ``System.children`` (persistent names) and any sibling directories
    that themselves look like systems, so trees written by older clients --
    which may omit children -- are still discovered completely.
    """
    root_dir = os.path.abspath(root_dir)
    if not os.path.isdir(root_dir):
        raise SessionError(f"no such project directory: {root_dir}")

    session = Session(root=_load_root(root_dir, include_snapshots))
    _collect(session, session.root.path, include_snapshots, depth=0)
    return session


def _load_root(root_dir: str, include_snapshots: bool) -> SystemNode:
    """Load the project's own header, preferring the non-snapshot name."""
    stem = os.path.basename(root_dir)
    primary = os.path.join(root_dir, f"{stem}.xcs")
    if os.path.isfile(primary):
        return load_system(primary)
    candidates = [f for f in sorted(os.listdir(root_dir))
                  if f.endswith(".xcs") and (include_snapshots or not _SNAPSHOT.match(f))]
    if not candidates:
        raise SessionError(f"{root_dir}: no *.xcs system header found")
    return load_system(os.path.join(root_dir, candidates[0]))


def _collect(session: Session, directory: str, include_snapshots: bool, depth: int) -> None:
    """Recurse one level, registering every child system found."""
    if depth > 32:                                          # pathological trees only
        return
    try:
        entries = sorted(os.listdir(directory))
    except OSError as exc:
        raise SessionError(f"{directory}: {exc}") from exc

    for entry in entries:
        path = os.path.join(directory, entry)
        if not os.path.isdir(path):
            continue
        if _SNAPSHOT.match(entry) and not include_snapshots:
            session.skipped_snapshots.append(path)
            continue
        child_xcs = os.path.join(path, f"{entry}.xcs")
        if not os.path.isfile(child_xcs):
            _collect(session, path, include_snapshots, depth + 1)   # pass-through level
            continue
        node = load_system(child_xcs)
        session.nodes[node.name] = node
        _collect(session, path, include_snapshots, depth + 1)


def read_sidecar(path: str) -> dict:
    """Read a system's JSON mirror (optional convenience for non-Python tools)."""
    js = os.path.splitext(path)[0] + ".json"
    if not os.path.isfile(js):
        return {}
    with open(js, "r", encoding="utf-8") as fin:
        try:
            return json.load(fin)
        except json.JSONDecodeError:
            return {}


# --------------------------------------------------------------------------- #
#  length-unit evidence: which declaration do we believe, and why?            #
#                                                                             #
#  Real client output splits the truth across two files:                      #
#    * <System>.xcs  -> meta.length_units (the session's declared local unit) #
#                       corroborated by global_transform (local -> SI scale)  #
#    * <mesh>.xcg    -> mesh_control/grid_control.length_units, which the     #
#                       client frequently leaves at the proto3 default of 0   #
#                       (= meters) even though the geometry is millimetres.   #
#                                                                             #
#  Trusting either alone silently scales every derived quantity (areas by     #
#  1e6, volumes and gradients by 1e3), so we collect evidence from all        #
#  sources, prefer the one an independent witness corroborates, and always    #
#  record what was believed and why.                                          #
# --------------------------------------------------------------------------- #

@dataclass
class UnitEvidence:
    """One length-unit declaration found in (or passed for) a data file."""

    source: str          # "argument" | "system:<name>" | "mesh_control" | ...
    enum: int            # 0-8 index into LENGTH_UNIT_NAMES
    m_per_unit: float    # [m per local unit]
    corroborated: bool   # an independent witness agrees (e.g. global_transform)
    note: str = ""

    @property
    def score(self) -> int:
        """Corroborated declarations outrank bare ones; explicit beats inferred."""
        return (2 if self.corroborated else 0) + (1 if self.source != "default_SI" else 0)


def find_owning_system(path: str) -> SystemNode | None:
    """Nearest enclosing system header for a file or directory, else None.

    Walks upward looking for ``<dirname>.xcs`` -- the convention every saved
    xcompute session follows -- so a field buried in
    ``Block/_system_data/3/`` resolves to ``Block.xcs``.
    """
    d = os.path.abspath(path)
    if os.path.isfile(d):
        d = os.path.dirname(d)
    for _ in range(64):                                   # bounded: filesystem depth
        xcs = os.path.join(d, f"{os.path.basename(d)}.xcs")
        if os.path.isfile(xcs):
            try:
                return load_system(xcs)
            except SessionError:
                return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent
    return None


def _transform_witness(node: SystemNode) -> float | None:
    """Scale implied by global_transform, when it is a uniform scaling."""
    return _transform_scale(node.global_transform)


def length_unit_evidence(mesh_path: str | None = None,
                         system: SystemNode | None = None,
                         override: int | None = None) -> list[UnitEvidence]:
    """Gather every length-unit declaration bearing on one geometry file.

    Returns evidence in decreasing order of trust; ``resolve_length_units``
    picks the winner. An empty list means "nothing declared" (SI by default).
    """
    out: list[UnitEvidence] = []

    if override is not None:
        out.append(UnitEvidence("argument", int(override), meters_per_length_unit(int(override)),
                                corroborated=True, note="explicit --length-units"))

    node = system or (find_owning_system(mesh_path) if mesh_path else None)
    if node is not None and node.length_units:
        witness = _transform_witness(node)               # [m/unit] implied by transform
        agrees = witness is not None and abs(witness - node.m_per_unit) <= 1e-12 * node.m_per_unit
        out.append(UnitEvidence(
            f"system:{node.name}", node.length_units, node.m_per_unit, corroborated=agrees,
            note=("global_transform agrees" if agrees else
                  ("no global_transform witness" if witness is None else
                   f"global_transform implies {witness:g} m/unit"))))

    if mesh_path and os.path.isfile(mesh_path):
        import spatial_pb2                               # generated XC-Messages binding
        topo = spatial_pb2.Topology()
        with open(mesh_path, "rb") as fin:
            topo.ParseFromString(fin.read())
        for field in ("mesh_control", "grid_control"):
            if topo.HasField(field):
                enum = int(getattr(topo, field).length_units)
                if enum:                                 # 0 == unset in proto3
                    out.append(UnitEvidence(field, enum, meters_per_length_unit(enum),
                                            corroborated=False, note="topology control block"))

    return out


def resolve_length_units(mesh_path: str | None = None,
                         system: SystemNode | None = None,
                         override: int | None = None) -> UnitEvidence:
    """Choose the length-unit declaration to believe, with provenance.

    Precedence: explicit argument > corroborated declaration > any declared
    value > SI meters (flagged as an assumption). Ties break on that order, so
    the result is deterministic regardless of discovery order.
    """
    evidence = length_unit_evidence(mesh_path, system, override)
    if not evidence:
        return UnitEvidence("default_SI", 0, 1.0, corroborated=False,
                            note="no declaration found; assuming SI meters")

    best = max(evidence, key=lambda e: (e.score, -evidence.index(e)))
    conflicts = [e for e in evidence if e.enum != best.enum]
    if conflicts:
        others = ", ".join(f"{e.source}={length_unit_name(e.enum)}" for e in conflicts)
        best.note = (best.note + "; " if best.note else "") + f"conflicts with {others}"
    return best
