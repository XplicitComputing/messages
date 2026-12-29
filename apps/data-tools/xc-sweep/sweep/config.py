r"""Application parameters: *.cfg files and Messages::Variables are the same thing.

Conformance source (verified against xc-converge/converge/config.py, spec §5):
  - line regex   ^\s*([A-Za-z_][\w.\-/]*)\s*=\s*(.*?)\s*$   (dotted/dashed/slash keys legal;
                  non-matching lines — including [section] headers — are skipped)
  - whole-line comments start with '#' or ';'
  - inline comments only when whitespace-preceded and the value is unquoted
    (so a path may still contain '#' or ';')
  - type inference follows the literal: true/false -> bool, 42/-7 -> int32,
    3.14/1e-3 -> double, anything else -> string
  - format_cfg writes floats via repr() => exact double round-trip in cfg text

Known ini ambiguity (documented, not "fixed" — conformance beats cleverness): a bare
string value that looks like another literal ("true", "42") re-infers on the next parse.
xc-sweep only generates values it controls (paths, enums, numbers), so this never bites;
tests assert the behavior rather than hide it.

The Variables bridge imports concept_pb2 lazily, exactly as converge does, so every
module here stays importable with stdlib alone (hermetic M0 tests).
"""
from __future__ import annotations

import re
from pathlib import Path

_LINE = re.compile(r"^\s*([A-Za-z_][\w.\-/]*)\s*=\s*(.*?)\s*$")
_INLINE_COMMENT = re.compile(r"\s+[#;].*$")


def infer(text: str):
    """(kind, value) for one cfg literal — the engineer's expectation."""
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


def parse_cfg(text: str) -> dict[str, object]:
    """Read <key>=<value> lines.  Semantics identical to the converge codec."""
    out: dict[str, object] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped[0] in "#;":
            continue
        m = _LINE.match(line)
        if not m:
            continue                      # includes [section] headers — by design (spec §5)
        key, raw = m.group(1), m.group(2).strip()
        if not (raw[:1] in {'"', "'"} and raw[-1:] == raw[:1]):
            raw = _INLINE_COMMENT.sub("", raw).strip()
        _, value = infer(raw)
        out[key] = value
    return out


def parse_cfg_report(text: str):
    """Same as parse_cfg, plus the lines it skipped — for S1xx observability."""
    params, skipped = {}, []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped[0] in "#;":
            continue
        m = _LINE.match(line)
        if not m:
            skipped.append(line)
            continue
        key, raw = m.group(1), m.group(2).strip()
        if not (raw[:1] in {'"', "'"} and raw[-1:] == raw[:1]):
            raw = _INLINE_COMMENT.sub("", raw).strip()
        _, value = infer(raw)
        params[key] = value
    return params, skipped


def format_cfg(params: dict[str, object]) -> str:
    """Write parameters back, preserving order and typing by literal form."""
    lines = []
    for key, value in params.items():
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, float):
            text = repr(value)            # exact double round-trip — why JSONL storage died (D3)
        else:
            text = str(value)
        lines.append(f"{key}={text}")
    return "\n".join(lines) + ("\n" if lines else "")


def load_cfg(path) -> dict[str, object]:
    return parse_cfg(Path(path).read_text())


def save_cfg(path, params: dict[str, object]) -> None:
    Path(path).write_text(format_cfg(params))


# ---- bridge to Messages::Variables (lazy import; stdlib-only until called) ----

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
    """Variables -> parameters; types survive because Variables stores them per bucket."""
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
    """Collect variables from every Script the System carries (script/before/after),
    matching converge's merge order — the reference semantics for override targets."""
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
