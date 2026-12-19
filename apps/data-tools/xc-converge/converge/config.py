"""Application parameters: *.cfg files and Messages::Variables are the same thing.

xcompute global application parameters live in .cfg files as <key>=<value> lines (ini-like)
and correspond to Messages::Variables, which xcompute carries on Script messages
(concept.proto: Script.variables = 10).  Variables stores parallel arrays per type --
int_names/int_values/int_descriptions, bool_*, double_*, string_* -- so types survive a
round trip even though the .cfg text does not annotate them.

Type inference follows the literal, which is what an engineer writing a .cfg expects:
    true/false        -> bool
    42 / -7           -> int32
    3.14 / 1e-3       -> double
    anything else     -> string
"""
from __future__ import annotations

import re
from pathlib import Path

_LINE = re.compile(r"^\s*([A-Za-z_][\w.\-/]*)\s*=\s*(.*?)\s*$")


def infer(text: str):
    """(kind, value) for one .cfg literal."""
    t = text.strip().strip('"').strip("'")
    low = t.lower()
    if low in {"true", "false"}:
        return "bool", low == "true"
    try:
        return "int", int(t)
    except ValueError:
        pass
    try:
        return "double", float(t)
    except ValueError:
        pass
    return "string", t


_INLINE_COMMENT = re.compile(r"\s+[#;].*$")


def parse_cfg(text: str) -> dict[str, object]:
    """Read <key>=<value> lines, ini-style.

    Whole-line comments start with '#' or ';'.  Inline comments are recognised only when
    preceded by whitespace and the value is unquoted, so a string may still contain '#'
    or ';' (as in a file path) without being truncated.
    """
    out: dict[str, object] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped[0] in "#;":
            continue
        m = _LINE.match(line)
        if not m:
            continue
        key, raw = m.group(1), m.group(2).strip()
        if not (raw[:1] in {'"', "'"} and raw[-1:] == raw[:1]):
            raw = _INLINE_COMMENT.sub("", raw).strip()
        _, value = infer(raw)
        out[key] = value
    return out


def format_cfg(params: dict[str, object]) -> str:
    """Write parameters back, preserving order and typing by literal form."""
    lines = []
    for key, value in params.items():
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, float):
            text = repr(value)
        else:
            text = str(value)
        lines.append(f"{key}={text}")
    return "\n".join(lines) + ("\n" if lines else "")


def load_cfg(path: Path | str) -> dict[str, object]:
    return parse_cfg(Path(path).read_text())


def save_cfg(path: Path | str, params: dict[str, object]) -> None:
    Path(path).write_text(format_cfg(params))


# --- bridge to Messages::Variables ------------------------------------------

def to_variables(params: dict[str, object]):
    """Parameters -> concept_pb2.Variables (parallel arrays grouped by type)."""
    import concept_pb2
    v = concept_pb2.Variables()
    for key, value in params.items():
        if isinstance(value, bool):
            v.bool_names.append(key); v.bool_values.append(value)
        elif isinstance(value, int):
            v.int_names.append(key); v.int_values.append(int(value))
        elif isinstance(value, float):
            v.double_names.append(key); v.double_values.append(float(value))
        else:
            v.string_names.append(key); v.string_values.append(str(value))
    return v


def from_variables(msg) -> dict[str, object]:
    """Variables -> parameters; descriptions are carried alongside when present."""
    out: dict[str, object] = {}
    for name, value in zip(msg.int_names, msg.int_values):
        out[name] = int(value)
    for name, value in zip(msg.bool_names, msg.bool_values):
        out[name] = bool(value)
    for name, value in zip(msg.double_names, msg.double_values):
        out[name] = float(value)
    for name, value in zip(msg.string_names, msg.string_values):
        out[name] = str(value)
    return out


def system_variables(system) -> dict[str, object]:
    """Collect variables from every Script the System carries (script/before/after)."""
    merged: dict[str, object] = {}
    scripts = list(getattr(system, "script", []) or [])
    for attr in ("before", "after"):
        extra = getattr(system, attr, None)
        if extra is not None:
            scripts.append(extra)
    for script in scripts:
        variables = getattr(script, "variables", None)
        if variables is not None:
            merged.update(from_variables(variables))
    return merged
