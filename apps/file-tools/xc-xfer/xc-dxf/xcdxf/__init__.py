"""
xcdxf -- DXF interchange as a sibling app of the xc-xfer umbrella.

Shares the umbrella kernel (xctxfer.core for schema views, xctxfer.ledger for fidelity
accounting) and adds one format family: DXF entities, discretised to LINE2 wireframes at
a stated chord tolerance rather than an arbitrary segment count.
"""

import os
import sys

# this file sits at <umbrella>/<sibling>/xcdxf/__init__.py, so the umbrella is two up
_UMBRELLA = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (_UMBRELLA, os.path.join(_UMBRELLA, "bindings", "python")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from xctxfer.ledger import Ledger  # noqa: E402,F401
from .dxf import (read_dxf, write_dxf, arc_segments, discretise_arc, read_pairs)  # noqa: E402

__version__ = "0.1.0"

__all__ = ["Ledger", "read_dxf", "write_dxf", "arc_segments", "discretise_arc",
           "read_pairs", "__version__"]
