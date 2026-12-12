"""
xcmq -- model quality assurance over the open XC-Messages schema.

A terminal-utility layer (XCOMPUTE IEE taxonomy) that audits a System
(*.xcs, concept.proto) for structural integrity, reference resolution,
IEEE-754 sanity, and whole-system dimensional consistency of the unit string
literals the schema carries. No physics is solved here; xc-modelqa is the
pre-solve *model gate* that stands between interchange (xc-xfer) / mesh
gating (xc-meshqa) and xcompute-server, and pairs with xc-fieldlab on the
other side of the run.
"""

import os
import sys

# make the generated XC-Messages python bindings importable when running
# straight from a source checkout (bindings/python sits beside this package)
_BINDINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "bindings", "python")
if os.path.isdir(_BINDINGS) and _BINDINGS not in sys.path:
    sys.path.insert(0, _BINDINGS)

from .units import (  # noqa: E402
    Unit,
    UnitsError,
    UnitsInconsistencyError,
    parse_units,
    LENGTH_UNIT_NAMES,
    LENGTH_UNIT_METERS,
    meters_per_length_unit,
    length_unit_name,
)
from .system import (  # noqa: E402
    SystemError,
    SystemView,
    VectorRef,
    ScriptView,
    ModelView,
    build_view,
    load_system,
    load_topology,
    topology_length_units,
)
from .audit import (  # noqa: E402
    Finding,
    AuditResult,
    SEV_ERROR,
    SEV_WARNING,
    SEV_INFO,
    run_audit,
)
from .report import make_report, write_report, STATUS_NAMES, TOOL_NAME  # noqa: E402

__version__ = "0.1.0"