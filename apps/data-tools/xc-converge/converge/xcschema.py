"""XC file-system model: systems, iteration series, and the files each owns.

    <project>/<Name>.xcs        current System setup      (concept.proto)
                /.<Name>.xcs     fallback: save() renames the old file aside
                <Name>.json       human-editable twin; load() prefers JSON
                _system_data/<i>/     per-iteration: <Name>.xcs + one .xco per key
                _geometry_data/<i>/   per-iteration geometry fields, named by key

Data::save() writes dir + series + "/" + iteration + "/" + pk.name() + ".xco", and a
System's series is "_system_data".  Names beginning with '.' or '_' are skipped by the
server itself (System::load, importDirectory); we mirror that rule.

Heavy work stays with xcompute-server: this module only loads and saves XC files.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from .codes import Finding, Severity

FALLBACK_PREFIX = "."
RESERVED_PREFIXES = (".", "_")
SERIES_SYSTEM = "_system_data"
SERIES_GEOMETRY = "_geometry_data"


@dataclass
class SeriesState:
    index: int                                   # iteration number
    directory: Path
    xcs: Path | None = None
    xcs_is_fallback: bool = False
    topology: Path | None = None
    fields: list[Path] = field(default_factory=list)

    def data_dir(self) -> Path:
        return self.directory / SERIES_SYSTEM / str(self.index)

    def geometry_dir(self) -> Path:
        return self.directory / SERIES_GEOMETRY / str(self.index)


@dataclass
class XcSystem:
    path: Path
    name: str
    message: object
    parent: "XcSystem | None" = None
    children: list["XcSystem"] = field(default_factory=list)
    states: list[SeriesState] = field(default_factory=list)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _iterations(directory: Path, series: str) -> list[int]:
    base = directory / series
    if not base.is_dir():
        return []
    return [int(s.name) for s in sorted(base.iterdir()) if s.is_dir() and s.name.isdigit()]


def _state(directory: Path, stem: str, index: int) -> SeriesState:
    st = SeriesState(index=index, directory=directory)

    current = directory / f"{stem}.xcs"
    fallback = directory / f"{FALLBACK_PREFIX}{stem}.xcs"
    if current.exists():
        st.xcs = current
    elif fallback.exists():
        st.xcs, st.xcs_is_fallback = fallback, True          # -> finding E602

    snap = directory / SERIES_SYSTEM / str(index) / f"{stem}.xcs"
    if st.xcs is None and snap.exists():
        st.xcs = snap

    for cand in sorted(directory.iterdir()) if directory.is_dir() else []:
        if cand.suffix == ".xcg" and not cand.name.startswith(RESERVED_PREFIXES):
            st.topology = cand
            break

    for d in (st.data_dir(), st.geometry_dir()):
        if d.is_dir():
            st.fields.extend(sorted(p for p in d.glob("*.xco")
                                    if not p.name.startswith(RESERVED_PREFIXES)))
    return st


def load_tree(root: Path, loader) -> XcSystem:
    """Walk an XC project tree; loader(bytes) -> concept_pb2.System."""
    root = Path(root)

    def visit(directory: Path, parent):
        stem = directory.name
        state = _state(directory, stem, 0)
        msg = loader(state.xcs.read_bytes()) if state.xcs else None
        node = XcSystem(path=directory, name=(msg.meta.name or stem) if msg is not None else stem,
                        message=msg, parent=parent)

        for child_name in (list(msg.children) if msg is not None else []):
            child_dir = directory / child_name
            if child_dir.is_dir():
                node.children.append(visit(child_dir, node))

        for idx in _iterations(directory, SERIES_SYSTEM):
            extra = _state(directory, stem, idx)
            if extra.xcs is not None or extra.fields:
                node.states.append(extra)
        if state.xcs is not None or state.topology is not None or state.fields:
            node.states.insert(0, state)
        return node

    return visit(root, None)


def audit(tree: XcSystem) -> list[Finding]:
    out: list[Finding] = []
    for node in iter_systems(tree):
        if len(node.states) > 1:
            out.append(Finding("E603", Severity.INFO,
                               f"system '{node.name}' exposes {len(node.states)} iteration state(s)",
                               subject=str(node.path),
                               detail={"indices": [s.index for s in node.states]}))
        for st in node.states:
            if st.xcs_is_fallback:
                out.append(Finding("E602", Severity.WARNING,
                                   f"system '{node.name}' has no current .xcs; fallback state used",
                                   subject=str(st.xcs), detail={"iteration": st.index}))
        if not node.states:
            out.append(Finding("E601", Severity.INFO,
                               f"system '{node.name}' carries neither topology nor field data",
                               subject=str(node.path), detail={}))
    return out


def iter_systems(tree: XcSystem):
    yield tree
    for child in tree.children:
        yield from iter_systems(child)
