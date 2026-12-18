"""
xcviz -- 2D/3D visualizer for XC-Messages files (*.xcs / *.xcg / *.xco).

A graphical companion to xc-fieldlab: the same schema loaders (Topology,
Vector64) feed matplotlib renderers and a Tkinter application with iteration
seeking, field/component selection, and post-processing statistics.

Layering:
    units.py   unit strings + length-unit enum -> SI            (vendored)
    mesh.py    Topology *.xcg  -> Mesh                          (vendored)
    fields.py  Vector64 *.xco  -> Field                         (vendored)
    session.py system/geometry sessions, iteration discovery
    stats.py   descriptive statistics + per-iteration series
    clip.py    crinkle clip predicates (plane / box), SI meters
    style.py   chart typography (-30% font scale)
    render3d / render2d   matplotlib draw routines (backend-agnostic)
    app.py     Tkinter GUI shell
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
from . import style  # noqa: E402

# matplotlib artists capture font sizes at creation time, so typography must
# be installed before any figure/artist exists: importing the package is that
# moment. Render entry points re-apply idempotently as a backstop.
style.apply()

__version__ = "0.9.5"

__all__ = [
    "Unit", "parse_units", "length_unit_name", "meters_per_length_unit",
    "Mesh", "MeshError", "load_topology", "type_name",
    "Field", "FieldError", "load_field",
    "Session", "SessionError", "open_session",
    "SYSTEM_DATA_DIR", "GEOMETRY_DATA_DIR",
    "summarize", "component_values", "series_table", "global_range", "METRICS",
    "ClipError", "ClipPlane", "ClipBox", "ClipSet", "AXES", "style",
    "__version__",
]
