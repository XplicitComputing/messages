"""xcl.schema -- where bindings live, and what a file extension means.

One module answers two questions the rest of xc-ledger keeps asking: which
generated modules to import (app-local links first, per the repository's
bindings/link_apps.py convention), and which message a given extension holds.
The mapping is not guesswork -- it is the platform's own: *.xcs is a System,
*.xcg a Topology, and xc-xfer writes one Vector64 per field as *.xco.

A .xco that refuses to read as a Vector64 is sniffed against Record64 rather
than rejected outright, because both are legitimate payloads for the extension;
the ambiguity is reported, never silently resolved.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]        # .../apps/evidence/xc-ledger


def _candidate_binding_dirs():
    """Binding directories, most local first: the app's own links, then a checkout."""
    yield APP_ROOT / "bindings" / "python"
    for parent in APP_ROOT.parents:                   # walk out to any messages checkout
        if (parent / "concept.proto").exists():
            yield parent / "bindings" / "python"


def bindings_dir() -> Path | None:
    """The first binding directory that actually holds the canonical modules."""
    for candidate in _candidate_binding_dirs():
        if (candidate / "concept_pb2.py").exists():
            return candidate
    return None


_MODULES: dict[str, object] = {}


def module(stem: str):
    """Import one generated module ('concept', 'spatial', 'vector', 'meta') exactly once."""
    if stem in _MODULES:
        return _MODULES[stem]

    path = bindings_dir()
    if path is None:
        raise ImportError(
            "XC-Messages python bindings not found; run from a messages checkout or "
            "populate apps/evidence/xc-ledger/bindings/python")
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

    import importlib
    mod = importlib.import_module(stem + "_pb2")
    _MODULES[stem] = mod
    return mod


# extension -> (module, message). Platform convention, see module docstring.
EXTENSION_KINDS: dict[str, tuple[str, str]] = {
    ".xcs": ("concept", "System"),
    ".xcg": ("spatial", "Topology"),
    ".xco": ("vector",  "Vector64"),
}

# Payloads tried only when the primary reading comes back empty.
FALLBACK_KINDS: dict[str, tuple[tuple[str, str], ...]] = {
    ".xco": (("vector", "Record64"),),
}


@dataclass(frozen=True)
class Loaded:
    """A parsed artifact plus the identity of how it was read."""

    path: Path
    kind: str                       # message name, e.g. 'System'
    module: str                     # generated module that supplied it
    msg: object
    ambiguous: bool = False         # True when a fallback reading was used


def _populated(msg) -> int:
    """Count set fields -- the evidence that a parse actually found something."""
    return sum(1 for _ in msg.ListFields())


def load(path: str | Path, strict: bool = False) -> Loaded:
    """Parse one XC file into its message, choosing the payload by extension.

    With strict=True an empty or ambiguous read raises instead of being reported;
    callers that gate on validity want the exception, callers that survey a
    directory want the record.
    """
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in EXTENSION_KINDS:
        raise ValueError(f"{p.name}: unknown XC extension {ext!r}")

    stem, name = EXTENSION_KINDS[ext]
    mod = module(stem)
    msg = getattr(mod, name)()
    msg.ParseFromString(p.read_bytes())

    ambiguous = False
    if _populated(msg) == 0:                        # nothing recognised -- try the others
        for f_stem, f_name in FALLBACK_KINDS.get(ext, ()):
            alt_mod = module(f_stem)
            alt = getattr(alt_mod, f_name)()
            alt.ParseFromString(p.read_bytes())
            if _populated(alt) > 0:
                msg, mod, name, ambiguous = alt, alt_mod, f_name, True
                break

    if strict and (ambiguous or _populated(msg) == 0):
        raise ValueError(f"{p.name}: could not read as {EXTENSION_KINDS[ext][1]}")
    return Loaded(path=p, kind=name, module=mod.__name__.removesuffix("_pb2"), msg=msg,
                  ambiguous=ambiguous)


def message_for(ext: str):
    """The message class an extension denotes (or None)."""
    entry = EXTENSION_KINDS.get(ext.lower())
    return getattr(module(entry[0]), entry[1]) if entry else None
