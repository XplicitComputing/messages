"""
xcobj -- Wavefront OBJ interchange as a sibling app of the xc-xfer umbrella.

Shares the umbrella kernel (xctxfer.core for schema views, xctxfer.surface for
polygon handling, xctxfer.ledger for fidelity accounting) and adds one format: OBJ,
including its group semantics, which is what makes region identity survive here when
it cannot in STL.
"""

import os
import sys

# this file sits at <umbrella>/<sibling>/xcobj/__init__.py, so the umbrella is two up
_UMBRELLA = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (_UMBRELLA, os.path.join(_UMBRELLA, "bindings", "python")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from xctxfer.ledger import Ledger  # noqa: E402,F401
from .obj import read_obj, write_obj, resolve  # noqa: E402,F401

__version__ = "0.1.0"

__all__ = ["Ledger", "read_obj", "write_obj", "resolve", "__version__"]
