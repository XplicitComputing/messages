"""
xcstl -- STL interchange as a sibling app of the xc-xfer umbrella.

The umbrella owns the schema contract (xctxfer.core), the boundary geometry
(xctxfer.surface) and the fidelity accounting (xctxfer.ledger). This package adds
one format: STL, in both of its encodings. Nothing here re-derives geometry that
the kernel already knows how to do -- a sibling app is a thin, testable adapter,
not a fork of the interchange layer.

Sibling apps live *inside* the umbrella directory so they share one kernel and one
set of generated bindings; the path bootstrap below makes that work when the CLI is
invoked from anywhere.
"""

import os
import sys

# this file sits at <umbrella>/<sibling>/xcstl/__init__.py, so the umbrella is
# two levels up -- getting that wrong yields a confusing ModuleNotFoundError
_UMBRELLA = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (_UMBRELLA, os.path.join(_UMBRELLA, "bindings", "python")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from xctxfer.ledger import Ledger  # noqa: E402,F401  (re-exported for callers)
from .stl import (detect, inspect, read_stl, surface_triangles, weld,  # noqa: E402
                  weld_tolerance, write_stl)

__version__ = "0.1.0"

__all__ = ["Ledger", "detect", "inspect", "read_stl", "write_stl",
           "surface_triangles", "weld", "weld_tolerance", "__version__"]
