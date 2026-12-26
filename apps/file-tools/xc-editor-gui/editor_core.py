#!/usr/bin/env python3
"""
editor_core -- the schema-aware document model behind xc-editor-gui.

One model, many renderings: everything an XC-Messages editor must know lives
here -- the type registry, the navigation cursor, field coercion,
file-reference intelligence, and the dependency scan -- while nothing about
pixels or sockets does. The Tkinter original kept this logic inside its widget
class; the browser rewrite lifts it out so editor_server.py can expose it as
JSON commands (and any future front-end could share it unchanged).

The generated bindings (*_pb2 modules, importable from the working directory
or PYTHONPATH) *are* the schema knowledge: every Messages.* type in the
registry becomes editable without touching this module.
"""

import mimetypes
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterator, List, Optional, Tuple
from urllib.parse import urlparse

# The protobuf runtime is a hard dependency; the entry point checks for it
# first so command-line users get guidance instead of a traceback.
from google.protobuf import json_format

# -----------------------------------------------------------------------------
# Protobuf descriptor constants (wire types; identical to the .proto schema).
# -----------------------------------------------------------------------------

TYPE_DOUBLE = 1
TYPE_FLOAT = 2
TYPE_INT64 = 3
TYPE_UINT64 = 4
TYPE_INT32 = 5
TYPE_FIXED64 = 6
TYPE_FIXED32 = 7
TYPE_BOOL = 8
TYPE_STRING = 9
TYPE_GROUP = 10
TYPE_MESSAGE = 11
TYPE_BYTES = 12
TYPE_UINT32 = 13
TYPE_SFIXED32 = 14
TYPE_SFIXED64 = 15
TYPE_SINT32 = 16
TYPE_SINT64 = 17

LABEL_REPEATED = 3


def field_is_repeated(field) -> bool:
    """
    Compatibility check for repeated fields that works on both modern protobuf
    runtimes (FieldDescriptor.is_repeated) and older ones (field.label).
    """
    if hasattr(field, "is_repeated"):
        return bool(field.is_repeated)
    return field.label == LABEL_REPEATED


INT_TYPES = {
    TYPE_INT32,
    TYPE_UINT32,
    TYPE_INT64,
    TYPE_UINT64,
    TYPE_SINT32,
    TYPE_SINT64,
    TYPE_SFIXED32,
    TYPE_SFIXED64,
    TYPE_FIXED32,
    TYPE_FIXED64,
}

UINT_TYPES = {TYPE_UINT32, TYPE_UINT64}

NUMERIC_TYPES = INT_TYPES | {TYPE_FLOAT, TYPE_DOUBLE}

# String fields whose values are treated as file/system references.
FILE_LIKE_FIELDS = {
    "file",
    "path",
    "filename",
    "directory",
    "url",
    "referenced_files",
    "resource_name",
    "symbol",
    "source_file",
}

# Repeated scalar lists above this length switch to a bulk summary view so
# huge field arrays stay usable (same threshold as the Tkinter original).
REPEATED_UI_LIMIT = 5000

# Extensions that name a root message type unambiguously on open/save.
EXTENSION_TYPE_MAP = {
    ".xco": "Vector64",
    ".xcg": "Topology",
    ".xcs": "System",
    ".xcm": "Meta",
}

# Suffixes whose files are parseable XC-Messages documents.
XC_SUFFIXES = {".xco", ".xcg", ".xcs", ".xcm", ".pb", ".json"}

BINARY_SUFFIXES = {".xco", ".xcg", ".xcs", ".xcm", ".pb", ".bin", ".dat", ".raw"}


# -----------------------------------------------------------------------------
# Navigation cursor.
# -----------------------------------------------------------------------------

@dataclass
class Step:
    """One navigation step into a repeated or non-repeated message field."""

    field: object
    index: Optional[int] = None


# -----------------------------------------------------------------------------
# Type registry: the schema is discovered, never hand-maintained.
# -----------------------------------------------------------------------------

def build_type_registry() -> dict:
    """
    Build an ordered dictionary of message class names to protobuf classes by
    scanning the generated bindings for Messages.* descriptor classes. New
    schema messages become editable the moment the bindings are rebuilt.
    """
    import vector_pb2
    import spatial_pb2
    import concept_pb2
    import meta_pb2

    modules = [vector_pb2, spatial_pb2, concept_pb2, meta_pb2]

    # Preferred display order: the types a user reaches for first.
    preferred = [
        "System",
        "Topology",
        "Meta",
        "Vector64",
        "Vector32",
        "Record64",
        "File",
        "Variables",
        "Script",
        "Model",
        "Function",
        "Command",
        "Coupling",
        "Zone",
        "GridControl",
        "MeshControl",
        "TreeControl",
        "Visual",
        "Representation",
        "GraphicsControl",
        "CameraControl",
        "SparseMatrix",
        "Elements",
        "UIndices",
        "Rule",
        "Extrema",
        "Revision",
        "Shape",
        "DirentNode",
        "SliceControl",
    ]

    found = {}
    for mod in modules:
        for name, obj in vars(mod).items():
            if name.startswith("_"):
                continue
            if not isinstance(obj, type):
                continue
            if not hasattr(obj, "DESCRIPTOR"):
                continue
            try:
                full_name = obj.DESCRIPTOR.full_name
            except Exception:
                continue
            if not full_name.startswith("Messages."):
                continue
            found[name] = obj

    ordered = {}
    for name in preferred:
        if name in found:
            ordered[name] = found.pop(name)
    for name, obj in found.items():
        ordered[name] = obj
    return ordered


# -----------------------------------------------------------------------------
# Field description and value coercion.
# -----------------------------------------------------------------------------

def field_type_text(field) -> str:
    """Return a human-readable protobuf type string for a field."""

    base_map = {
        TYPE_DOUBLE: "double",
        TYPE_FLOAT: "float",
        TYPE_INT64: "int64",
        TYPE_UINT64: "uint64",
        TYPE_INT32: "int32",
        TYPE_FIXED64: "fixed64",
        TYPE_FIXED32: "fixed32",
        TYPE_BOOL: "bool",
        TYPE_STRING: "string",
        TYPE_GROUP: "group",
        TYPE_BYTES: "bytes",
        TYPE_UINT32: "uint32",
        TYPE_SFIXED32: "sfixed32",
        TYPE_SFIXED64: "sfixed64",
        TYPE_SINT32: "sint32",
        TYPE_SINT64: "sint64",
    }

    if field.type == TYPE_MESSAGE:
        base = field.message_type.name if field.message_type is not None else "message"
    else:
        base = base_map.get(field.type, str(field.type))

    if field_is_repeated(field):
        return f"repeated {base}"
    return base


def field_kind(field) -> str:
    """
    Classify a field for the editor panel: one of "message", "bool",
    "bytes", "string", "scalar", "repeated_message", or "repeated_scalar".
    Schema knowledge stays server-side; front-ends render by kind alone.
    """
    if field_is_repeated(field):
        return "repeated_message" if field.type == TYPE_MESSAGE else "repeated_scalar"
    if field.type == TYPE_MESSAGE:
        return "message"
    if field.type == TYPE_BOOL:
        return "bool"
    if field.type == TYPE_BYTES:
        return "bytes"
    if field.type == TYPE_STRING:
        return "string"
    return "scalar"


def coerce_value(field, text):
    """Convert user text to the Python type expected by a protobuf field."""

    text = str(text).strip()

    if field.type == TYPE_BOOL:
        return text.lower() in {"1", "true", "yes", "on"}

    if field.type == TYPE_STRING:
        return str(text)

    if field.type in INT_TYPES:
        value = int(text, 0)          # accepts decimal and 0x/0o/0b literals
        if field.type in UINT_TYPES and value < 0:
            raise ValueError("unsigned value cannot be negative")
        return value

    if field.type in (TYPE_FLOAT, TYPE_DOUBLE):
        return float(text)

    if field.type == TYPE_BYTES:
        return str(text).encode("utf-8")

    raise ValueError(f"Unsupported protobuf type: {field.type}")


def default_scalar_value(field):
    """Return a reasonable default value for adding or clearing a scalar."""

    if field.type == TYPE_STRING:
        return ""
    if field.type == TYPE_BOOL:
        return False
    if field.type in (TYPE_FLOAT, TYPE_DOUBLE):
        return 0.0
    if field.type == TYPE_BYTES:
        return b""
    return 0


def short_repr(value, limit: int = 80) -> str:
    """Return a short repr() string for display."""

    text = repr(value)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)] + "..."


def message_is_set(msg, field) -> bool:
    """Safely check whether a singular message field is populated."""

    try:
        return bool(msg.HasField(field.name))
    except Exception:
        return False


# -----------------------------------------------------------------------------
# Value previews (shared by every rendering of the document).
# -----------------------------------------------------------------------------

def preview_field(msg, field) -> str:
    """One-line value summary for a field row in the tree panel."""

    try:
        if field_is_repeated(field):
            values = getattr(msg, field.name)
            count = len(values)

            if count == 0:
                return "0 items"

            if field.type == TYPE_MESSAGE:
                first = message_preview(values[0])
                return f"{count} items; first={short_repr(first, 50)}"

            return f"{count} values; first={short_repr(values[0], 40)}"

        if field.type == TYPE_MESSAGE:
            return "set" if message_is_set(msg, field) else "empty"

        if field.type == TYPE_BYTES:
            data = bytes(getattr(msg, field.name) or b"")
            return f"{len(data):,} bytes"

        return short_repr(getattr(msg, field.name), 80)

    except Exception:
        return ""


def message_preview(msg) -> str:
    """Compact summary of an embedded message for list rows."""

    try:
        full_name = msg.DESCRIPTOR.full_name

        if full_name == "Messages.File":
            name = short_repr(msg.name, 40)
            size = len(bytes(msg.payload or b""))
            return f"File({name}, {size}B)"

        fields = msg.ListFields()
        if not fields:
            return "empty"

        parts = []
        for fld, value in fields[:3]:
            if field_is_repeated(fld):
                parts.append(f"{fld.name}={len(value)}")
            elif fld.type == TYPE_BYTES:
                parts.append(f"{fld.name}={len(value)}B")
            else:
                parts.append(f"{fld.name}={short_repr(value, 24)}")

        if len(fields) > 3:
            parts.append("...")

        return ", ".join(parts)

    except Exception:
        return type(msg).__name__


def bytes_info(data) -> str:
    """Size plus hex preview for a bytes field."""

    data = bytes(data or b"")
    preview = data[:64].hex()
    if len(data) > 64:
        preview += "..."
    return f"{len(data):,} bytes\nHex preview: {preview}"


# -----------------------------------------------------------------------------
# File-reference intelligence (local-first; the editor never touches network).
# -----------------------------------------------------------------------------

def is_file_like_field(field, context_full_name: str) -> bool:
    """Heuristic: does this string field look like a file/system reference?"""

    name = field.name

    if name in FILE_LIKE_FIELDS:
        return True

    # The File message's name field is a filename reference.
    if name == "name" and context_full_name == "Messages.File":
        return True

    # If a field is itself a File message, its name/filename are file-like.
    if field.message_type is not None and field.message_type.full_name == "Messages.File":
        if name in {"name", "filename", "file", "path"}:
            return True

    return False


def local_path_for_reference(value: str, base_dir: Optional[Path]) -> Optional[Path]:
    """
    Resolve a reference string to a local Path, or None when it names a URL.
    Relative paths resolve against the loaded file's directory.
    """

    value = str(value or "").strip()
    if not value:
        return None

    if "://" in value:
        parsed = urlparse(value)
        if parsed.scheme.lower() == "file":
            return Path(parsed.path).expanduser()
        return None

    path = Path(value).expanduser()
    if not path.is_absolute():
        base = Path(base_dir) if base_dir is not None else Path.cwd()
        path = base / path

    return path


def inspect_file_reference(
    value: str,
    field_name: str,
    context_full_name: str,
    base_dir: Optional[Path] = None,
) -> str:
    """
    Attempt to resolve a local file reference and return metadata text.
    URL schemes are reported opaquely -- no network access is ever performed.
    """

    value = str(value or "").strip()
    if not value:
        return "No reference."

    # Network-ish URLs: report, but do not touch the network.
    if "://" in value:
        parsed = urlparse(value)
        scheme = parsed.scheme.lower()

        if scheme in {"http", "https", "ftp", "s3", "gs"}:
            return (
                f"URL reference: {value}\n"
                f"No local existence check performed.\n"
                f"Scheme: {scheme}"
            )

        if scheme == "file":
            candidate = Path(parsed.path).expanduser()
        else:
            return f"Unknown URL scheme: {value}"
    else:
        candidate = Path(value).expanduser()
        if not candidate.is_absolute():
            base = Path(base_dir) if base_dir is not None else Path.cwd()
            candidate = base / candidate

    if candidate.exists():
        try:
            stat_result = candidate.stat()
        except OSError as exc:
            return f"Exists: yes, but stat failed.\nPath: {candidate}\nError: {exc}"

        kind = "directory" if candidate.is_dir() else "file"
        mime_type = mimetypes.guess_type(str(candidate))[0]
        mime_text = f"\nMIME: {mime_type}" if mime_type else ""

        modified_text = datetime.fromtimestamp(stat_result.st_mtime).isoformat(timespec="seconds")

        return (
            f"Exists: yes\n"
            f"Path: {candidate}\n"
            f"Type: {kind}\n"
            f"Size: {stat_result.st_size:,} bytes\n"
            f"Modified: {modified_text}"
            f"{mime_text}"
        )

    return (
        f"Exists: no\n"
        f"Expected path: {candidate}\n"
        f"Base directory: {Path(base_dir) if base_dir is not None else Path.cwd()}"
    )


def resolve_child_system_path(
    child_name: str,
    system_msg=None,
    base_dir: Optional[Path] = None,
) -> Optional[Path]:
    """
    Resolve a System.children name to an existing .xcs/.json file.
    meta.directory is searched first, then the document base directory;
    a bare name gains both suffixes in turn.
    """

    child_name = str(child_name or "").strip()
    if not child_name:
        return None

    base = Path(base_dir) if base_dir is not None else Path.cwd()

    direct = Path(child_name).expanduser()
    direct_has_ext = direct.suffix.lower() in {".xcs", ".json"}

    if direct_has_ext:
        if direct.exists():
            return direct

        if not direct.is_absolute():
            cand = base / direct
            if cand.exists():
                return cand

    base_dirs = [base]

    if system_msg is not None and system_msg.DESCRIPTOR.full_name == "Messages.System":
        dir_name = str(system_msg.meta.directory or "").strip()
        if dir_name:
            d = Path(dir_name).expanduser()
            if not d.is_absolute():
                d = base / d
            base_dirs.insert(0, d)

    seen = set()
    candidates: List[Path] = []

    for bdir in base_dirs:
        if direct_has_ext:
            cand = bdir / child_name
            resolved = str(cand)
            if resolved not in seen:
                seen.add(resolved)
                candidates.append(cand)
        else:
            for root in (bdir / child_name, bdir):
                for suffix in (".xcs", ".json"):
                    cand = root / (child_name + suffix)
                    resolved = str(cand)
                    if resolved not in seen:
                        seen.add(resolved)
                        candidates.append(cand)

    for cand in candidates:
        if cand.exists():
            return cand

    return None


# -----------------------------------------------------------------------------
# Format guessing and (de)serialization.
# -----------------------------------------------------------------------------

def guess_format(path: Path) -> str:
    """
    Guess whether a file should be parsed as JSON or binary protobuf,
    from the extension first and the leading bytes second.
    """

    path = Path(path)
    suffix = path.suffix.lower()

    if suffix == ".json":
        return "json"

    if suffix in BINARY_SUFFIXES:
        return "binary"

    try:
        with open(path, "rb") as fin:
            head = fin.read(1024)
        stripped = head.lstrip()
        if stripped[:1] in {b"{", b"["}:
            return "json"
    except Exception:
        pass

    return "binary"


class MessageParseError(RuntimeError):
    """A file could not be parsed as any candidate root type/format."""

    def __init__(self, message: str, attempted: Optional[str] = None):
        super().__init__(message)
        self.attempted = attempted


def load_message(message_cls, path: Path) -> Tuple[object, str]:
    """
    Load a protobuf message from either binary or JSON.
    Returns (message, format); the non-preferred format is tried as fallback.
    """

    path = Path(path)
    preferred = guess_format(path)
    candidates = [preferred]
    candidates.append("json" if preferred == "binary" else "binary")

    errors = []

    for fmt in candidates:
        msg = message_cls()
        try:
            if fmt == "json":
                text = path.read_text(encoding="utf-8-sig")
                try:
                    json_format.Parse(text, msg, ignore_unknown_fields=True)
                except TypeError:
                    # Older protobuf versions may not support ignore_unknown_fields.
                    json_format.Parse(text, msg)
            else:
                msg.ParseFromString(path.read_bytes())

            return msg, fmt

        except Exception as exc:
            errors.append(f"{fmt}: {exc}")

    raise MessageParseError(
        f"Could not parse file as {message_cls.__name__}.\n" + "\n".join(errors),
        attempted=message_cls.__name__,
    )


def write_message(msg, path: Path, fmt: str) -> None:
    """Serialize a message to disk in the requested format."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "json":
        try:
            text = json_format.MessageToJson(
                msg,
                preserving_proto_field_name=True,
                indent=2,
            )
        except TypeError:
            text = json_format.MessageToJson(msg, preserving_proto_field_name=True)
        path.write_text(text, encoding="utf-8")
    else:
        path.write_bytes(msg.SerializeToString())


# -----------------------------------------------------------------------------
# The document: one loaded message plus the editing cursor and provenance.
# -----------------------------------------------------------------------------

class MessageDocument:
    """
    A single XC-Messages document session: the root message, where it came
    from, whether it has been modified, and the navigation path into nested
    fields. All mutations funnel through named methods so every front-end
    edits the tree identically.
    """

    def __init__(self, root_cls):
        self.root_cls = root_cls
        self.root_msg = root_cls()
        self.load_path: Optional[Path] = None
        self.input_format: Optional[str] = None
        self.base_dir: Path = Path.cwd()
        self.path: List[Step] = []
        self.dirty = False

    # -- provenance ---------------------------------------------------------

    @property
    def root_type_name(self) -> str:
        return self.root_cls.__name__

    def new(self, root_cls):
        """Start a blank document of the given type."""

        self.root_cls = root_cls
        self.root_msg = root_cls()
        self.load_path = None
        self.input_format = None
        self.base_dir = Path.cwd()
        self.path = []
        self.dirty = False

    def open(self, path: Path, type_name: Optional[str] = None, registry: Optional[dict] = None):
        """
        Load a file as the document root. The root type is guessed from the
        extension when not given; MessageParseError asks the caller (and thus
        the user) to choose another.
        """

        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"File does not exist:\n{path}")

        message_cls = None
        if type_name is not None and registry is not None:
            message_cls = registry.get(type_name)
        elif (guessed := EXTENSION_TYPE_MAP.get(path.suffix.lower())) and registry is not None:
            message_cls = registry.get(guessed)
        if message_cls is None:
            message_cls = self.root_cls

        msg, fmt = load_message(message_cls, path)

        self.root_cls = message_cls
        self.root_msg = msg
        self.load_path = path
        self.input_format = fmt
        self.base_dir = path.parent
        self.path = []
        self.dirty = False

    def save(self, path: Optional[Path] = None, fmt: Optional[str] = None) -> Path:
        """
        Write the document out. Without an explicit path the loaded file and
        format are reused; a never-saved document must be given one.
        """

        if path is None:
            if self.load_path is None or self.input_format is None:
                raise RuntimeError("no file loaded -- use Save As")
            path, fmt = self.load_path, self.input_format

        write_message(self.root_msg, Path(path), fmt)

        self.load_path = Path(path)
        self.input_format = fmt
        self.dirty = False
        return self.load_path

    def suggest_save_path(self) -> Tuple[str, str]:
        """
        Default (filename, format) for Save As: the loaded name when present,
        otherwise new_<type>.pb with an extension matching the root type.
        """

        ext_map = {
            "Vector64": ".xco",
            "Vector32": ".xco",
            "Topology": ".xcg",
            "System": ".xcs",
            "Meta": ".xcm",
        }

        if self.load_path is not None:
            default_name = self.load_path.name
        else:
            default_name = f"new_{self.root_cls.__name__.lower()}.pb"

        name = Path(default_name)

        if self.input_format == "json" or name.suffix.lower() == ".json":
            name = name.with_suffix(".json")
            fmt = "json"
        else:
            if name.suffix.lower() == ".json":
                name = name.with_suffix(".pb")
            elif not name.suffix:
                name = name.with_suffix(ext_map.get(self.root_cls.__name__, ".pb"))
            fmt = "binary"

        return str(name), fmt

    # -- navigation ---------------------------------------------------------

    def current_message(self):
        """Walk the cursor steps from the root to the message being edited."""

        msg = self.root_msg
        for step in self.path:
            container = getattr(msg, step.field.name)
            msg = container if step.index is None else container[step.index]
        return msg

    def field_of(self, name: str):
        """Look up a field descriptor on the current message."""

        fields = self.current_message().DESCRIPTOR.fields_by_name
        if name not in fields:
            raise ValueError(f"No field named {name!r} on this message")
        return fields[name]

    def descend(self, name: str, index: Optional[int] = None):
        """Push a navigation step into a message (or repeated-message item)."""

        fld = self.field_of(name)
        if fld.type != TYPE_MESSAGE:
            raise ValueError(f"Field {name!r} is not a message field")

        if index is not None and field_is_repeated(fld):
            values = getattr(self.current_message(), name)
            if not 0 <= index < len(values):
                raise IndexError(f"Index {index} is out of range for {name}")

        self.path.append(Step(fld, index))

    def jump_to(self, level: int):
        """
        Truncate the cursor to breadcrumb depth `level` (0 = root). Clicking
        the chip for step i keeps steps 0..i -- navigation *to* a level, not
        merely up from it (same semantics as the Tkinter original's _jump_to).
        """

        if not 0 <= level <= len(self.path):
            raise IndexError(f"Breadcrumb level {level} is out of range")
        self.path = self.path[:level]

    def breadcrumb_labels(self) -> List[str]:
        """Human labels for the clickable breadcrumb trail."""

        labels = [self.root_type_name]
        for step in self.path:
            if step.index is None:
                labels.append(step.field.name)
            else:
                labels.append(f"{step.field.name}[{step.index}]")
        return labels

    # -- single-field mutations ----------------------------------------------

    def set_field(self, name: str, text) -> None:
        """Coerce user text and assign it to a scalar/string/bool field."""

        msg = self.current_message()
        fld = self.field_of(name)

        if fld.type == TYPE_MESSAGE or field_is_repeated(fld):
            raise ValueError(f"Field {name!r} is not editable as a single value")

        value = coerce_value(fld, text)
        setattr(msg, fld.name, value)
        self.dirty = True

    def clear_field(self, name: str) -> None:
        """Clear a singular message field or a bytes field."""

        msg = self.current_message()
        fld = self.field_of(name)
        msg.ClearField(fld.name)
        self.dirty = True

    def load_bytes_from_file(self, name: str, path: Path) -> None:
        """Replace a bytes field with the contents of a local file."""

        raw_path = Path(path).expanduser()
        if not raw_path.is_absolute():
            raw_path = self.base_dir / raw_path
        if not raw_path.exists():
            raise FileNotFoundError(f"File not found:\n{raw_path}")

        msg = self.current_message()
        setattr(msg, name, raw_path.read_bytes())
        self.dirty = True

    def save_bytes_to_file(self, name: str, path: Path) -> None:
        """Write a bytes field out to a local file."""

        msg = self.current_message()
        data = bytes(getattr(msg, name) or b"")
        out_path = Path(path).expanduser()
        if not out_path.is_absolute():
            out_path = self.base_dir / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)

    # -- repeated-field mutations ---------------------------------------------

    def _repeated(self, name: str):
        msg = self.current_message()
        fld = self.field_of(name)
        if not field_is_repeated(fld):
            raise ValueError(f"Field {name!r} is not a repeated field")
        return fld, getattr(msg, fld.name)

    def repeated_add(self, name: str, text=None) -> int:
        """
        Append an item to a repeated field; scalars take the coerced text or
        their type default. Returns the new length.
        """

        fld, values = self._repeated(name)

        if fld.type == TYPE_MESSAGE:
            values.add()
        else:
            value = coerce_value(fld, text) if text is not None else default_scalar_value(fld)
            values.append(value)

        self.dirty = True
        return len(values)

    def repeated_remove(self, name: str, index: int) -> None:
        _, values = self._repeated(name)
        if not 0 <= index < len(values):
            raise IndexError(f"Index {index} is out of range for {name}")
        del values[index]
        self.dirty = True

    def repeated_move(self, name: str, index: int, delta: int) -> None:
        _, values = self._repeated(name)
        target = index + delta
        if not (0 <= index < len(values) and 0 <= target < len(values)):
            raise IndexError(f"Cannot move {name}[{index}] by {delta:+d}")
        item = values.pop(index)
        values.insert(target, item)
        self.dirty = True

    def repeated_set(self, name: str, index: int, text) -> None:
        fld, values = self._repeated(name)
        if not 0 <= index <= len(values):
            raise IndexError(f"Index {index} is out of range for {name}")

        value = coerce_value(fld, text)
        if index == len(values):
            values.append(value)      # setting one past the end appends
        else:
            values[index] = value
        self.dirty = True

    def repeated_clear(self, name: str) -> None:
        _, values = self._repeated(name)
        values.clear()
        self.dirty = True

    def repeated_import(self, name: str, path: Path) -> int:
        """
        Replace a repeated scalar field with the values of a text/CSV file.
        One value per line; comma-separated tokens are accepted for numerics.
        Returns the number of values imported.
        """

        fld, values = self._repeated(name)
        if fld.type == TYPE_MESSAGE:
            raise ValueError(f"Field {name!r} is a repeated message field")

        text = Path(path).read_text(encoding="utf-8", errors="replace")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            raise ValueError("No values found in import file")

        tokens = lines
        # If the first line contains commas and the field is numeric,
        # allow CSV-style import.
        if fld.type != TYPE_STRING and "," in lines[0]:
            tokens = text.replace(",", " ").split()

        parsed = []
        for token in tokens:
            try:
                parsed.append(coerce_value(fld, token))
            except Exception as exc:
                raise ValueError(f"Bad token {token!r}:\n{exc}") from exc

        values.clear()
        values.extend(parsed)
        self.dirty = True
        return len(parsed)

    def repeated_export(self, name: str, path: Path) -> int:
        """Write every value of a repeated field to a text file, one per line."""

        _, values = self._repeated(name)
        out_path = Path(path).expanduser()
        if not out_path.is_absolute():
            out_path = self.base_dir / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)

        with open(out_path, "w", encoding="utf-8") as fout:
            for value in values:
                fout.write(f"{value}\n")
        return len(values)

    # -- file references -------------------------------------------------------

    def reference_value(self, name: str, index: Optional[int] = None) -> str:
        """Current text of a string field (or one item of a repeated string)."""

        msg = self.current_message()
        fld = self.field_of(name)

        if field_is_repeated(fld):
            values = getattr(msg, name)
            idx = 0 if index is None else index
            if not 0 <= idx < len(values):
                raise IndexError(f"Index {idx} is out of range for {name}")
            return str(values[idx])

        return str(getattr(msg, name) or "")

    def open_reference(self, name: str, index: Optional[int] = None,
                       registry: Optional[dict] = None):
        """
        Act on a string field's value as a reference:
          - System.children names resolve to child .xcs/.json documents;
          - any existing local XC file opens as the new document.
        Returns (opened_document_path, inspection_text). Raises ValueError
        when the value is not an editable XC reference -- the editor performs
        no OS hand-off and never touches the network.
        """

        msg = self.current_message()
        context_full_name = msg.DESCRIPTOR.full_name
        fld = self.field_of(name)
        value = self.reference_value(name, index).strip()

        if not value:
            raise ValueError("No value to open.")

        # Child systems of a System resolve through meta.directory first.
        if name == "children" and context_full_name == "Messages.System":
            path = resolve_child_system_path(value, msg, self.base_dir)
            if path is None:
                raise ValueError(
                    f"Could not find child system file for:\n{value}\n\n"
                    "Looked for .xcs and .json files in the system directory "
                    "and possible child-system directory."
                )
            self.open(path, registry=registry)
            return path, inspect_file_reference(str(path), fld.name, context_full_name, self.base_dir)

        # Any other local XC file opens as a document in its own right.
        path = local_path_for_reference(value, self.base_dir)
        if path is not None and path.exists() and path.suffix.lower() in XC_SUFFIXES:
            type_name = EXTENSION_TYPE_MAP.get(path.suffix.lower())
            self.open(path, type_name=type_name, registry=registry)
            return path, inspect_file_reference(str(path), fld.name, context_full_name, self.base_dir)

        info = inspect_file_reference(value, fld.name, context_full_name, self.base_dir)
        raise ValueError(
            f"Not an editable XC reference; the editor inspects but does not "
            f"hand off to other applications.\n\n{info}"
        )


# -----------------------------------------------------------------------------
# Dependency scanning (structured: text plus a rendering tag per line).
# -----------------------------------------------------------------------------

@dataclass
class ScanLine:
    """One report line; tag in {ok, missing, warning, note} or None."""

    text: str
    tag: Optional[str] = None


@dataclass
class ScanSection:
    title: str
    lines: List[ScanLine] = field(default_factory=list)


def reference_status(value: str, base_dir: Optional[Path] = None) -> str:
    """OK / MISSING / EMPTY / URL verdict for one reference string."""

    value = str(value or "").strip()

    if not value:
        return "EMPTY"

    # Network-ish URLs: reported opaquely, never checked over the network.
    if "://" in value:
        parsed = urlparse(value)
        if parsed.scheme.lower() == "file":
            path = Path(parsed.path).expanduser()
            return "OK" if path.exists() else "MISSING"
        return "URL (not checked locally)"

    # Local paths resolve against the document base directory.
    path = local_path_for_reference(value, base_dir)
    return "OK" if path is not None and path.exists() else "MISSING"


def iter_messages_of_type(msg, full_name: str, depth: int = 0) -> Iterator:
    """Yield every embedded message of the given type, bounded in depth/width."""

    if msg.DESCRIPTOR.full_name == full_name:
        yield msg

    if depth > 12:
        return

    for fld in msg.DESCRIPTOR.fields:
        if fld.type != TYPE_MESSAGE:
            continue

        if field_is_repeated(fld):
            values = getattr(msg, fld.name)
            for i in range(min(len(values), 1000)):
                yield from iter_messages_of_type(values[i], full_name, depth + 1)
        else:
            yield from iter_messages_of_type(getattr(msg, fld.name), full_name, depth + 1)


def iter_file_references(msg, parts: List[str],
                         depth: int = 0) -> Iterator[Tuple[str, str]]:
    """
    Yield (dotted_path, value) for every non-empty file-like string field.
    Repeated fields are scanned to 1000 items and nesting to depth 12 so a
    huge mesh cannot flood the report.
    """

    if depth > 12:
        return

    for fld in msg.DESCRIPTOR.fields:
        name = fld.name

        if field_is_repeated(fld):
            values = getattr(msg, name)
            limit = 1000

            for i in range(min(len(values), limit)):
                item = values[i]
                child_parts = parts + [f"{name}[{i}]"]

                if fld.type == TYPE_MESSAGE:
                    yield from iter_file_references(item, child_parts, depth + 1)
                elif fld.type == TYPE_STRING and is_file_like_field(
                    fld,
                    msg.DESCRIPTOR.full_name,
                ):
                    value = str(item)
                    if value.strip():
                        yield (" | ".join(child_parts), value)

        else:
            if fld.type == TYPE_MESSAGE:
                yield from iter_file_references(
                    getattr(msg, name),
                    parts + [name],
                    depth + 1,
                )
            elif fld.type == TYPE_STRING and is_file_like_field(
                fld,
                msg.DESCRIPTOR.full_name,
            ):
                value = str(getattr(msg, name) or "")
                if value.strip():
                    yield (" | ".join(parts + [name]), value)


def system_child_dependency_lines(doc: MessageDocument) -> List[ScanLine]:
    """Resolvability of every System.children entry in the document."""

    lines: List[ScanLine] = []

    for system in iter_messages_of_type(doc.root_msg, "Messages.System"):
        system_name = str(system.meta.name or "unnamed system").strip()

        if not system.children:
            continue

        for child in system.children:
            child = str(child or "").strip()

            if not child:
                lines.append(ScanLine(f"WARNING empty child name in system '{system_name}'", "warning"))
                continue

            path = resolve_child_system_path(child, system, doc.base_dir)

            if path is None:
                lines.append(ScanLine(
                    f"MISSING child system in '{system_name}': {child} "
                    "(expected .xcs or .json)",
                    "missing",
                ))
            else:
                lines.append(ScanLine(f"OK child system in '{system_name}': {child} = {path}", "ok"))

    return lines


def required_recommended_lines(doc: MessageDocument) -> List[ScanLine]:
    """
    Schema-aware completeness audit: missing recommended content per message
    type (same checks as the Tkinter original, now returned as data).
    """

    lines: List[ScanLine] = []

    def empty_message(m) -> bool:
        try:
            return len(m.ListFields()) == 0
        except Exception:
            return True

    for system in iter_messages_of_type(doc.root_msg, "Messages.System"):
        name = str(system.meta.name or "unnamed system").strip()

        if not system.meta.name:
            lines.append(ScanLine("WARNING System.meta.name is empty (recommended)", "warning"))

        if not system.script:
            lines.append(ScanLine(f"WARNING System '{name}' has no scripts", "warning"))

        if not system.models:
            lines.append(ScanLine(f"WARNING System '{name}' has no models", "warning"))

        if not system.referenced_files:
            lines.append(ScanLine(
                f"NOTE System '{name}' has no referenced files "
                "(often .xcg geometry)",
                "note",
            ))

        if not system.meta.directory:
            lines.append(ScanLine(
                f"NOTE System '{name}' has no meta.directory set; "
                "relative file references use the editor base directory",
                "note",
            ))

    for model in iter_messages_of_type(doc.root_msg, "Messages.Model"):
        name = str(model.name or "unnamed model").strip()

        if not model.name:
            lines.append(ScanLine("WARNING Model.name is empty", "warning"))

        if not model.algorithms:
            lines.append(ScanLine(f"WARNING Model '{name}' has no algorithms", "warning"))

        if not model.available_outputs:
            lines.append(ScanLine(f"NOTE Model '{name}' has no available_outputs", "note"))

    for script in iter_messages_of_type(doc.root_msg, "Messages.Script"):
        name = str(script.name or "unnamed script").strip()

        if not script.name:
            lines.append(ScanLine("WARNING Script.name is empty", "warning"))

        if not script.source_code:
            lines.append(ScanLine(f"WARNING Script '{name}' has no source_code", "warning"))

        if not script.sequence:
            lines.append(ScanLine(f"NOTE Script '{name}' has no command sequence", "note"))

    for function in iter_messages_of_type(doc.root_msg, "Messages.Function"):
        if not function.name:
            lines.append(ScanLine("WARNING Function.name is empty", "warning"))

    for command in iter_messages_of_type(doc.root_msg, "Messages.Command"):
        if not command.function.name:
            lines.append(ScanLine("WARNING Command.function.name is empty", "warning"))
        elif not command.args_are_set:
            lines.append(ScanLine(
                f"NOTE Command '{command.function.name}' has args_are_set=false",
                "note",
            ))

    for topology in iter_messages_of_type(doc.root_msg, "Messages.Topology"):
        name = str(topology.name or "unnamed topology").strip()

        if not topology.name:
            lines.append(ScanLine("WARNING Topology.name is empty", "warning"))

        if (
            not topology.filename
            and empty_message(topology.nodes)
            and empty_message(topology.edges)
            and empty_message(topology.faces)
            and empty_message(topology.cells)
        ):
            lines.append(ScanLine(
                f"WARNING Topology '{name}' has no filename and no element data",
                "warning",
            ))

    for file_msg in iter_messages_of_type(doc.root_msg, "Messages.File"):
        if not file_msg.name:
            lines.append(ScanLine("WARNING File.name is empty", "warning"))

        if file_msg.is_local and not file_msg.payload:
            lines.append(ScanLine(
                f"WARNING local File '{file_msg.name or 'unnamed'}' has empty payload",
                "warning",
            ))

    return lines


def scan_file_dependencies(doc: MessageDocument) -> List[ScanSection]:
    """
    Walk the whole document and report, per file reference, whether it
    resolves; check System.children resolvability; and flag missing
    required/recommended content. Returns structured sections so any
    front-end can render them with its own colors.
    """

    sections: List[ScanSection] = []

    refs_section = ScanSection("File references")
    refs = list(iter_file_references(doc.root_msg, []))

    if not refs:
        refs_section.lines.append(ScanLine("No non-empty file-like string fields found.", "note"))

    for path_str, value in refs:
        status = reference_status(value, doc.base_dir)

        if status.startswith("OK"):
            tag = "ok"
        elif status.startswith("MISSING"):
            tag = "missing"
        else:
            tag = "note"

        refs_section.lines.append(ScanLine(f"[{status}] {path_str} = {value}", tag))

        detail = inspect_file_reference(value, "unknown", "", doc.base_dir)
        for detail_line in detail.splitlines():
            refs_section.lines.append(ScanLine("    " + detail_line, tag))

    sections.append(refs_section)

    children_section = ScanSection("System children")
    child_lines = system_child_dependency_lines(doc)
    if not child_lines:
        children_section.lines.append(ScanLine("No System.children fields found.", "note"))
    else:
        children_section.lines.extend(child_lines)
    sections.append(children_section)

    required_section = ScanSection("Required / recommended fields")
    req_lines = required_recommended_lines(doc)
    if not req_lines:
        required_section.lines.append(
            ScanLine("No obvious missing required or recommended fields found.", "note")
        )
    else:
        for line in req_lines:
            # Tags were assigned where the lines were built; keep text as-is.
            required_section.lines.append(line)
    sections.append(required_section)

    return sections
