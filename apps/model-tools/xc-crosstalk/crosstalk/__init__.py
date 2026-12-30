"""xc-crosstalk: coupling integrity gate for XC-Messages project trees.

Loads an XCS/JSON project tree, checks every declared Coupling against the real
zones of its source and target systems, scores interface readiness, and guides
the user to view, make, and edit couplings within and across systems' regions.
Heavy mapping work stays with xcompute-server; this package only reads,
reduces, and (on explicit request) edits XC files.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Vendored generated bindings live beside the package; make them importable
# without an install step (same convention as xc-converge).
_BINDINGS = Path(__file__).resolve().parent.parent / "bindings" / "python"
if _BINDINGS.is_dir() and str(_BINDINGS) not in sys.path:
    sys.path.insert(0, str(_BINDINGS))

__version__ = "0.1.0"
