"""
xcmeshqa -- mesh quality assurance over the open XC-Messages schema.

A terminal-utility layer (XCOMPUTE IEE taxonomy) that audits a Topology
(*.xcg) for topology integrity and per-element geometric quality, with full
spatial-physical consistency: node coordinates are retained in the file's
local length units while every derived measure (areas, volumes, angles)
is computed in SI. No physics is solved here; xc-meshqa is the pre-solve
gate that stands between interchange (xc-xfer) and the solver.
"""

import os
import sys

# make the generated XC-Messages python bindings importable when running
# straight from a source checkout (bindings/python sits beside this package)
_BINDINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "bindings", "python")
if os.path.isdir(_BINDINGS) and _BINDINGS not in sys.path:
    sys.path.insert(0, _BINDINGS)

from .mesh import (  # noqa: E402
    MeshError,
    load_topology,
    ELEMENT_TYPE_NAMES,
    SUPPORTED_NODE_COUNTS,
    type_name,
    LENGTH_UNIT_FACTORS,
    length_unit_name,
)
from .topology import audit_topology, AuditReport  # noqa: E402
from .quality import element_metrics, MetricTable  # noqa: E402
from .criteria import Criteria, DEFAULT_CRITERIA, evaluate  # noqa: E402
from .report import make_report, write_report, STATUS_NAMES  # noqa: E402

__version__ = "0.1.0"
