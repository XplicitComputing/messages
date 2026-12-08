#!/usr/bin/env python3
"""
XCMessages TUI Editor

A terminal user interface (curses) application for inspecting, editing, and
saving Xplicit Computing MESSAGES protobuf files. This is a port of the
Tkinter GUI editor to a fully keyboard-driven TUI that runs over SSH.

Supported features:
  - Open binary protobuf files and JSON files.
  - Create blank messages from scratch.
  - Navigate nested and repeated message fields (breadcrumb trail).
  - Edit scalar, string, bool, bytes, repeated scalar, and repeated message
    fields. Edits apply to the in-memory message immediately and are
    persisted with Save / Save As (same format as loaded, or chosen).
  - Inspect file-like string references and report file metadata.
  - Scan the whole message tree for file dependencies and warnings.

Keyboard navigation (standard keys only; works over SSH):
  Up/Down ....... move selection            Tab ........ switch panel focus
  Enter ......... open / edit field         Left/Esc ... back one level
  n/o/s/S ....... new / open / save / save-as
  r ............. scan file dependencies    ? .......... help
  q ............. quit

This script must be run in a directory containing the generated bindings:
  vector_pb2.py
  spatial_pb2.py
  concept_pb2.py
  meta_pb2.py
or those files must be importable via PYTHONPATH.
"""
import argparse
import mimetypes
import os
import select as _select
import sys
import time as _time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

try:
    import curses
except ImportError:
    print("ERROR: the 'curses' module is not available.")
    print("On Linux/macOS it is part of the standard library; on Windows install 'windows-curses'.")
    sys.exit(1)

try:
    from google.protobuf import json_format
except Exception as exc:
    print("Failed to import Google protobuf runtime:", exc)
    sys.exit(1)

try:
    import vector_pb2
    import spatial_pb2
    import concept_pb2
    import meta_pb2
except Exception as exc:
    print("Failed to import generated Messages bindings:", exc)
    print("Run this script in the folder containing:")
    print("  vector_pb2.py")
    print("  spatial_pb2.py")
    print("  concept_pb2.py")
    print("  meta_pb2.py")
    sys.exit(1)


# -----------------------------------------------------------------------------
# Protobuf descriptor constants.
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

REPEATED_UI_LIMIT = 5000

PB_EXTENSIONS = {".xco", ".xcg", ".xcs", ".xcm", ".pb", ".json"}


# -----------------------------------------------------------------------------
# Small helpers (pure logic, shared with the GUI version).
# -----------------------------------------------------------------------------

@dataclass
class Step:
    """One navigation step into a repeated or non-repeated message field."""

    field: object
    index: Optional[int] = None


def build_type_registry() -> dict:
    """Build an ordered dictionary of message class names to protobuf classes."""

    modules = [
        vector_pb2,
        spatial_pb2,
        concept_pb2,
        meta_pb2,
    ]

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


def coerce_value(field, text):
    """Convert user text to the Python type expected by a protobuf field."""

    text = str(text).strip()

    if field.type == TYPE_BOOL:
        return text.lower() in {"1", "true", "yes", "on"}

    if field.type == TYPE_STRING:
        return str(text)

    if field.type in INT_TYPES:
        value = int(text, 0)
        if field.type in UINT_TYPES and value < 0:
            raise ValueError("unsigned value cannot be negative")
        return value

    if field.type in (TYPE_FLOAT, TYPE_DOUBLE):
        return float(text)

    if field.type == TYPE_BYTES:
        return str(text).encode("utf-8")

    raise ValueError(f"Unsupported protobuf type: {field.type}")


def default_scalar_value(field):
    """Return a reasonable default value for adding a new repeated scalar."""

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


def inspect_file_reference(
    value: str,
    field_name: str,
    context_full_name: str,
    base_dir: Optional[Path] = None,
) -> str:
    """Attempt to resolve a local file reference and return metadata text."""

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


def guess_format(path: Path) -> str:
    """Guess whether a file should be parsed as JSON or binary protobuf."""

    path = Path(path)
    suffix = path.suffix.lower()

    if suffix == ".json":
        return "json"

    if suffix in {".xco", ".xcg", ".xcs", ".xcm", ".pb", ".bin", ".dat", ".raw"}:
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


def load_message(message_cls, path: Path):
    """Load a protobuf message from either binary or JSON. Returns (message, format)."""

    path = Path(path)
    preferred = guess_format(path)
    candidates = [preferred]
    if preferred == "binary":
        candidates.append("json")
    else:
        candidates.append("binary")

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

    raise RuntimeError("Could not parse file.\n" + "\n".join(errors))


def message_is_set(msg, field) -> bool:
    """Safely check whether a message field is populated."""

    try:
        return bool(msg.HasField(field.name))
    except Exception:
        return False


def wrap_text(text, width: int) -> List[str]:
    """Wrap text into lines of at most `width` columns (hard wrap)."""

    lines = []
    for raw in str(text).split("\n"):
        if len(raw) <= width:
            lines.append(raw)
        else:
            while len(raw) > width:
                lines.append(raw[:width])
                raw = raw[width:]
            lines.append(raw)
    return lines or [""]


# -----------------------------------------------------------------------------
# Terminal UI application.
# -----------------------------------------------------------------------------

class XCMessagesTUI:
    """Keyboard-driven curses editor for XCMessages protobuf files."""

    MIN_H = 14
    MIN_W = 72

    def __init__(self, scr, initial_type: str = "System", initial_file: Optional[str] = None):
        self.scr = scr
        self._stdin_fd = sys.stdin.fileno()
        self._keybuf = b""
        try:
            self.scr.keypad(True)
        except curses.error:
            pass
        self._setup_colors()

        self.type_registry = build_type_registry()
        if initial_type not in self.type_registry:
            initial_type = "System"

        self.root_type_name = initial_type
        self.root_cls = self.type_registry[self.root_type_name]
        self.root_msg = self.root_cls()

        self.load_path: Optional[Path] = None
        self.input_format: Optional[str] = None
        self.base_dir: Path = Path.cwd()

        self.path: List[Step] = []
        self.dirty = False

        # UI state.
        self.selected = 0      # cursor in the field list
        self.focus = "list"    # "list" | "editor"
        self.rs_cursor = 0     # cursor in repeated scalar editor
        self.rm_cursor = 0     # cursor in repeated message editor
        self.status_msg = ""   # transient status line

        if initial_file:
            self.open_file(Path(initial_file))

    # ------------------------------------------------------------------
    # Colors and low-level drawing helpers.
    # ------------------------------------------------------------------

    def _setup_colors(self):
        self.use_color = False
        if not curses.has_colors():
            return
        try:
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_WHITE, curses.COLOR_BLUE)   # title bar
            curses.init_pair(2, curses.COLOR_CYAN, -1)                   # accent
            curses.init_pair(3, curses.COLOR_RED, -1)                    # error / missing
            curses.init_pair(4, curses.COLOR_GREEN, -1)                  # ok
            curses.init_pair(5, curses.COLOR_YELLOW, -1)                 # warning
            self.use_color = True
        except curses.error:
            pass

    _ESC_SEQ_MAP = {
        "[A": curses.KEY_UP, "[B": curses.KEY_DOWN,
        "[C": curses.KEY_RIGHT, "[D": curses.KEY_LEFT,
        "[H": curses.KEY_HOME, "[F": curses.KEY_END,
        "[3~": curses.KEY_DC, "[5~": curses.KEY_PPAGE, "[6~": curses.KEY_NPAGE,
        "OA": curses.KEY_UP, "OB": curses.KEY_DOWN,
        "OC": curses.KEY_RIGHT, "OD": curses.KEY_LEFT,
        "OH": curses.KEY_HOME, "OF": curses.KEY_END,
    }

    def _read_key(self):
        # Read raw bytes from the terminal fd, bypassing ncurses' input
        # layer (some builds mis-parse CSI sequences over SSH).
        buf = self._keybuf
        while True:
            if not buf:
                try:
                    r, _, _ = _select.select([self._stdin_fd], [], [])
                except KeyboardInterrupt:
                    return "\x03"
                if not r:
                    continue
                try:
                    data = os.read(self._stdin_fd, 4096)
                except OSError:
                    data = b""
                if not data:
                    return "\x03"
                buf = data
            b = buf[0]
            buf = buf[1:]
            self._keybuf = buf
            if b != 27:
                ch = bytes([b]).decode("utf-8", "replace")
                return ch
            # ESC: build the sequence from already-buffered bytes first,
            # then wait briefly for any missing continuation bytes.
            rest = buf
            self._keybuf = b""
            seq = b""
            complete = False
            if rest[:1] == b"[":
                i = next((j for j, c in enumerate(rest) if j >= 1 and 0x40 <= c <= 0x7E), None)
                if i is not None:
                    seq, rest, complete = rest[:i + 1], rest[i + 1:], True
                else:
                    seq, rest = rest, b""
            elif rest[:1] == b"O":
                if len(rest) >= 2:
                    seq, rest, complete = rest[:2], rest[2:], True
                else:
                    seq, rest = rest, b""
            end = _time.time() + 0.06
            while not complete and seq and len(seq) < 8:
                try:
                    r, _, _ = _select.select([self._stdin_fd], [], [], max(0.0, end - _time.time()))
                except KeyboardInterrupt:
                    return "\x03"
                if not r:
                    break
                try:
                    more = os.read(self._stdin_fd, 1)
                except OSError:
                    break
                if not more:
                    break
                seq += more
            self._keybuf = rest + self._keybuf
            key = self._ESC_SEQ_MAP.get(seq.decode("ascii", "replace"))
            result = key if key is not None else "\x1b"
            return result


    def C(self, pair: int) -> int:
        return curses.color_pair(pair) if self.use_color else 0

    def _put(self, y: int, x: int, text: str, attr: int = 0):
        """Write text at (y, x), clipped to the screen; never raises."""
        h, w = self.scr.getmaxyx()
        if y < 0 or y >= h or x >= w:
            return
        if x < 0:
            text = text[-x:]
            x = 0
        try:
            self.scr.addnstr(y, x, text, max(0, w - x - 1), attr)
        except curses.error:
            pass

    def _fill_row(self, y: int, text: str, attr: int = 0):
        """Write a full-width row (padded/truncated)."""
        h, w = self.scr.getmaxyx()
        if not (0 <= y < h) or w < 2:
            return
        line = text[: w - 1].ljust(w - 1)
        try:
            self.scr.addnstr(y, 0, line, w - 1, attr)
        except curses.error:
            pass

    def _box(self, y0: int, x0: int, y1: int, x1: int, title: str = "", title_attr: int = 0):
        """Draw an ASCII box border with a centered title (SSH-safe characters)."""
        if x1 - x0 < 6 or y1 - y0 < 4:
            return
        self._put(y0, x0, "+" + "-" * (x1 - x0 - 2) + "+", curses.A_DIM)
        self._put(y1, x0, "+" + "-" * (x1 - x0 - 2) + "+", curses.A_DIM)
        for y in range(y0 + 1, y1):
            self._put(y, x0, "|")
            self._put(y, x1 - 1, "|")
        if title:
            inner_w = x1 - x0 - 2
            t = title[:inner_w]
            pad = max(0, (inner_w - len(t)) // 2)
            self._put(y0, x0 + 1 + pad, t, title_attr | curses.A_BOLD)

    def _line(self, y: int, x: int, text: str, attr: int = 0):
        """Write one line inside the editor area, clipped to the screen."""
        h, w = self.scr.getmaxyx()
        if 0 <= y < h - 2 and 0 <= x < w:
            self._put(y, x, text[: max(0, w - x - 1)], attr)

    def _tag_attr(self, tag: Optional[str]) -> int:
        if not self.use_color:
            return curses.A_DIM if tag == "note" else 0
        return {
            "ok": self.C(4),
            "warn": self.C(5),
            "missing": self.C(3) | curses.A_BOLD,
            "note": curses.A_DIM,
        }.get(tag, 0)

    # ------------------------------------------------------------------
    # Main loop and top-level layout.
    # ------------------------------------------------------------------

    def run(self):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        while True:
            self._draw()
            try:
                ch = self._read_key()
            except KeyboardInterrupt:
                ch = "q"  # Ctrl-C behaves like a quit request (with confirmation).
            if ch in (curses.KEY_RESIZE, curses.KEY_MOUSE):
                continue
            if not self._handle_key(ch):
                break
        try:
            curses.curs_set(0)
        except curses.error:
            pass

    def _draw(self):
        self.scr.erase()
        h, w = self.scr.getmaxyx()
        if h < self.MIN_H or w < self.MIN_W:
            self._put(0, 0, f"Terminal too small ({w}x{h}). Need at least {self.MIN_W}x{self.MIN_H}.")
            self._put(1, 0, "Resize the terminal window, then press any key. 'q' quits.")
            self.scr.refresh()
            return

        self._draw_title(w)
        self._draw_breadcrumb(w)
        top, bottom = 2, h - 3  # body rows are [top, bottom)
        split = max(36, min(56, w // 3))
        self._draw_field_list(top, bottom, split)
        self._draw_editor(top, bottom, split + 1, w)
        self._draw_status(h - 2, w)
        self._draw_help(h - 1, w)
        self.scr.refresh()

    def _draw_title(self, w: int):
        loc = str(self.load_path) if self.load_path is not None else f"new {self.root_cls.__name__}"
        dirty = " *" if self.dirty else ""
        text = f" XCMessages TUI  -  {self.root_cls.__name__} : {loc}{dirty} "
        self._fill_row(0, text, self.C(1) | curses.A_BOLD)

    def _draw_breadcrumb(self, w: int):
        labels = [self.root_cls.__name__]
        for step in self.path:
            if step.index is None:
                labels.append(step.field.name)
            else:
                labels.append(f"{step.field.name}[{step.index}]")
        text = " > ".join(labels)
        if len(text) > w - 2:
            text = "..." + text[-(w - 5):]
        self._put(1, 0, " " + text, curses.A_DIM | self.C(2))

    def _draw_field_list(self, top: int, bottom: int, width: int):
        msg = self.current_message()
        fields = list(msg.DESCRIPTOR.fields)
        header = f" Fields ({len(fields)}) - {msg.DESCRIPTOR.name}"
        self._put(top, 0, header[:width], curses.A_BOLD)
        if not fields:
            self._put(top + 1, 0, " (no fields)", curses.A_DIM)
            return
        name_w = max(8, int(width * 0.42))
        typ_w = min(26, width - name_w - 5)
        for i, field in enumerate(fields):
            y = top + 1 + i
            if y >= bottom:
                break
            name = field.name[: name_w - 1]
            typ = field_type_text(field)[:typ_w]
            prev = self._preview_field(msg, field)
            marker = ">" if i == self.selected else " "
            line = f"{marker} {name:<{name_w}} {typ:<{typ_w}} {prev}"
            attr = curses.A_REVERSE if (i == self.selected and self.focus == "list") else 0
            self._put(y, 0, line[:width], attr)

    def _draw_editor(self, top: int, bottom: int, x0: int, w: int):
        y1 = bottom - 1
        self._box(top, x0, y1, w - 1, "Field editor")
        msg = self.current_message()
        field = self._selected_field()
        if field is None:
            self._line(top + 2, x0 + 2, "Select a field from the list.", curses.A_DIM)
            return

        self._line(top + 1, x0 + 2, f"{msg.DESCRIPTOR.full_name}::{field.name}", curses.A_BOLD | self.C(2))
        self._line(top + 2, x0 + 2, field_type_text(field), curses.A_DIM)
        y = top + 3
        ix = x0 + 2
        iw = w - x0 - 4

        if field_is_repeated(field) and field.type != TYPE_MESSAGE:
            self._draw_rep_scalar(field, msg, y, ix, iw, bottom)
        elif field_is_repeated(field):
            self._draw_rep_message(field, msg, y, ix, iw, bottom)
        elif field.type == TYPE_MESSAGE:
            sub = getattr(msg, field.name)
            set_fields = sub.ListFields()
            populated = "yes" if message_is_set(msg, field) else "no"
            self._line(y, ix, f"Populated: {populated}"); y += 1
            self._line(y, ix, f"Fields set: {len(set_fields)}"); y += 1
            self._line(y, ix, "Press Enter to open this sub-message.", curses.A_DIM)
        elif field.type == TYPE_BOOL:
            value = bool(getattr(msg, field.name))
            self._line(y, ix, f"Value: {'true' if value else 'false'}", curses.A_BOLD)
        elif field.type == TYPE_BYTES:
            data = bytes(getattr(msg, field.name) or b"")
            preview = data[:64].hex() + ("..." if len(data) > 64 else "")
            self._line(y, ix, f"{len(data):,} bytes"); y += 1
            self._line(y, ix, f"Hex preview: {preview}", curses.A_DIM)
        else:
            value = getattr(msg, field.name)
            text = str(value)
            if len(text) > iw - 2:
                text = text[: max(0, iw - 5)] + "..."
            self._line(y, ix, f"Value: {text}", curses.A_BOLD); y += 1
            if field.type == TYPE_STRING and is_file_like_field(field, msg.DESCRIPTOR.full_name):
                info = inspect_file_reference(text, field.name, msg.DESCRIPTOR.full_name, self.base_dir)
                for ln in info.splitlines()[:4]:
                    self._line(y, ix, ln, curses.A_DIM); y += 1

    def _draw_rep_scalar(self, field, msg, y: int, x: int, iw: int, bottom: int):
        values = getattr(msg, field.name)
        count = len(values)
        self._line(y, x, f"{count} items", curses.A_BOLD); y += 1
        if count > REPEATED_UI_LIMIT:
            self._line(y, x, "Large repeated field - summary only:", curses.A_DIM); y += 1
            if count:
                self._line(y, x, f"first: {short_repr(values[0])}"); y += 1
                self._line(y, x, f"last: {short_repr(values[-1])}"); y += 1
                if field.type in NUMERIC_TYPES:
                    sample = list(values[: min(count, 100_000)])
                    try:
                        self._line(y, x, f"min(sample): {min(sample)}"); y += 1
                        self._line(y, x, f"max(sample): {max(sample)}")
                    except Exception:
                        pass
        elif count == 0:
            self._line(y, x, "(empty - press 'a' to add a value)", curses.A_DIM); y += 1
        else:
            for i in range(count):
                if y >= bottom - 2:
                    break
                marker = ">" if i == self.rs_cursor else " "
                attr = curses.A_REVERSE if (i == self.rs_cursor and self.focus == "editor") else 0
                self._line(y, x, f"{marker}[{i}] {values[i]}"[:iw], attr); y += 1
        if field.type == TYPE_STRING and is_file_like_field(field, msg.DESCRIPTOR.full_name) and count:
            idx = min(self.rs_cursor, count - 1)
            info = inspect_file_reference(str(values[idx]), field.name, msg.DESCRIPTOR.full_name, self.base_dir)
            first = info.splitlines()[0] if info else ""
            self._line(y, x, f"ref: {first}"[:iw], curses.A_DIM)

    def _draw_rep_message(self, field, msg, y: int, x: int, iw: int, bottom: int):
        values = getattr(msg, field.name)
        count = len(values)
        self._line(y, x, f"{count} items", curses.A_BOLD); y += 1
        if count == 0:
            self._line(y, x, "(empty - press 'a' to add an item)", curses.A_DIM); y += 1
        else:
            for i in range(min(count, REPEATED_UI_LIMIT)):
                if y >= bottom - 2:
                    break
                marker = ">" if i == self.rm_cursor else " "
                attr = curses.A_REVERSE if (i == self.rm_cursor and self.focus == "editor") else 0
                self._line(y, x, f"{marker}[{i}] {self._message_preview(values[i])}"[:iw], attr); y += 1

    def _draw_status(self, y: int, w: int):
        loc = str(self.load_path) if self.load_path is not None else "no file"
        fmt = self.input_format if self.input_format is not None else "new"
        dirty = "  modified" if self.dirty else ""
        base = f"{loc} | format={fmt}{dirty}"
        text = f"{self.status_msg}   ||   {base}" if self.status_msg else base
        attr = curses.A_REVERSE if self.dirty else 0
        self._fill_row(y, " " + text, attr)

    def _draw_help(self, y: int, w: int):
        self._fill_row(y, " " + self._help_text(), curses.A_DIM)

    def _help_text(self) -> str:
        if self.focus == "list":
            return ("Up/Down move  Enter open  Left/Esc back  Tab editor | "
                    "n new  o open  s save  S save-as  r refs  ? help  q quit")
        field = self._selected_field()
        if field is None:
            return "Esc list"
        if field_is_repeated(field) and field.type != TYPE_MESSAGE:
            return ("Up/Down select  e edit  a add  d del  u/n move  i import  x export  "
                    "C clear all  o inspect | Esc list")
        if field_is_repeated(field):
            return "Up/Down select  Enter open  a add  d del  u/n move | Esc list"
        if field.type == TYPE_MESSAGE:
            return "Enter/o open  c clear | Esc list"
        if field.type == TYPE_BOOL:
            return "t/space toggle  c clear | Esc list"
        if field.type == TYPE_BYTES:
            return "l load file  s save file  c clear | Esc list"
        extra = ""
        try:
            if field.type == TYPE_STRING and is_file_like_field(field, self.current_message().DESCRIPTOR.full_name):
                extra = "  o inspect ref"
        except Exception:
            pass
        return f"e edit  c clear{extra} | Esc list"

    # ------------------------------------------------------------------
    # Key dispatch.
    # ------------------------------------------------------------------

    def _handle_key(self, ch) -> bool:
        """Handle one key. Returns False when the app should exit."""
        if ch in ("q", "Q"):
            if self.dirty and not self._confirm("Unsaved changes", "Discard unsaved changes and exit?"):
                return True
            return False

        if self.focus == "list":
            self._list_key(ch)
        else:
            self._editor_key(ch)
        return True

    def _list_key(self, ch):
        msg = self.current_message()
        n = len(msg.DESCRIPTOR.fields)

        if ch in (curses.KEY_UP, "k"):
            self.selected = max(0, self.selected - 1)
        elif ch in (curses.KEY_DOWN, "j"):
            self.selected = min(max(n - 1, 0), self.selected + 1)
        elif ch in ("\n", "\r", curses.KEY_ENTER):
            field = self._selected_field()
            if field is None:
                return
            if field.type == TYPE_MESSAGE:
                values = getattr(msg, field.name)
                if field_is_repeated(field) and not values:
                    self._alert("Open", "No embedded items yet.\n\nSelect this field in the editor panel and press 'a' to add one.")
                else:
                    index = 0 if field_is_repeated(field) else None
                    self._push_field(field, index)
            else:
                self.focus = "editor"
        elif ch in (curses.KEY_LEFT, "\x7f", "\b", curses.KEY_BACKSPACE, "\x1b"):
            if self.path:
                self.path.pop()
                self.selected = 0
                self.focus = "list"
        elif ch == "\t":
            self.focus = "editor"
        elif ch == "n":
            chosen = self._choose_type(initial=self.root_type_name)
            if chosen:
                self.new_project(chosen)
        elif ch == "o":
            self._open_dialog()
        elif ch == "s":
            self.save()
        elif ch in ("S", "\x13"):
            self.save_as()
        elif ch == "r":
            self.scan_file_dependencies()
        elif ch == "?":
            self._show_help()

    def _editor_key(self, ch):
        if ch in ("\x1b", curses.KEY_LEFT):
            self.focus = "list"
            return

        field = self._selected_field()
        if field is None:
            return
        msg = self.current_message()

        if field_is_repeated(field) and field.type != TYPE_MESSAGE:
            self._rep_scalar_key(ch, field, msg)
        elif field_is_repeated(field):
            self._rep_message_key(ch, field, msg)
        elif field.type == TYPE_MESSAGE:
            if ch in ("\n", "\r", curses.KEY_ENTER, "o"):
                self._push_field(field)
            elif ch == "c":
                self._clear_single_message(field, msg)
        elif field.type == TYPE_BOOL:
            if ch in ("t", " ", "\n", "\r", curses.KEY_ENTER):
                self._set_bool(field, msg, not bool(getattr(msg, field.name)))
            elif ch == "c":
                self._set_bool(field, msg, False)
        elif field.type == TYPE_BYTES:
            if ch == "l":
                self._bytes_load(field, msg)
            elif ch == "s":
                self._bytes_save(field, msg)
            elif ch == "c":
                self._bytes_clear(field, msg)
        else:  # scalar string / int / float
            if ch in ("e", "\n", "\r", curses.KEY_ENTER):
                self._edit_scalar(field, msg)
            elif ch == "c":
                self._clear_scalar(field, msg)
            elif ch == "o" and field.type == TYPE_STRING:
                self._open_contextual_string(field, str(getattr(msg, field.name) or ""))

    # ------------------------------------------------------------------
    # Navigation.
    # ------------------------------------------------------------------

    def current_message(self):
        msg = self.root_msg
        for step in self.path:
            container = getattr(msg, step.field.name)
            if step.index is None:
                msg = container
            else:
                msg = container[step.index]
        return msg

    def _push_field(self, field, index: Optional[int] = None):
        self.path.append(Step(field, index))
        self.selected = 0
        self.focus = "list"
        self.rs_cursor = 0
        self.rm_cursor = 0

    def _selected_field(self):
        msg = self.current_message()
        fields = list(msg.DESCRIPTOR.fields)
        if not fields:
            return None
        self.selected = min(self.selected, len(fields) - 1)
        return fields[self.selected]

    # ------------------------------------------------------------------
    # Field previews.
    # ------------------------------------------------------------------

    def _preview_field(self, msg, field) -> str:
        try:
            if field_is_repeated(field):
                values = getattr(msg, field.name)
                count = len(values)
                if count == 0:
                    return "0 items"
                if field.type == TYPE_MESSAGE:
                    first = self._message_preview(values[0])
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

    def _message_preview(self, msg) -> str:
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
            for field, value in fields[:3]:
                if field_is_repeated(field):
                    parts.append(f"{field.name}={len(value)}")
                elif field.type == TYPE_BYTES:
                    parts.append(f"{field.name}={len(value)}B")
                else:
                    parts.append(f"{field.name}={short_repr(value, 24)}")

            if len(fields) > 3:
                parts.append("...")

            return ", ".join(parts)
        except Exception:
            return type(msg).__name__

    # ------------------------------------------------------------------
    # File operations.
    # ------------------------------------------------------------------

    def new_project(self, type_name: Optional[str] = None, force: bool = False):
        if not force and self.dirty and not self._confirm(
            "Unsaved changes", "Discard unsaved changes and start a new blank message?"
        ):
            return

        name = type_name or self.root_type_name or "System"
        if name not in self.type_registry:
            name = "System"

        self.root_type_name = name
        self.root_cls = self.type_registry[name]
        self.root_msg = self.root_cls()

        self.load_path = None
        self.input_format = None
        self.base_dir = Path.cwd()
        self.path = []
        self.dirty = False
        self.selected = 0
        self.focus = "list"
        self.status_msg = f"New {name} message"

    def _open_dialog(self):
        path_text = self._prompt("Open file", "Path:", initial=str(Path.cwd()), complete=True)
        if not path_text:
            return
        self.open_file(Path(path_text))

    def open_file(self, path: Path) -> bool:
        path = Path(path).expanduser()

        if not path.exists():
            self._alert("Open failed", f"File does not exist:\n{path}")
            return False

        if self.dirty and not self._confirm(
            "Unsaved changes", "Discard unsaved changes and open another file?"
        ):
            return False

        type_name = self._guess_type(path) or self.root_type_name or "System"
        if type_name not in self.type_registry:
            type_name = "System"

        try:
            msg, fmt = load_message(self.type_registry[type_name], path)
        except Exception as exc:
            first_error = str(exc)
            self._alert("Parse failed", f"Could not parse {path} as {type_name}:\n{first_error}")
            chosen = self._choose_type(initial=type_name)
            if not chosen:
                return False
            try:
                msg, fmt = load_message(self.type_registry[chosen], path)
            except Exception as exc2:
                self._alert("Open failed", f"Failed as {type_name}:\n{first_error}\n\nFailed as {chosen}:\n{exc2}")
                return False
            type_name = chosen

        self.root_cls = self.type_registry[type_name]
        self.root_msg = msg
        self.root_type_name = type_name

        self.load_path = path
        self.input_format = fmt
        self.base_dir = path.parent
        self.path = []
        self.dirty = False
        self.selected = 0
        self.focus = "list"
        self.status_msg = f"Opened {path} as {type_name} ({fmt})"
        return True

    def _guess_type(self, path: Path) -> Optional[str]:
        mapping = {".xco": "Vector64", ".xcg": "Topology", ".xcs": "System", ".xcm": "Meta"}
        suffix = Path(path).suffix.lower()
        if suffix in mapping and mapping[suffix] in self.type_registry:
            return mapping[suffix]
        return None

    def save(self):
        if self.root_msg is None:
            return
        if self.load_path is None or self.input_format is None:
            self.save_as()
            return
        self._write(self.root_msg, self.load_path, self.input_format)

    def save_as(self):
        if self.root_msg is None:
            return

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

        default_name = Path(default_name)

        if self.input_format == "json" or default_name.suffix.lower() == ".json":
            default_name = default_name.with_suffix(".json")
        else:
            if default_name.suffix.lower() == ".json":
                default_name = default_name.with_suffix(".pb")
            elif not default_name.suffix:
                default_name = default_name.with_suffix(ext_map.get(self.root_cls.__name__, ".pb"))

        path_text = self._prompt("Save As", "Path:", initial=str(default_name), complete=True)
        if not path_text:
            return

        p = Path(path_text).expanduser()
        suffix = p.suffix.lower()
        known_binary = {".xco", ".xcg", ".xcs", ".xcm", ".pb", ".bin", ".dat", ".raw"}
        if suffix == ".json":
            fmt = "json"
        elif suffix in known_binary:
            fmt = "binary"
        else:
            choice = self._choose(
                "Save format",
                "Extension not recognized. Choose the format to write:",
                [("b", "Protobuf binary"), ("j", "JSON")],
            )
            if choice is None:
                return
            fmt = "json" if choice == "j" else "binary"

        self._write(self.root_msg, p, fmt)

    def _write(self, msg, path: Path, fmt: str):
        path = Path(path)
        try:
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
        except Exception as exc:
            self._alert("Save failed", str(exc))
            return

        self.load_path = path
        self.input_format = fmt
        self.dirty = False
        self.status_msg = f"Saved {path} as {fmt}"

    def mark_dirty(self):
        self.dirty = True

    # ------------------------------------------------------------------
    # Single-field edit actions.
    # ------------------------------------------------------------------

    def _edit_scalar(self, field, msg):
        value = getattr(msg, field.name)
        if field.type == TYPE_STRING:
            text = str(value or "")
            if len(text) > 200 or "\n" in text:
                new_text = self._edit_multiline(text)
            else:
                new_text = self._prompt("Edit string", f"{field.name}:", initial=text)
            if new_text is None:
                return
            try:
                setattr(msg, field.name, new_text)
            except Exception as exc:
                self._alert("Set failed", str(exc))
                return
        else:
            initial = str(value)
            new_text = self._prompt(
                "Edit value", f"{field.name} ({field_type_text(field)}):", initial=initial
            )
            if new_text is None:
                return
            try:
                value = coerce_value(field, new_text)
            except Exception as exc:
                self._alert("Invalid value", str(exc))
                return
            try:
                setattr(msg, field.name, value)
            except Exception as exc:
                self._alert("Set failed", str(exc))
                return
        self.mark_dirty()

    def _clear_scalar(self, field, msg):
        default = default_scalar_value(field)
        try:
            setattr(msg, field.name, default)
        except Exception as exc:
            self._alert("Clear failed", str(exc))
            return
        self.mark_dirty()

    def _set_bool(self, field, msg, value: bool):
        try:
            setattr(msg, field.name, bool(value))
        except Exception as exc:
            self._alert("Set failed", str(exc))
            return
        self.mark_dirty()

    def _clear_single_message(self, field, msg):
        if not self._confirm("Clear", f"Clear message field {field.name}?"):
            return
        try:
            msg.ClearField(field.name)
        except Exception as exc:
            self._alert("Clear failed", str(exc))
            return
        self.mark_dirty()

    def _bytes_load(self, field, msg):
        path_text = self._prompt("Load bytes", "Path to file:", initial=str(Path.cwd()), complete=True)
        if not path_text:
            return
        p = Path(path_text).expanduser()
        if not p.is_absolute():
            p = self.base_dir / p
        if not p.exists():
            self._alert("Load bytes", f"File not found:\n{p}")
            return
        try:
            payload = p.read_bytes()
        except Exception as exc:
            self._alert("Load bytes", str(exc))
            return
        try:
            setattr(msg, field.name, payload)
        except Exception as exc:
            self._alert("Load bytes", str(exc))
            return
        self.mark_dirty()

    def _bytes_save(self, field, msg):
        data = bytes(getattr(msg, field.name) or b"")
        if not data:
            self._alert("Save bytes", "Field is empty.")
            return
        default = f"{field.name}.bin"
        path_text = self._prompt("Save bytes", "Path to write:", initial=default, complete=True)
        if not path_text:
            return
        p = Path(path_text).expanduser()
        if not p.is_absolute():
            p = self.base_dir / p
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        except Exception as exc:
            self._alert("Save bytes failed", str(exc))
            return
        self.status_msg = f"Wrote {p}"

    def _bytes_clear(self, field, msg):
        if not self._confirm("Clear bytes", f"Clear bytes field {field.name}?"):
            return
        try:
            msg.ClearField(field.name)
        except Exception as exc:
            self._alert("Clear bytes failed", str(exc))
            return
        self.mark_dirty()

    # ------------------------------------------------------------------
    # Repeated scalar editor actions.
    # ------------------------------------------------------------------

    def _rep_scalar_key(self, ch, field, msg):
        values = getattr(msg, field.name)
        count = len(values)
        large = count > REPEATED_UI_LIMIT

        if ch in (curses.KEY_UP, "k"):
            self.rs_cursor = max(0, self.rs_cursor - 1)
        elif ch in (curses.KEY_DOWN, "j"):
            self.rs_cursor = min(max(count - 1, 0), self.rs_cursor + 1)
        elif ch == "a":
            try:
                values.append(default_scalar_value(field))
            except Exception as exc:
                self._alert("Add failed", str(exc))
                return
            self.mark_dirty()
            if not large:
                self.rs_cursor = len(values) - 1
        elif ch == "d":
            idx = self._rep_edit_index(field, values, large)
            if idx is None:
                return
            if not (0 <= idx < count):
                self._alert("Out of range", f"Index {idx} is out of range (0..{count - 1}).")
                return
            if self._confirm("Remove", f"Remove {field.name}[{idx}]?"):
                del values[idx]
                self.mark_dirty()
                self.rs_cursor = min(self.rs_cursor, max(len(values) - 1, 0))
        elif ch in ("u", "n"):
            idx = self._rep_edit_index(field, values, large)
            if idx is None:
                return
            delta = -1 if ch == "u" else 1
            target = idx + delta
            if not (0 <= idx < count and 0 <= target < count):
                self._alert("Move failed", f"Cannot move index {idx} by {delta}.")
                return
            item = values.pop(idx)
            values.insert(target, item)
            self.mark_dirty()
            self.rs_cursor = target
        elif ch in ("e", "\n", "\r", curses.KEY_ENTER):
            self._rep_edit_value(field, msg, large)
        elif ch == "i":
            self._rep_import(field, msg)
        elif ch == "x":
            self._rep_export(field, msg)
        elif ch == "C":
            if self._confirm("Clear", "Clear all values in this repeated field?"):
                values.clear()
                self.mark_dirty()
                self.rs_cursor = 0
        elif ch == "o" and field.type == TYPE_STRING:
            if count:
                idx = min(self.rs_cursor, count - 1)
                self._open_contextual_string(field, str(values[idx]))

    def _rep_edit_index(self, field, values, large: bool) -> Optional[int]:
        """Return the index to operate on (cursor, or a prompt for huge lists)."""
        count = len(values)
        if not large:
            idx = self.rs_cursor
            if not (0 <= idx < count):
                self._alert("No selection", "This repeated field is empty. Press 'a' to add a value.")
                return None
            return idx
        text = self._prompt("Index", f"Index into {field.name} (0..{max(count - 1, 0)}):", initial="0")
        if text is None:
            return None
        try:
            idx = int(text.strip(), 0)
        except ValueError:
            self._alert("Invalid index", repr(text))
            return None
        return max(0, idx)

    def _rep_edit_value(self, field, msg, large: bool):
        values = getattr(msg, field.name)
        count = len(values)
        if not large:
            if count == 0:
                self._alert("Edit", "No values yet. Press 'a' to add one.")
                return
            idx = min(self.rs_cursor, count - 1)
        else:
            idx = self._rep_edit_index(field, values, True)
            if idx is None:
                return
            if idx >= count:
                self._alert("Edit", f"Index {idx} is out of range (0..{count - 1}).")
                return

        if field.type == TYPE_BYTES:
            initial = bytes(values[idx] or b"").decode("utf-8", "replace")
        else:
            initial = str(values[idx])

        new_text = self._prompt("Edit value", f"{field.name}[{idx}]:", initial=initial)
        if new_text is None:
            return
        try:
            value = coerce_value(field, new_text)
        except Exception as exc:
            self._alert("Invalid value", str(exc))
            return
        values[idx] = value
        self.mark_dirty()

    def _rep_import(self, field, msg):
        path_text = self._prompt("Import values", "Path to text/CSV file:", initial=str(Path.cwd()), complete=True)
        if not path_text:
            return
        p = Path(path_text).expanduser()
        if not p.is_absolute():
            p = self.base_dir / p
        if not p.exists():
            self._alert("Import failed", f"File not found:\n{p}")
            return
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            self._alert("Import failed", str(exc))
            return

        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            self._alert("Import", "No values found.")
            return

        tokens = lines
        # If the first line contains commas and the field is numeric,
        # allow CSV-style import.
        if field.type != TYPE_STRING and "," in lines[0]:
            tokens = text.replace(",", " ").split()

        parsed = []
        for token in tokens:
            try:
                parsed.append(coerce_value(field, token))
            except Exception as exc:
                self._alert("Import failed", f"Bad token {token!r}:\n{exc}")
                return

        values = getattr(msg, field.name)
        try:
            values.clear()
            values.extend(parsed)
        except Exception as exc:
            self._alert("Import failed", str(exc))
            return

        self.mark_dirty()
        self.rs_cursor = 0
        self.status_msg = f"Imported {len(parsed)} values from {p}"

    def _rep_export(self, field, msg):
        default = f"{field.name}_values.txt"
        path_text = self._prompt("Export values", "Path to write:", initial=default, complete=True)
        if not path_text:
            return
        p = Path(path_text).expanduser()
        if not p.is_absolute():
            p = self.base_dir / p
        try:
            with open(p, "w", encoding="utf-8") as fout:
                for value in getattr(msg, field.name):
                    fout.write(f"{value}\n")
        except Exception as exc:
            self._alert("Export failed", str(exc))
            return
        self.status_msg = f"Exported to {p}"

    # ------------------------------------------------------------------
    # Repeated message editor actions.
    # ------------------------------------------------------------------

    def _rep_message_key(self, ch, field, msg):
        values = getattr(msg, field.name)
        count = len(values)

        if ch in (curses.KEY_UP, "k"):
            self.rm_cursor = max(0, self.rm_cursor - 1)
        elif ch in (curses.KEY_DOWN, "j"):
            self.rm_cursor = min(max(count - 1, 0), self.rm_cursor + 1)
        elif ch == "a":
            try:
                values.add()
            except Exception as exc:
                self._alert("Add failed", str(exc))
                return
            self.mark_dirty()
            self.rm_cursor = len(values) - 1
        elif ch == "d":
            idx = self.rm_cursor
            if not (0 <= idx < count):
                self._alert("Remove", "No items yet. Press 'a' to add one.")
                return
            if self._confirm("Remove", f"Remove {field.name}[{idx}]?"):
                del values[idx]
                self.mark_dirty()
                self.rm_cursor = min(self.rm_cursor, max(len(values) - 1, 0))
        elif ch in ("u", "n"):
            idx = self.rm_cursor
            delta = -1 if ch == "u" else 1
            target = idx + delta
            if not (0 <= idx < count and 0 <= target < count):
                return
            item = values.pop(idx)
            values.insert(target, item)
            self.mark_dirty()
            self.rm_cursor = target
        elif ch in ("\n", "\r", curses.KEY_ENTER, "o"):
            idx = self.rm_cursor
            if not (0 <= idx < count):
                self._alert("Open", "No items yet. Press 'a' to add one.")
                return
            self._push_field(field, idx)

    # ------------------------------------------------------------------
    # File reference handling.
    # ------------------------------------------------------------------

    def _local_path_for_reference(self, value: str) -> Optional[Path]:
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
            path = self.base_dir / path
        return path

    def _open_contextual_string(self, field, value: str):
        value = str(value or "").strip()
        if not value:
            self._alert("Open", "No value to open.")
            return
        context = self.current_message()

        if field.name == "children" and context.DESCRIPTOR.full_name == "Messages.System":
            path = self._resolve_child_system_path(value, context)
            if path is None:
                self._alert(
                    "Child system not found",
                    f"Could not find child system file for:\n{value}\n\n"
                    "Looked for .xcs and .json files in the system directory "
                    "and possible child-system directory.",
                )
            elif self._confirm("Open child system", f"Open {path} in the editor?"):
                self.open_file(path)
            return

        if is_file_like_field(field, context.DESCRIPTOR.full_name):
            info = inspect_file_reference(value, field.name, context.DESCRIPTOR.full_name, self.base_dir)
            path = self._local_path_for_reference(value)
            if path is not None and path.exists() and path.suffix.lower() in PB_EXTENSIONS:
                self._show_text("File reference", [(ln, None) for ln in info.splitlines()])
                if self._confirm("Open file", f"Open {path} in the editor?"):
                    self.open_file(path)
            else:
                self._show_text("File reference", [(ln, None) for ln in info.splitlines()])
            return

        path = self._local_path_for_reference(value)
        if path is not None and path.exists():
            info = inspect_file_reference(value, field.name, context.DESCRIPTOR.full_name, self.base_dir)
            self._show_text("File reference", [(ln, None) for ln in info.splitlines()])
        else:
            self._alert("Open", "This string is not a recognized file reference.")

    def _resolve_child_system_path(self, child_name: str, system_msg=None) -> Optional[Path]:
        child_name = str(child_name or "").strip()
        if not child_name:
            return None

        direct = Path(child_name).expanduser()
        direct_has_ext = direct.suffix.lower() in {".xcs", ".json"}

        if direct_has_ext:
            if direct.exists():
                return direct
            if not direct.is_absolute():
                cand = self.base_dir / direct
                if cand.exists():
                    return cand

        base_dirs = [self.base_dir]

        if system_msg is not None and system_msg.DESCRIPTOR.full_name == "Messages.System":
            dir_name = str(system_msg.meta.directory or "").strip()
            if dir_name:
                d = Path(dir_name).expanduser()
                if not d.is_absolute():
                    d = self.base_dir / d
                base_dirs.insert(0, d)

        seen = set()
        candidates = []

        for base in base_dirs:
            if direct_has_ext:
                cand = base / child_name
                resolved = str(cand)
                if resolved not in seen:
                    seen.add(resolved)
                    candidates.append(cand)
            else:
                for root in (base / child_name, base):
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

    # ------------------------------------------------------------------
    # File reference scanning.
    # ------------------------------------------------------------------

    def scan_file_dependencies(self):
        if self.root_msg is None:
            return

        entries = []

        def add(text: str, tag: Optional[str] = None):
            entries.append((text, tag))

        add("=== File references ===")
        refs = list(self._iter_file_references(self.root_msg, []))
        if not refs:
            add("No non-empty file-like string fields found.", "note")
        for path_str, value in refs:
            status = self._reference_status(value)
            if status.startswith("OK"):
                tag = "ok"
            elif status.startswith("MISSING"):
                tag = "missing"
            else:
                tag = "note"
            add(f"[{status}] {path_str} = {value}", tag)
            detail = inspect_file_reference(value, "unknown", "", self.base_dir)
            for detail_line in detail.splitlines():
                add("    " + detail_line, tag)
            add("")

        add("=== System children ===")
        child_lines = self._system_child_dependency_lines(self.root_msg)
        if not child_lines:
            add("No System.children fields found.", "note")
        for line in child_lines:
            if line.startswith("MISSING"):
                tag = "missing"
            elif line.startswith("OK"):
                tag = "ok"
            else:
                tag = "note"
            add(line, tag)
        add("")

        add("=== Required / recommended fields ===")
        req_lines = self._required_recommended_lines(self.root_msg)
        if not req_lines:
            add("No obvious missing required or recommended fields found.", "note")
        for line in req_lines:
            if line.startswith("MISSING"):
                tag = "missing"
            elif line.startswith("WARNING"):
                tag = "warn"
            elif line.startswith("NOTE"):
                tag = "note"
            elif line.startswith("OK"):
                tag = "ok"
            else:
                tag = None
            add(line, tag)

        self._show_text("File Dependencies", entries)

    def _reference_status(self, value: str) -> str:
        value = str(value or "").strip()

        if not value:
            return "EMPTY"

        if "://" in value:
            parsed = urlparse(value)
            if parsed.scheme.lower() == "file":
                path = Path(parsed.path).expanduser()
                return "OK" if path.exists() else "MISSING"
            return "URL (not checked locally)"

        path = self._local_path_for_reference(value)
        if path is None:
            return "URL (not checked locally)"
        return "OK" if path.exists() else "MISSING"

    def _iter_messages_of_type(self, msg, full_name: str, depth: int = 0):
        if msg.DESCRIPTOR.full_name == full_name:
            yield msg

        if depth > 12:
            return

        for field in msg.DESCRIPTOR.fields:
            if field.type != TYPE_MESSAGE:
                continue
            if field_is_repeated(field):
                values = getattr(msg, field.name)
                for i in range(min(len(values), 1000)):
                    yield from self._iter_messages_of_type(values[i], full_name, depth + 1)
            else:
                # Only descend into populated sub-messages. This also avoids
                # exponential blow-up on self-referencing fields such as
                # Script.before / Script.after (type Messages.Script).
                if not message_is_set(msg, field):
                    continue
                yield from self._iter_messages_of_type(
                    getattr(msg, field.name), full_name, depth + 1
                )

    def _system_child_dependency_lines(self, root_msg) -> List[str]:
        lines = []

        for system in self._iter_messages_of_type(root_msg, "Messages.System"):
            system_name = str(system.meta.name or "unnamed system").strip()

            if not system.children:
                continue

            for child in system.children:
                child = str(child or "").strip()
                if not child:
                    lines.append(f"WARNING empty child name in system '{system_name}'")
                    continue
                path = self._resolve_child_system_path(child, system)
                if path is None:
                    lines.append(
                        f"MISSING child system in '{system_name}': {child} "
                        "(expected .xcs or .json)"
                    )
                else:
                    lines.append(f"OK child system in '{system_name}': {child} = {path}")

        return lines

    def _required_recommended_lines(self, root_msg) -> List[str]:
        lines = []

        def empty_message(m) -> bool:
            try:
                return len(m.ListFields()) == 0
            except Exception:
                return True

        for system in self._iter_messages_of_type(root_msg, "Messages.System"):
            name = str(system.meta.name or "unnamed system").strip()

            if not system.meta.name:
                lines.append("WARNING System.meta.name is empty (recommended)")
            if not system.script:
                lines.append(f"WARNING System '{name}' has no scripts")
            if not system.models:
                lines.append(f"WARNING System '{name}' has no models")
            if not system.referenced_files:
                lines.append(
                    f"NOTE System '{name}' has no referenced files "
                    "(often .xcg geometry)"
                )
            if not system.meta.directory:
                lines.append(
                    f"NOTE System '{name}' has no meta.directory set; "
                    "relative file references use the editor base directory"
                )

        for model in self._iter_messages_of_type(root_msg, "Messages.Model"):
            name = str(model.name or "unnamed model").strip()
            if not model.name:
                lines.append("WARNING Model.name is empty")
            if not model.algorithms:
                lines.append(f"WARNING Model '{name}' has no algorithms")
            if not model.available_outputs:
                lines.append(f"NOTE Model '{name}' has no available_outputs")

        for script in self._iter_messages_of_type(root_msg, "Messages.Script"):
            name = str(script.name or "unnamed script").strip()
            if not script.name:
                lines.append("WARNING Script.name is empty")
            if not script.source_code:
                lines.append(f"WARNING Script '{name}' has no source_code")
            if not script.sequence:
                lines.append(f"NOTE Script '{name}' has no command sequence")

        for function in self._iter_messages_of_type(root_msg, "Messages.Function"):
            if not function.name:
                lines.append("WARNING Function.name is empty")

        for command in self._iter_messages_of_type(root_msg, "Messages.Command"):
            if not command.function.name:
                lines.append("WARNING Command.function.name is empty")
            elif not command.args_are_set:
                lines.append(
                    f"NOTE Command '{command.function.name}' has args_are_set=false"
                )

        for topology in self._iter_messages_of_type(root_msg, "Messages.Topology"):
            name = str(topology.name or "unnamed topology").strip()
            if not topology.name:
                lines.append("WARNING Topology.name is empty")
            if (
                not topology.filename
                and empty_message(topology.nodes)
                and empty_message(topology.edges)
                and empty_message(topology.faces)
                and empty_message(topology.cells)
            ):
                lines.append(
                    f"WARNING Topology '{name}' has no filename and no element data"
                )

        for file_msg in self._iter_messages_of_type(root_msg, "Messages.File"):
            if not file_msg.name:
                lines.append("WARNING File.name is empty")
            if file_msg.is_local and not file_msg.payload:
                lines.append(
                    f"WARNING local File '{file_msg.name or 'unnamed'}' has empty payload"
                )

        return lines

    def _iter_file_references(self, msg, parts, depth: int = 0):
        if depth > 12:
            return

        for field in msg.DESCRIPTOR.fields:
            name = field.name

            if field_is_repeated(field):
                values = getattr(msg, field.name)
                limit = 1000
                for i in range(min(len(values), limit)):
                    item = values[i]
                    child_parts = parts + [f"{name}[{i}]"]
                    if field.type == TYPE_MESSAGE:
                        yield from self._iter_file_references(item, child_parts, depth + 1)
                    elif field.type == TYPE_STRING and is_file_like_field(
                        field, msg.DESCRIPTOR.full_name
                    ):
                        value = str(item)
                        if value.strip():
                            yield (" | ".join(child_parts), value)
            else:
                if field.type == TYPE_MESSAGE:
                    # Skip unpopulated sub-messages (avoids walking
                    # self-referencing empty fields at every depth).
                    if not message_is_set(msg, field):
                        continue
                    yield from self._iter_file_references(
                        getattr(msg, field.name), parts + [name], depth + 1
                    )
                elif field.type == TYPE_STRING and is_file_like_field(
                    field, msg.DESCRIPTOR.full_name
                ):
                    value = str(getattr(msg, field.name) or "")
                    if value.strip():
                        yield (" | ".join(parts + [name]), value)

    # ------------------------------------------------------------------
    # Modal dialogs.
    # ------------------------------------------------------------------

    def _prompt(self, title: str, label: str, initial: str = "", complete: bool = False) -> Optional[str]:
        """Single-line input dialog. Returns the text, or None on cancel."""
        text = str(initial)
        pos = len(text)
        try:
            curses.curs_set(1)
        except curses.error:
            pass
        result = None

        while True:
            self._draw()
            h, w = self.scr.getmaxyx()
            box_w = min(max(len(label) + 6, 52), max(w - 4, 20))
            box_h = 7
            x0 = max(1, (w - box_w) // 2)
            y0 = max(1, (h - box_h) // 2)
            self._box(y0, x0, y0 + box_h, x0 + box_w, title, curses.A_BOLD)
            self._put(y0 + 1, x0 + 2, label[: box_w - 4], curses.A_BOLD)

            # Input line with a visible (reverse video) cursor and horizontal scroll.
            vis = max(4, box_w - 6)
            scroll = max(0, pos - (vis - 1))
            line_y = y0 + 3
            base_x = x0 + 2
            self._put(line_y, base_x, text[scroll:pos][:vis])
            cursor_col = min(base_x + (pos - scroll), x0 + box_w - 3)
            ch_under = text[pos] if pos < len(text) else " "
            try:
                self.scr.addch(line_y, cursor_col, ch_under, curses.A_REVERSE)
            except curses.error:
                pass
            self._put(line_y, cursor_col + 1, text[pos + 1:][: max(0, vis - (pos - scroll) - 1)])

            footer = "[Enter] OK   [Esc] cancel"
            if complete:
                footer += "   [Tab] complete"
            self._put(y0 + box_h - 2, x0 + 2, footer[: box_w - 4], curses.A_DIM)
            self.scr.refresh()

            try:
                ch = self._read_key()
            except KeyboardInterrupt:
                break
            if ch in (curses.KEY_RESIZE, curses.KEY_MOUSE):
                continue
            if ch in ("\n", "\r", curses.KEY_ENTER):
                result = text
                break
            if ch in ("\x1b", "\x03"):
                result = None
                break
            if ch in ("\x7f", "\b", curses.KEY_BACKSPACE):
                if pos > 0:
                    text = text[:pos - 1] + text[pos:]
                    pos -= 1
            elif ch == curses.KEY_LEFT:
                pos = max(0, pos - 1)
            elif ch == curses.KEY_RIGHT:
                pos = min(len(text), pos + 1)
            elif ch == curses.KEY_HOME:
                pos = 0
            elif ch == curses.KEY_END:
                pos = len(text)
            elif ch == "\t" and complete:
                new = self._complete_path(text)
                if new is not None:
                    text, pos = new, len(new)
            elif isinstance(ch, str) and len(ch) == 1 and (ch.isprintable() or ch == " "):
                text = text[:pos] + ch + text[pos:]
                pos += 1

        try:
            curses.curs_set(0)
        except curses.error:
            pass
        return result

    def _complete_path(self, text: str) -> Optional[str]:
        """Filesystem completion for a path string. Returns new text or None."""
        if not text or text.startswith("~"):
            return None
        idx = text.rfind(os.sep)
        if idx < 0:
            head, directory, prefix = "", Path("."), text
        else:
            head = text[: idx + 1]
            directory = Path(head)
            prefix = text[idx + 1:]
        try:
            entries = sorted(os.listdir(directory))
        except OSError:
            return None
        matches = [e for e in entries if e.startswith(prefix)]
        if not matches:
            return None
        if len(matches) == 1:
            new = head + matches[0]
            try:
                if (directory / matches[0]).is_dir():
                    new += os.sep
            except OSError:
                pass
            return new
        lcp = os.path.commonprefix(matches)
        new = head + lcp
        return new if len(new) > len(text) else None

    def _confirm(self, title: str, message: str) -> bool:
        h, w = self.scr.getmaxyx()
        lines = wrap_text(message, 60)
        box_w = min(max(len(title) + 4, max((len(l) for l in lines), default=0) + 8, 44), max(w - 4, 20))
        box_h = len(lines) + 5
        x0 = max(1, (w - box_w) // 2)
        y0 = max(1, (h - box_h) // 2)
        result = False
        while True:
            self._draw()
            self._box(y0, x0, y0 + box_h, x0 + box_w, title, curses.A_BOLD)
            for i, ln in enumerate(lines):
                self._put(y0 + 1 + i, x0 + 2, ln[: box_w - 4])
            self._put(y0 + box_h - 2, x0 + 2, "[y]es   [n]o", curses.A_BOLD)
            self.scr.refresh()
            try:
                ch = self._read_key()
            except KeyboardInterrupt:
                break
            if ch in (curses.KEY_RESIZE, curses.KEY_MOUSE):
                continue
            if ch in ("y", "Y"):
                result = True
                break
            if ch in ("n", "N", "\x1b", "\x03"):
                result = False
                break
        return result

    def _alert(self, title: str, message: str):
        lines = wrap_text(message, 60)
        if len(lines) <= 8:
            h, w = self.scr.getmaxyx()
            box_w = min(max(len(title) + 4, max((len(l) for l in lines), default=0) + 8, 40), max(w - 4, 20))
            box_h = len(lines) + 5
            x0 = max(1, (w - box_w) // 2)
            y0 = max(1, (h - box_h) // 2)
            while True:
                self._draw()
                self._box(y0, x0, y0 + box_h, x0 + box_w, title, curses.A_BOLD | self.C(3))
                for i, ln in enumerate(lines):
                    self._put(y0 + 1 + i, x0 + 2, ln[: box_w - 4])
                self._put(y0 + box_h - 2, x0 + 2, "[Enter/q/Esc] close", curses.A_DIM)
                self.scr.refresh()
                try:
                    ch = self._read_key()
                except KeyboardInterrupt:
                    break
                if ch in ("\n", "\r", "q", "Q", "\x1b", "\x03"):
                    break
        else:
            self._show_text(title, [(ln, None) for ln in lines])

    def _choose(self, title: str, message: str, options: List[tuple]) -> Optional[str]:
        """Small key-choice dialog. options is a list of (key_char, label)."""
        h, w = self.scr.getmaxyx()
        box_w = min(
            max(len(title) + 4, max((len(k) + len(l) for k, l in options), default=0) + 8, 40),
            max(w - 4, 20),
        )
        box_h = len(options) + 5
        x0 = max(1, (w - box_w) // 2)
        y0 = max(1, (h - box_h) // 2)
        result = None
        while True:
            self._draw()
            self._box(y0, x0, y0 + box_h, x0 + box_w, title, curses.A_BOLD)
            self._put(y0 + 1, x0 + 2, message[: box_w - 4], curses.A_DIM)
            for i, (key, label) in enumerate(options):
                self._put(y0 + 2 + i, x0 + 2, f"[{key}] {label}"[: box_w - 4])
            self.scr.refresh()
            try:
                ch = self._read_key()
            except KeyboardInterrupt:
                break
            if ch in (curses.KEY_RESIZE, curses.KEY_MOUSE):
                continue
            for key, _label in options:
                if ch in (key, key.upper()):
                    result = key
                    break
            if result is not None or ch in ("\x1b", "\x03"):
                break
        return result

    def _choose_type(self, initial: str = "System") -> Optional[str]:
        """Scrollable list of root message types. Returns the chosen name or None."""
        keys = list(self.type_registry)
        idx = keys.index(initial) if initial in keys else 0
        top = max(0, idx - 3)
        result = None
        while True:
            self._draw()
            h, w = self.scr.getmaxyx()
            box_w = min(48, max(w - 4, 20))
            vis = max(4, min(len(keys), h - 8))
            box_h = vis + 5
            x0 = max(1, (w - box_w) // 2)
            y0 = max(1, (h - box_h) // 2)
            if idx < top:
                top = idx
            if idx >= top + vis:
                top = idx - vis + 1
            self._box(y0, x0, y0 + box_h, x0 + box_w, "Choose root message type", curses.A_BOLD)
            for i in range(vis):
                k_i = top + i
                if k_i >= len(keys):
                    break
                attr = curses.A_REVERSE if k_i == idx else 0
                self._put(y0 + 1 + i, x0 + 2, f"{keys[k_i]:<36}"[: box_w - 4], attr)
            self._put(y0 + box_h - 2, x0 + 2, "Up/Down move  Enter OK  Esc cancel", curses.A_DIM)
            self.scr.refresh()
            try:
                ch = self._read_key()
            except KeyboardInterrupt:
                break
            if ch in (curses.KEY_RESIZE, curses.KEY_MOUSE):
                continue
            if ch in (curses.KEY_UP, "k"):
                idx = max(0, idx - 1)
            elif ch in (curses.KEY_DOWN, "j"):
                idx = min(len(keys) - 1, idx + 1)
            elif ch in ("\n", "\r", curses.KEY_ENTER):
                result = keys[idx]
                break
            elif ch in ("\x1b", "\x03"):
                break
            elif isinstance(ch, str) and len(ch) == 1 and ch.isalpha():
                for j in range(len(keys)):
                    if keys[j].lower().startswith(ch.lower()):
                        idx = j
                        break
        return result

    def _show_text(self, title: str, entries: List):
        """Full-screen scrollable text view. entries: str or (str, tag)."""
        top = 0
        while True:
            h, w = self.scr.getmaxyx()
            self.scr.erase()
            self._box(0, 0, h - 1, w - 1, title, curses.A_BOLD | self.C(2))
            last = min(len(entries), h - 3)
            for i in range(top, last):
                entry = entries[i]
                if isinstance(entry, tuple):
                    text, tag = entry
                else:
                    text, tag = entry, None
                self._put(i + 1, 2, text[: max(0, w - 4)], self._tag_attr(tag))
            hint = "PgUp/PgDn or Up/Down scroll   q/Esc close"
            self._put(h - 2, 2, hint[: max(0, w - 4)], curses.A_DIM)
            self.scr.refresh()
            try:
                ch = self._read_key()
            except KeyboardInterrupt:
                break
            if ch in (curses.KEY_RESIZE, curses.KEY_MOUSE):
                continue
            page = max(1, h - 4)
            clamp = max(0, len(entries) - (h - 4))
            if ch in (curses.KEY_UP, "k"):
                top = max(0, top - 1)
            elif ch in (curses.KEY_DOWN, "j"):
                top = min(clamp, top + 1)
            elif ch == curses.KEY_PPAGE:
                top = max(0, top - page)
            elif ch == curses.KEY_NPAGE:
                top = min(clamp, top + page)
            elif ch == curses.KEY_HOME:
                top = 0
            elif ch == curses.KEY_END:
                top = clamp
            elif ch in ("q", "Q", "\x1b", "\x03"):
                break

    def _edit_multiline(self, initial: str) -> Optional[str]:
        """Simple multi-line text editor for long strings. Ctrl-S saves, Esc cancels."""
        lines = str(initial).split("\n")
        row = 0
        col = 0
        scroll = 0
        result = None
        try:
            curses.curs_set(1)
        except curses.error:
            pass

        while True:
            self._draw()
            h, w = self.scr.getmaxyx()
            longest = max((len(l) for l in lines), default=0)
            box_w = min(max(56, longest + 4), max(w - 2, 30))
            box_h = min(max(10, len(lines) + 4), max(h - 2, 12))
            x0 = max(1, (w - box_w) // 2)
            y0 = max(1, (h - box_h) // 2)
            vis_h = box_h - 4
            if row < scroll:
                scroll = row
            if row >= scroll + vis_h:
                scroll = row - vis_h + 1

            self._box(y0, x0, y0 + box_h, x0 + box_w, "Edit text", curses.A_BOLD)
            for i in range(vis_h):
                li = scroll + i
                if li >= len(lines):
                    break
                text = lines[li]
                y = y0 + 1 + i
                if li == row:
                    self._put(y, x0 + 2, text[:col][: box_w - 4])
                    cursor_col = min(x0 + 2 + col, x0 + box_w - 3)
                    ch_under = text[col] if col < len(text) else " "
                    try:
                        self.scr.addch(y, cursor_col, ch_under, curses.A_REVERSE)
                    except curses.error:
                        pass
                    self._put(y, cursor_col + 1, text[col + 1:])
                else:
                    self._put(y, x0 + 2, text[: box_w - 4])
            footer = f"{len(lines)} lines   [Enter] newline  [Ctrl-S] save  [Esc] cancel"
            self._put(y0 + box_h - 2, x0 + 2, footer[: box_w - 4], curses.A_DIM)
            self.scr.refresh()

            try:
                ch = self._read_key()
            except KeyboardInterrupt:
                break
            if ch in (curses.KEY_RESIZE, curses.KEY_MOUSE):
                continue
            if ch in ("\n", "\r", curses.KEY_ENTER):
                before, after = lines[row][:col], lines[row][col:]
                lines[row] = before
                lines.insert(row + 1, after)
                row += 1
                col = 0
            elif ch in ("\x7f", "\b", curses.KEY_BACKSPACE):
                if col > 0:
                    lines[row] = lines[row][:col - 1] + lines[row][col:]
                    col -= 1
                elif row > 0:
                    col = len(lines[row - 1])
                    lines[row - 1] += lines.pop(row)
                    row -= 1
            elif ch == curses.KEY_LEFT:
                if col > 0:
                    col -= 1
                elif row > 0:
                    row -= 1
                    col = len(lines[row])
            elif ch == curses.KEY_RIGHT:
                if col < len(lines[row]):
                    col += 1
                elif row < len(lines) - 1:
                    row += 1
                    col = 0
            elif ch == curses.KEY_UP:
                if row > 0:
                    row -= 1
                    col = min(col, len(lines[row]))
            elif ch == curses.KEY_DOWN:
                if row < len(lines) - 1:
                    row += 1
                    col = min(col, len(lines[row]))
            elif ch == curses.KEY_HOME:
                col = 0
            elif ch == curses.KEY_END:
                col = len(lines[row])
            elif ch == curses.KEY_PPAGE:
                scroll = max(0, scroll - vis_h)
            elif ch == curses.KEY_NPAGE:
                scroll += vis_h
            elif ch == "\x13":  # Ctrl-S: save
                result = "\n".join(lines)
                break
            elif ch in ("\x1b", "\x03"):
                break
            elif isinstance(ch, str) and len(ch) == 1 and (ch.isprintable() or ch == " "):
                lines[row] = lines[row][:col] + ch + lines[row][col:]
                col += 1

        try:
            curses.curs_set(0)
        except curses.error:
            pass
        return result

    def _show_help(self):
        entries = [
            ("XCMessages TUI Editor - keyboard reference", "note"),
            ("", None),
            ("Global", "ok"),
            ("  q ............ quit (asks if there are unsaved changes)", None),
            ("  Tab .......... switch focus: field list <-> editor panel", None),
            ("", None),
            ("Field list panel", "ok"),
            ("  Up/Down, k/j .. move selection", None),
            ("  Enter ........ open selected field (messages: navigate in)", None),
            ("  Left/Esc ..... go back one level in the breadcrumb trail", None),
            ("  n ............ new blank message (choose type)", None),
            ("  o ............ open a file (binary protobuf or JSON)", None),
            ("  s ............ save to the loaded path/format", None),
            ("  S / Ctrl-S ... save as... (path + format prompt)", None),
            ("  r ............ scan file dependencies and warnings", None),
            ("  ? ............ this help", None),
            ("", None),
            ("Editor panel - scalar / string fields", "ok"),
            ("  e / Enter .... edit value (multi-line editor for long strings)", None),
            ("  c ............ reset to default value", None),
            ("  o ............ inspect file-like reference (if applicable)", None),
            ("", None),
            ("Editor panel - bool fields", "ok"),
            ("  t / space .... toggle true/false", None),
            ("  c ............ set false", None),
            ("", None),
            ("Editor panel - bytes fields", "ok"),
            ("  l ............ load payload from a file", None),
            ("  s ............ save payload to a file", None),
            ("  c ............ clear payload", None),
            ("", None),
            ("Editor panel - single message fields", "ok"),
            ("  Enter / o .... open (navigate into) the sub-message", None),
            ("  c ............ clear the sub-message", None),
            ("", None),
            ("Editor panel - repeated scalar fields", "ok"),
            ("  Up/Down, k/j .. move value cursor", None),
            ("  e / Enter .... edit value at cursor (index prompt for huge lists)", None),
            ("  a ............ append default value", None),
            ("  d ............ delete value at cursor", None),
            ("  u / n ........ move value up / down", None),
            ("  i ............ import values from a text/CSV file", None),
            ("  x ............ export values to a text file", None),
            ("  C ............ clear all values", None),
            ("  o ............ inspect file-like string at cursor (if applicable)", None),
            ("", None),
            ("Editor panel - repeated message fields", "ok"),
            ("  Up/Down, k/j .. move item cursor", None),
            ("  Enter / o .... open selected item", None),
            ("  a ............ append new item", None),
            ("  d ............ delete selected item", None),
            ("  u / n ........ move item up / down", None),
            ("", None),
            ("All edits apply to the in-memory message immediately;", None),
            ("use s / S to persist them to disk.", None),
        ]
        self._show_text("Help", entries)


# -----------------------------------------------------------------------------
# Entry point.
# -----------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Terminal (curses) editor for Xplicit Computing MESSAGES protobuf files."
    )
    parser.add_argument("file", nargs="?", help="Optional input .xcs/.xcg/.xcm/.xco/.pb/.json file.")
    parser.add_argument(
        "-t",
        "--type",
        default="System",
        help="Root protobuf message type to use for new files and ambiguous opens. Default: System.",
    )
    args = parser.parse_args()

    if not os.environ.get("TERM"):
        print("ERROR: the TERM environment variable is not set.")
        print("This TUI needs a terminal (it works over SSH when TERM is set, e.g. TERM=xterm-256color).")
        sys.exit(1)

    def runner(scr):
        app = XCMessagesTUI(scr, initial_type=args.type, initial_file=args.file)
        app.run()

    try:
        curses.wrapper(runner)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()