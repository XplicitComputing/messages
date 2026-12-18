"""
xclab -- XC-Messages field post-processing & dimensional analysis toolkit.

A terminal-utility layer over the open XC-Messages schema (libxcmessages):
load Topology (*.xcg) and Vector64 (*.xco) data through the generated
bindings, then run CAE post-processing (extrema, gradients, divergence,
curl, surface flux, planar slicing) with full dimensional analysis of the
unit string literals the schema carries.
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
    length_unit_name,
    meters_per_length_unit,
)
from .mesh import (  # noqa: E402
    Mesh,
    MeshError,
    load_topology,
    ELEMENT_TYPE_NAMES,
    SUPPORTED_NODE_COUNTS,
    type_name,
)
from .fields import Field, FieldError, load_field  # noqa: E402
from .analysis import (  # noqa: E402
    AnalysisError,
    FluxResult,
    SliceResult,
    curl,
    divergence,
    face_flux,
    field_stats,
    nodal_gradient,
    slice_field,
)
from .report import STATUS_NAMES, make_report, write_report  # noqa: E402
from .audit import geometry_scale_audit  # noqa: E402
from .session import (  # noqa: E402
    GEOMETRY_SERIES,
    SERIES_DEFAULT,
    Session,
    SessionError,
    SystemNode,
    UnitEvidence,
    discover,
    find_owning_system,
    length_unit_evidence,
    load_system,
    resolve_length_units,
)

__version__ = "0.1.0"

__all__ = [
    "Unit", "UnitsError", "UnitsInconsistencyError", "parse_units",
    "LENGTH_UNIT_NAMES", "LENGTH_UNIT_METERS", "length_unit_name", "meters_per_length_unit",
    "Mesh", "MeshError", "load_topology", "ELEMENT_TYPE_NAMES", "SUPPORTED_NODE_COUNTS", "type_name",
    "Field", "FieldError", "load_field",
    "AnalysisError", "FluxResult", "SliceResult",
    "curl", "divergence", "face_flux", "field_stats", "nodal_gradient", "slice_field",
    "STATUS_NAMES", "make_report", "write_report",
    "geometry_scale_audit",
    "GEOMETRY_SERIES", "SERIES_DEFAULT", "Session", "SessionError", "SystemNode",
    "UnitEvidence", "discover", "find_owning_system", "length_unit_evidence",
    "load_system", "resolve_length_units",
    "__version__",
]