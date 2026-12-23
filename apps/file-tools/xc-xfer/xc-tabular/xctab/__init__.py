"""
xctab -- tabular field interchange as a sibling app of the xc-xfer umbrella.

Shares the umbrella kernel (xctxfer.core for Vector64 views, xctxfer.ledger for
fidelity accounting) and adds one capability: moving solver results between CSV tables
and Messages::Vector64 without transposing components or guessing associations.
"""

import os
import sys

# this file sits at <umbrella>/<sibling>/xctab/__init__.py, so the umbrella is two up
_UMBRELLA = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (_UMBRELLA, os.path.join(_UMBRELLA, "bindings", "python")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from xctxfer.ledger import Ledger  # noqa: E402,F401
from .tabular import (read_csv, write_csv, classify, normalize_units, units_agree,  # noqa: E402
                      AMBIGUOUS, ELEMENT_INDEXED, NODE_INDEXED, SUMMARY)

__version__ = "0.1.0"

__all__ = ["Ledger", "read_csv", "write_csv", "classify", "normalize_units", "units_agree",
           "AMBIGUOUS", "ELEMENT_INDEXED", "NODE_INDEXED", "SUMMARY", "__version__"]
