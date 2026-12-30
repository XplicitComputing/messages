"""XC file-system model for xc-crosstalk: systems, JSON twins, topologies.

    <project>/<Name>.xcs        current System setup      (concept.proto, binary)
                /.<Name>.xcs     fallback: save() renames the old file aside
                <Name>.json       human-editable twin; load() prefers JSON
                <Name>.xcg        geometry (spatial.proto Topology), first non-reserved

Names beginning with '.' or '_' are skipped by the server itself; we mirror that rule.
Writes follow Data::save(): the current file is renamed aside as a fallback, then the new
file lands atomically (temp + os.replace). Both representations are re-serialized from the
modified message so the JSON twin and the binary never drift apart after an edit.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from google.protobuf import json_format

import concept_pb2
import spatial_pb2

RESERVED_PREFIXES = (".", "_")
FALLBACK_PREFIX = "."
SERIES_SYSTEM = "_system_data"
SERIES_GEOMETRY = "_geometry_data"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class XcSystem:
    directory: Path
    name: str
    message: object                       # concept_pb2.System (or None if unreadable)
    source_kind: str = ""                 # 'json' | 'binary' | 'fallback' | ''
    source_path: Path | None = None
    parent: "XcSystem | None" = None
    children: list["XcSystem"] = field(default_factory=list)
    topology: object = None               # spatial_pb2.Topology (or None)
    topology_path: Path | None = None

    @property
    def stem(self) -> str:
        return self.directory.name

    @property
    def couplings(self):
        return list(self.message.couplings) if self.message is not None else []


def _load_message(directory: Path, stem: str) -> tuple[object | None, str, Path | None]:
    """Prefer the human-editable JSON twin; fall back to binary .xcs."""
    json_path = directory / f"{stem}.json"
    if json_path.is_file():
        msg = concept_pb2.System()
        try:
            json_format.Parse(json_path.read_text(), msg, ignore_unknown_fields=True)
            return msg, "json", json_path
        except Exception:
            pass  # a broken twin must not hide the binary; fall through
    for cand, kind in ((directory / f"{stem}.xcs", "binary"),
                       (directory / f"{FALLBACK_PREFIX}{stem}.xcs", "fallback")):
        if cand.is_file():
            msg = concept_pb2.System()
            try:
                msg.ParseFromString(cand.read_bytes())
                return msg, kind, cand
            except Exception:
                continue
    return None, "", None


def _load_topology(directory: Path):
    for cand in sorted(directory.iterdir()):
        if cand.suffix == ".xcg" and not cand.name.startswith(RESERVED_PREFIXES) and cand.is_file():
            topo = spatial_pb2.Topology()
            try:
                topo.ParseFromString(cand.read_bytes())
                return topo, cand
            except Exception:
                return None, cand
    return None, None


def load_tree(root: Path) -> XcSystem:
    """Walk an XC project tree; children come from System.children (exact dir names)."""
    root = Path(root)

    def visit(directory: Path, parent: XcSystem | None) -> XcSystem:
        stem = directory.name
        msg, kind, src = _load_message(directory, stem)
        topo, topo_path = _load_topology(directory)
        node = XcSystem(
            directory=directory,
            name=(msg.meta.name or stem) if msg is not None else stem,
            message=msg, source_kind=kind, source_path=src,
            parent=parent, topology=topo, topology_path=topo_path,
        )
        for child_name in (list(msg.children) if msg is not None else []):
            child_dir = directory / child_name
            if child_dir.is_dir():
                node.children.append(visit(child_dir, node))
        return node

    return visit(root, None)


def iter_systems(tree: XcSystem):
    yield tree
    for child in tree.children:
        yield from iter_systems(child)


def find_system(tree: XcSystem, name: str) -> XcSystem | None:
    """Match by persistent meta.name first, then by directory stem."""
    for node in iter_systems(tree):
        if node.message is not None and node.message.meta.name == name:
            return node
    for node in iter_systems(tree):
        if node.stem == name or node.name == name:
            return node
    return None


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_system(node: XcSystem) -> list[Path]:
    """Persist node.message as both .xcs and .json twin; rename old files aside first.

    Returns the paths written. An existing fallback is never clobbered.
    """
    if node.message is None:
        raise ValueError(f"system '{node.name}' has no message to save")
    stem = node.stem
    for current, fallback in ((f"{stem}.xcs", f"{FALLBACK_PREFIX}{stem}.xcs"),
                              (f"{stem}.json", f"{FALLBACK_PREFIX}{stem}.json")):
        cur, fb = node.directory / current, node.directory / fallback
        if cur.is_file() and not fb.exists():
            os.replace(cur, fb)          # Data::save() semantics: old file aside
    xcs_path = node.directory / f"{stem}.xcs"
    json_path = node.directory / f"{stem}.json"
    _atomic_write(xcs_path, node.message.SerializeToString())
    _atomic_write(json_path, (json_format.MessageToJson(
        node.message, preserving_proto_field_name=True, indent=2) + "\n").encode())
    node.source_kind, node.source_path = "json", json_path
    return [xcs_path, json_path]
