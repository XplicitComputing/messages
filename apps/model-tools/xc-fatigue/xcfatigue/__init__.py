"""xc-fatigue -- fatigue & damage reduction from time-history fields.

Post-solve, pre-certification gate. Solves no physics: rainflow-counts a
stress/strain/load history, corrects for mean stress, applies an explicit
S-N curve, and accumulates Miner damage. The heavy work stays with
xcompute-server; this package only reduces what it produced.
"""
from __future__ import annotations

import os
import sys

_BINDINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "bindings", "python")
if os.path.isdir(_BINDINGS) and _BINDINGS not in sys.path:
    sys.path.insert(0, _BINDINGS)

__version__ = "0.1.0"
