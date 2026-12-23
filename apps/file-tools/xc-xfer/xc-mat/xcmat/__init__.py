"""
xcmat -- MATLAB MAT-file interchange as a sibling app of the xc-xfer umbrella.

Shares the umbrella kernel (xctxfer.core for errors, xctxfer.ledger for fidelity accounting)
and adds one format family: MAT v5 numeric arrays, read and written column-major with zlib
compression support, verified against scipy.io.loadmat rather than against this code alone.
"""

import os
import sys

# this file sits at <umbrella>/<sibling>/xcmat/__init__.py, so the umbrella is two up
_UMBRELLA = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (_UMBRELLA, os.path.join(_UMBRELLA, "bindings", "python")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from xctxfer.ledger import Ledger  # noqa: E402,F401
from .mat import read_mat, write_mat  # noqa: E402

__version__ = "0.1.0"

__all__ = ["Ledger", "read_mat", "write_mat", "__version__"]
