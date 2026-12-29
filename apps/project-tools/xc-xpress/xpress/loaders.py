"""Schema-only loading of .xcs / .xcg / .xco files.

The protobuf bindings are the only reader. A Vector32 fallback is justified
only by a protobuf parse failure of the Vector64 stream — never by an
app-level problem such as bad units or a shape mismatch (HANDOFF Issue B).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

from google.protobuf import message as _pb_message

_HERE = Path(__file__).resolve().parent.parent
if str(_HERE / "bindings" / "python") not in sys.path:
    sys.path.insert(0, str(_HERE / "bindings" / "python"))

import concept_pb2  # noqa: E402
import spatial_pb2  # noqa: E402
import vector_pb2   # noqa: E402


class LoadError(ValueError):
    """A file could not be parsed as its declared schema message."""


def load_system(path: Path) -> concept_pb2.System:
    msg = concept_pb2.System()
    try:
        msg.ParseFromString(Path(path).read_bytes())
    except _pb_message.DecodeError as exc:
        raise LoadError(f"{path}: not a Messages::System stream ({exc})") from exc
    return msg


def load_topology(path: Path) -> spatial_pb2.Topology:
    msg = spatial_pb2.Topology()
    try:
        msg.ParseFromString(Path(path).read_bytes())
    except _pb_message.DecodeError as exc:
        raise LoadError(f"{path}: not a Messages::Topology stream ({exc})") from exc
    return msg


@dataclass
class FieldRecord:
    """One decoded .xco field: header facts plus the flat value array."""
    path: Path
    kind: str                       # "Vector64" | "Vector32"
    name: str                      # serialized property key, e.g. "Area|Normal"
    components: int
    units: str                     # verbatim as stored
    comment: str = ""
    size_hint: list[int] = field(default_factory=list)
    values: list[float] = field(default_factory=list)

    @property
    def records(self) -> int:
        return len(self.values) // self.components if self.components else 0


def load_field(path: Path) -> FieldRecord:
    """Decode a .xco file. Vector64 first; Vector32 only on parse failure."""
    raw = Path(path).read_bytes()
    msg = vector_pb2.Vector64()
    try:
        msg.ParseFromString(raw)
        return FieldRecord(path=Path(path), kind="Vector64", name=msg.name,
                           components=int(msg.components) or 1, units=msg.units,
                           comment=msg.comment, size_hint=list(msg.size_hint),
                           values=[float(v) for v in msg.values])
    except _pb_message.DecodeError:
        pass
    msg32 = vector_pb2.Vector32()
    try:
        msg32.ParseFromString(raw)
    except _pb_message.DecodeError as exc:
        raise LoadError(f"{path}: parses as neither Vector64 nor Vector32 ({exc})") from exc
    return FieldRecord(path=Path(path), kind="Vector32", name=msg32.name,
                       components=int(msg32.components) or 1, units=msg32.units,
                       comment=msg32.comment, size_hint=list(msg32.size_hint),
                       values=[float(v) for v in msg32.values])
