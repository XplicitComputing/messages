"""xcl.identity -- what a system *is*, across sessions, files and edits.

Three facts from the schema drive everything here:

* `Meta.name` "persists between sessions" but is unique only within its parent
  directory, so no name alone identifies anything globally. The durable human
  key is therefore (directory, name).
* `Meta.uid` is a 64-bit hash of the hosting server's identity and location, a
  local system counter, and part of the local timestamp -- robust across an
  active computing session, but scoped to it. A uid is a *handle*, never a key:
  two systems in different sessions may share one, and one system may wear many.
* `System.children` holds uids while `concept.proto` keeps persistent
  relationships by name -- the schema itself says which view survives a restart.

On top of that, every artifact carries two digests. The byte digest answers "is
this the same file?"; the semantic digest answers "is this the same model?",
ignoring fields the schema marks session-scoped or non-persistent (uid, parent,
created/saved/modified, iteration, server-populated media, runtime command ids).
Drift analysis is only useful if it can tell those two questions apart.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import schema

# ---------------------------------------------------------------- volatility
# The schema annotates its own volatile fields; we read the annotations rather
# than hard-coding a list that silently rots when the protos change. Reading them
# takes care, because the prose runs both ways: "valid only within a given session"
# marks a field as ephemeral, while Meta.name's "persists between sessions" says
# exactly the opposite about the same word. Persistence wins any argument.
# Volatility is read from phrasing that scopes a field to a session -- "only valid
# within...", "just good for..." -- not from the bare word, which also appears in
# Meta.name's "persists between sessions". A comment claiming persistence *between*
# sessions vetoes; a cross-reference elsewhere on the line (Meta.children points at
# concept.proto for "persistent relationships") does not, because it describes
# another field rather than this one.
_SESSION_SCOPED = re.compile(
    r"\b(?:only|just)\b[^.;]*\bsession\b|\bwithin\b[^.;]*\bsession\b", re.I)
_PERSISTENT = re.compile(r"persist\w*\s+between\s+sessions?", re.I)

# Fields that are volatile by nature even where the proto carries no annotation.
# The uid family is listed here deliberately: its session scope is a *semantic*
# guarantee from the platform (a 64-bit hash of server identity and location, a
# local counter, and timestamp bits), so it stays excluded even if someone vendors
# a schema with the explanatory comments stripped out.
_EXTRA_VOLATILE = frozenset({
    "Meta.uid",                                        # session handle, never model content
    "Coupling.source_uid", "Coupling.target_uid",      # same handle, on coupling edges
    "Meta.created", "Meta.saved", "Meta.modified",     # wall clock, not model content
    "Meta.iteration",                                  # progress within a session
    "Meta.children",                                   # uid list; names carry the lineage
    "Meta.media",                                      # visuals populated by the server
    "Command.id", "Command.exec_count",                # runtime identifiers and counters
    "Command.progress", "Command.msg",                 # transient execution state
})


_MESSAGE_HEAD = re.compile(r"^\s*message\s+(\w+)")
# A field declaration is "type name = number"; the type decides whether this
# function may judge it at all. Scalars carry their own volatility, while a
# capitalised type names another message -- whose fields decide for themselves.
_FIELD_DECL = re.compile(r"^\s*(?:repeated\s+|optional\s+)?([\w.<>]+)\s+(\w+)\s*=\s*\d+")
_SCALAR_TYPES = frozenset({
    "double", "float", "int32", "int64", "uint32", "uint64", "sint32", "sint64",
    "fixed32", "fixed64", "sfixed32", "sfixed64", "bool", "string", "bytes"})


def _is_volatile_annotation(comment: str) -> bool:
    """Decide whether a proto comment marks its field as ephemeral.

    'valid only within a given session' qualifies; 'persists between sessions'
    does not, despite sharing the word that matters most here.
    """
    if _PERSISTENT.search(comment):
        return False                                  # persistence outranks everything else
    return bool(_SESSION_SCOPED.search(comment)) or "non-persistent" in comment.lower()


def annotated_volatile(proto_dir: str | Path | None = None) -> set[str]:
    """Collect 'Message.field' paths whose proto comment marks them session-scoped.

    Nesting is tracked with a brace stack so a field inside a nested message is
    still attributed to its own type, and the trailing `//` comment -- wherever it
    sits on the line, past any ';' or '[packed=true]' -- carries the annotation.

    Message-valued fields are never excluded here. System.meta's comment says some
    of its contents are non-persistent, but dropping the whole field would erase
    every name and unit from a digest; volatility is judged leaf by leaf instead,
    where each sub-field carries its own annotation.
    """
    root = Path(proto_dir) if proto_dir else (schema.APP_ROOT / "schema")
    found: set[str] = set()

    for proto in sorted(root.glob("*.proto")):
        stack: list[str] = []                         # enclosing messages, innermost last

        for line in proto.read_text(encoding="utf-8").splitlines():
            head = _MESSAGE_HEAD.match(line)
            if head:
                stack.append(head.group(1))           # its '{' may follow on the next line

            comment = line.split("//", 1)[1] if "//" in line else ""
            decl = _FIELD_DECL.match(line) if (stack and comment) else None
            is_leaf = bool(decl) and decl.group(1) in _SCALAR_TYPES   # not another message
            if is_leaf and _is_volatile_annotation(comment):
                found.add(f"{stack[-1]}.{decl.group(2)}")

            for _ in range(line.count("}")):          # each closer ends the innermost message
                if stack:
                    stack.pop()

    return found


def volatile_paths() -> frozenset[str]:
    """The full exclusion set: schema annotations plus the curated naturals above."""
    return frozenset(annotated_volatile() | _EXTRA_VOLATILE)


# ------------------------------------------------------------------ digests
_CHUNK = 1 << 20                                     # 1 MiB -- artifacts can be large


def file_digest(path: str | Path) -> str:
    """SHA-256 of the bytes on disk, streamed so size is not a constraint."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(_CHUNK), b""):
            h.update(block)
    return h.hexdigest()


_MAX_DEPTH = 64                                       # self-referential schemas stay bounded


def canonical_text(msg, prefix: str = "", exclude: frozenset[str] | None = None,
                   depth: int = 0) -> str:
    """Render a message as deterministic 'path=value' lines in schema order.

    Order is preserved deliberately: for field data and ordered algorithm lists
    the sequence *is* meaning, so reordering shows up as drift -- which is what an
    audit trail wants. Fields this protobuf version does not know about are left
    out here on purpose; the byte digest covers them, and saying so beats
    pretending a semantic hash sees everything.

    Two subtleties make or break this function. Exclusion keys are *type-local*
    ('Meta.uid', as written in the proto), never full paths -- comparing against
    an assembled path silently excludes nothing. And a singular message field is
    present only when HasField says so: an unset submessage reads back as a default
    instance that is still truthy, which would recurse forever through Script.before.
    """
    exclude = volatile_paths() if exclude is None else exclude
    out: list[str] = []

    if depth > _MAX_DEPTH:
        return f"{prefix}...=<depth-limit>\n"

    for fd in msg.DESCRIPTOR.fields:
        leaf = f"{fd.containing_type.name}.{fd.name}"  # exclusion keys are type-local
        if leaf in exclude:
            continue
        path = f"{prefix}{fd.name}"                   # emitted paths read like the schema

        if fd.is_repeated:
            for i, item in enumerate(getattr(msg, fd.name)):
                sub = f"{path}[{i}]"
                out.append(f"{sub}={_scalar(item)}" if not fd.message_type else
                           canonical_text(item, prefix=f"{sub}.", exclude=exclude,
                                          depth=depth + 1).rstrip())
        elif fd.type == 11:                            # singular message: presence decides
            if not msg.HasField(fd.name):
                continue
            body = canonical_text(getattr(msg, fd.name), prefix=f"{path}.",
                                  exclude=exclude, depth=depth + 1).rstrip()
            out.append(body or f"{path}=")
        else:
            val = getattr(msg, fd.name)
            if not val and not (fd.has_presence and msg.HasField(fd.name)):
                continue                               # proto3: unset means absent
            out.append(f"{path}={_scalar(val)}")

    return "\n".join(out) + ("\n" if out else "")


def _scalar(value) -> str:
    """Text form of a scalar, stable across protobuf versions and platforms."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)                            # round-trips exactly
    return str(value)


def semantic_digest(msg, exclude: frozenset[str] | None = None) -> str:
    """SHA-256 of the canonical text -- identity of the model, not of the file."""
    return hashlib.sha256(canonical_text(msg, exclude=exclude).encode("utf-8")).hexdigest()


# -------------------------------------------------------------------- keys
@dataclass(frozen=True)
class ArtifactKey:
    """Everything needed to recognise one artifact later: where, what, and both digests."""

    path: str
    kind: str                                         # message name (System, Topology, ...)
    size: int                                         # bytes
    byte_sha256: str                                  # file identity
    semantic_sha256: str                              # model identity
    ambiguous: bool = False                           # read via a fallback payload


def key_for(path: str | Path) -> ArtifactKey:
    """Digest one XC artifact on disk."""
    p = Path(path)
    loaded = schema.load(p)
    return ArtifactKey(
        path=str(p), kind=loaded.kind, size=p.stat().st_size,
        byte_sha256=file_digest(p), semantic_sha256=semantic_digest(loaded.msg),
        ambiguous=loaded.ambiguous)


@dataclass
class SystemIdentity:
    """The durable and session views of one system, side by side."""

    qualified_name: str                               # directory/name -- unique in practice
    name: str                                         # Meta.name (unique within parent only)
    uid: int | None = None                            # session handle; 0 means unset in proto3
    directory: str = ""                               # Meta.directory as the server recorded it
    series: str = ""
    owner: str = ""
    revision: dict = field(default_factory=dict)      # reflected from Meta.revision
    version: dict = field(default_factory=dict)       # reflected from Meta.version
    length_units: int | None = None                   # 0-8 enum; None when unset (not "metres")
    geometric_length_units: int | None = None
    properties: tuple = ()                            # PKs staged for the client -- the IP boundary
    children: tuple = ()                              # sub-system *names* (persistent lineage)
    couplings: tuple = ()                             # (source, target, sampling_mode, fwd, rev)

    @property
    def uid_hex(self) -> str:
        """Readable form of a session handle."""
        return f"0x{self.uid & 0xFFFFFFFFFFFFFFFF:016x}" if self.uid else "-"


def _reflect(msg, depth: int = 0) -> dict:
    """Set fields of a message as plain data -- adapts when the schema grows."""
    out = {}
    if depth > _MAX_DEPTH:
        return {"...": "<depth-limit>"}
    for fd in msg.DESCRIPTOR.fields:
        if fd.type == 11:                              # presence, not truthiness
            if msg.HasField(fd.name):
                out[fd.name] = _reflect(getattr(msg, fd.name), depth + 1)
            continue
        val = getattr(msg, fd.name)
        if not val and not (fd.has_presence and msg.HasField(fd.name)):
            continue
        out[fd.name] = [_scalar(v) for v in val] if fd.is_repeated else _scalar(val)
    return out


def system_identity(path: str | Path, loaded=None) -> SystemIdentity:
    """Build the identity record for a *.xcs file."""
    p = Path(path)
    loaded = loaded or schema.load(p)
    sysmsg = loaded.msg
    meta = sysmsg.meta

    name = meta.name or p.stem                        # an unnamed system is still findable by file
    directory = meta.directory or str(p.parent)
    ident = SystemIdentity(
        qualified_name=f"{directory.rstrip('/')}/{name}",
        name=name,
        uid=meta.uid or None,                         # proto3 zero == absent
        directory=meta.directory,
        series=meta.series, owner=meta.owner,
        revision=_reflect(meta.revision) if meta.HasField("revision") else {},
        version=_reflect(meta.version) if meta.HasField("version") else {},
        length_units=meta.length_units or None,       # 0 is a real unit (m); unset stays None
        geometric_length_units=meta.geometric_length_units or None,
        properties=tuple(sysmsg.meta.properties),
        children=tuple(sysmsg.children),              # names, per concept.proto -- persistent
        couplings=tuple(
            (c.source_system, c.target_system, c.sampling_mode, bool(c.forward), bool(c.reverse))
            for c in sysmsg.couplings),
    )
    return ident


# ------------------------------------------------------- session uid registry
class UidRegistry:
    """Tracks the name <-> uid bindings observed in one computing session.

    A uid is only meaningful while its session lives, so the registry's job is to
    notice when that assumption breaks -- the same handle worn by two names means
    something upstream reused a counter or collided on the server hash, and any
    report built on it should say so rather than guess.
    """

    def __init__(self) -> None:
        self._names_by_uid: dict[int, set[str]] = {}
        self._uid_by_name: dict[str, int] = {}

    def observe(self, uid: int | None, qualified_name: str) -> None:
        if not uid:
            return                                    # unset uid is normal for a saved file
        self._names_by_uid.setdefault(uid, set()).add(qualified_name)
        self._uid_by_name[qualified_name] = uid       # latest handle wins

    def collisions(self) -> dict[int, tuple[str, ...]]:
        """Handles mapped to more than one name -- reported, never silently resolved."""
        return {uid: tuple(sorted(names)) for uid, names in self._names_by_uid.items()
                if len(names) > 1}

    def handle_for(self, qualified_name: str) -> int | None:
        return self._uid_by_name.get(qualified_name)

    def __len__(self) -> int:
        return len(self._names_by_uid)
