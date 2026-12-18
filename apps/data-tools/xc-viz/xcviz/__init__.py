"""
xcviz -- WebGL visualizer for XC-Messages files (*.xcs / *.xcg / *.xco).

A graphical companion to xc-fieldlab: the same schema loaders (Topology,
Vector64) feed a Python backend that serves typed-array blobs over HTTP, and
a zero-dependency browser frontend renders them with WebGL2 -- iteration
seeking, field/component selection, GPU crinkle clipping, region filtering
and post-processing statistics.

Layering:
    units.py   unit strings + length-unit enum -> SI            (vendored)
    mesh.py    Topology *.xcg  -> Mesh                          (vendored)
    fields.py  Vector64 *.xco  -> Field                         (vendored)
    session.py system/geometry sessions, iteration discovery
    stats.py   descriptive statistics + per-iteration series
    clip.py    crinkle clip predicates (plane / box), SI meters
    theme.py   light/dark palette tokens (served to the web css)
    style_bits.py  xcompute-client style.h bitfield port
    gpu_shaders.py client-derived GLSL ES 3.00 -- single source, served via /api/env
    api.py     session registry + JSON/binary payload builders
    server.py  stdlib HTTP surface for the web/ frontend

The presentation layer lives in ../web (ES modules + WebGL2); this package is
the backend: schema decoding, SI conversions and statistics only.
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
    Unit, parse_units, length_unit_name, meters_per_length_unit,
)
from .mesh import Mesh, MeshError, load_topology, type_name  # noqa: E402
from .fields import Field, FieldError, load_field  # noqa: E402
from .session import (  # noqa: E402
    Session, SessionError, open_session,
    SYSTEM_DATA_DIR, GEOMETRY_DATA_DIR,
)
from .stats import (  # noqa: E402
    summarize, component_values, series_table, global_range, METRICS,
)
from .clip import ClipError, ClipPlane, ClipBox, ClipSet, AXES  # noqa: E402
from . import theme  # noqa: E402

__version__ = "1.0.0"

__all__ = [
    "Unit", "parse_units", "length_unit_name", "meters_per_length_unit",
    "Mesh", "MeshError", "load_topology", "type_name",
    "Field", "FieldError", "load_field",
    "Session", "SessionError", "open_session",
    "SYSTEM_DATA_DIR", "GEOMETRY_DATA_DIR",
    "summarize", "component_values", "series_table", "global_range", "METRICS",
    "ClipError", "ClipPlane", "ClipBox", "ClipSet", "AXES", "theme",
    "__version__",
]
