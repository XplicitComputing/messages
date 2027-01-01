"""xcl.cfg -- flat key=value configuration in the platform's *.cfg dialect.

XCOMPUTE apps read and write `*.cfg` files: an .ini shape stripped of its
sections, with no whitespace permitted on either side of the separator. The
schema already acknowledges this dialect -- concept.proto declares Variables
"compatible with xcompute *.cfg files via machinery defined in
config.hpp/config.cpp" -- so a cfg file and a Variables message are two views
of one flat, typed namespace.

Because sections were removed, hierarchy must live inside the key: dotted keys
(`gate.mesh.required=true`) carry the grouping that .ini headers used to carry.
Nothing here reorders or reformats a user's file; reading preserves order so an
edit-in-place round trip is byte-stable for untouched lines.

Findings follow platform Status semantics -- 0 Complete, 3 Warning -- because a
cfg that parses but violates the dialect (a space beside '=', a repeated key)
is worth reporting without being fatal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

# A cfg line is `key=value` with no spaces hugging the separator. Whitespace at
# the outer edges of a line is tolerated; whitespace touching '=' is not.
_LINE = re.compile(r"^(?P<key>[^=\s][^=]*?)=(?P<value>.*)$")
_SPACED_KEY = re.compile(r"\s+$")            # trailing space before '='
_COMMENT_STARTERS = ("#", ";")               # full-line comments only


@dataclass(frozen=True)
class Finding:
    """One dialect violation, addressed by line so a report can point at it."""

    code: str          # C1xx -- stable identifiers for regression tests
    line: int          # 1-based; 0 when the finding is not about a specific line
    message: str


@dataclass
class Entry:
    """A single key=value pair, kept in file order and as-written text."""

    key: str
    value: str
    raw_value: str     # exactly what followed '=', before any interpretation
    line: int


@dataclass
class Config:
    """A parsed cfg document: ordered entries plus the findings that parsing raised.

    Lookup is by exact key. Typed accessors interpret text on demand rather than
    coercing at parse time, so an unreadable value surfaces where it is used --
    with the key named -- instead of failing the whole file over one bad number.
    """

    path: Path | None = None
    lines: list[str] = field(default_factory=list)   # raw source of truth, comments included
    entries: list[Entry] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    # ---- lookup ----------------------------------------------------------
    def keys(self) -> Iterator[str]:
        return (e.key for e in self.entries)

    def get(self, key: str, default: str | None = None) -> str | None:
        """Last write wins, matching the usual cfg reader; duplicates are flagged."""
        found = [e.value for e in self.entries if e.key == key]
        return found[-1] if found else default

    def get_string(self, key: str, default: str = "") -> str:
        return self.get(key, default) or default

    def get_int(self, key: str, default: int = 0) -> int:
        raw = self.get(key)
        if raw is None or raw == "":
            return default
        try:
            return int(raw, 0)          # 0x / 0o prefixes honoured
        except ValueError:
            self.findings.append(Finding("C120", 0, f"{key}: not an integer ({raw!r})"))
            return default

    def get_double(self, key: str, default: float = 0.0) -> float:
        raw = self.get(key)
        if raw is None or raw == "":
            return default
        try:
            return float(raw)
        except ValueError:
            self.findings.append(Finding("C121", 0, f"{key}: not a number ({raw!r})"))
            return default

    def get_bool(self, key: str, default: bool = False) -> bool:
        raw = (self.get(key) or "").strip().lower()
        if raw in ("1", "true", "yes", "on"):
            return True
        if raw in ("0", "false", "no", "off"):
            return False
        self.findings.append(Finding("C122", 0, f"{key}: not a boolean ({raw!r})"))
        return default

    def prefix(self, dotted: str) -> dict[str, str]:
        """Everything below a dotted namespace, with that namespace stripped."""
        head = dotted + "."
        return {e.key[len(head):]: e.value for e in self.entries if e.key.startswith(head)}

    # ---- writing ---------------------------------------------------------
    def set(self, key: str, value: object) -> None:
        """Set or replace a key in place; append only when the key is new."""
        text = _render(value)
        for i, e in enumerate(self.entries):
            if e.key == key and e.line:              # rewrite the original source line
                self.lines[e.line - 1] = f"{key}={text}"
                self.entries[i] = Entry(key, text, text, e.line)
                return
        self.entries.append(Entry(key, text, text, 0))
        self.lines.append(f"{key}={text}")

    def dump(self) -> str:
        """Serialise the raw lines back out -- byte-stable for untouched content.

        A provenance tool has no business restyling someone else's configuration,
        so comments, blank lines and ordering all survive a read-modify-write cycle.
        """
        if not self.lines:
            return ""
        return "\n".join(self.lines) + "\n"

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.write_text(self.dump(), encoding="utf-8")
        self.path = p
        return p


def _render(value: object) -> str:
    """Render a Python value as cfg text -- booleans lower-case, floats plain."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    return str(value)


# ------------------------------------------------------------------ parsing
def parse(text: str, path: Path | None = None) -> Config:
    """Parse cfg text into a Config, recording dialect violations as findings."""
    cfg = Config(path=path)
    seen: dict[str, int] = {}

    for lineno, raw in enumerate(text.splitlines(), start=1):
        cfg.lines.append(raw)                        # every source line is retained
        line = raw.strip()
        if not line or line.startswith(_COMMENT_STARTERS):
            continue

        m = _LINE.match(line)
        if not m:
            cfg.findings.append(Finding("C100", lineno, f"not a key=value pair: {raw!r}"))
            continue

        key, value = m.group("key"), m.group("value")
        # The dialect forbids whitespace immediately around '='; the reader is
        # forgiving, the report is not. Trimming keeps behaviour predictable.
        if _SPACED_KEY.search(key):
            cfg.findings.append(Finding("C101", lineno, f"space before '=' in {raw!r}"))
            key = key.rstrip()
        if value[:1] == " ":
            cfg.findings.append(Finding("C102", lineno, f"space after '=' in {raw!r}"))
            value = value.lstrip()

        if not key:
            cfg.findings.append(Finding("C103", lineno, f"empty key in {raw!r}"))
            continue
        if key in seen:
            cfg.findings.append(
                Finding("C110", lineno, f"duplicate key '{key}' (first at line {seen[key]})"))
        seen.setdefault(key, lineno)

        cfg.entries.append(Entry(key, value, m.group("value"), lineno))

    return cfg


def load(path: str | Path) -> Config:
    """Read a *.cfg file from disk."""
    p = Path(path)
    return parse(p.read_text(encoding="utf-8"), path=p)


def to_variables(cfg: Config):
    """Project a cfg onto concept.proto's Variables message -- the schema's own view.

    Keys are sorted within each type family so the projection is deterministic and
    diffable, which matters more than preserving file order for a derived artifact.
    Integers land in the int family (clamped to int32 as the schema requires),
    anything unambiguous-numeric in double, everything else stays a string.
    """
    from . import schema                                 # app-local bindings, house convention
    Variables = schema.module("concept").Variables

    v = Variables()
    for key in sorted(cfg.keys()):
        raw = cfg.get(key) or ""
        try:
            iv = int(raw, 0)
            if -2**31 <= iv < 2**31:
                v.int_names.append(key); v.int_values.append(iv); continue
        except ValueError:
            pass
        try:
            dv = float(raw)
            v.double_names.append(key); v.double_values.append(dv); continue
        except ValueError:
            pass
        v.string_names.append(key); v.string_values.append(raw)
    return v


def from_variables(v) -> Config:
    """Inverse projection: Variables message back to cfg text (ints, doubles, strings)."""
    cfg = Config()
    for name, value in zip(v.int_names, v.int_values):
        cfg.set(name, int(value))
    for name, value in zip(v.double_names, v.double_values):
        cfg.set(name, float(value))
    for name, value in zip(v.string_names, v.string_values):
        cfg.set(name, str(value))
    return cfg
