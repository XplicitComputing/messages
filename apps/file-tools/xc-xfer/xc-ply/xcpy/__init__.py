"""
xcpy -- Stanford PLY interchange as a sibling app of the xc-xfer umbrella.

Shares the umbrella kernel (xctxfer.core for schema views, xctxfer.surface for polygon
handling, xctxfer.ledger for fidelity accounting) and adds one format family: PLY in its
three encodings, whose self-describing header means less of the conversion is assumption
than any other format here.
"""

import os
import sys

# this file sits at <umbrella>/<sibling>/xcpy/__init__.py, so the umbrella is two up
_UMBRELLA = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (_UMBRELLA, os.path.join(_UMBRELLA, "bindings", "python")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from xctxfer.ledger import Ledger  # noqa: E402,F401
from .ply import read_ply, write_ply, parse_header, PLY_TYPES  # noqa: E402

__version__ = "0.1.0"

__all__ = ["Ledger", "read_ply", "write_ply", "parse_header", "PLY_TYPES", "__version__"]
