"""
xctxfer -- CAE data interchange over the open XC-Messages schema.

A terminal-utility layer (XCOMPUTE IEE taxonomy) that moves meshes and nodal
fields between XC-Messages files (*.xcg Topology, *.xco Vector64) and the
open CAE formats of the wider ecosystem: VTK XML UnstructuredGrid (*.vtu),
VTK legacy ASCII (*.vtk), and Gmsh (*.msh 2.2). No physics is solved here;
xctxfer is the interchange hub that lets external tools feed data into the
XCOMPUTE environment (and take results back out) through libxcmessages.
"""

import os
import sys

# make the generated XC-Messages python bindings importable when running
# straight from a source checkout (bindings/python sits beside this package)
_BINDINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "bindings", "python")
if os.path.isdir(_BINDINGS) and _BINDINGS not in sys.path:
    sys.path.insert(0, _BINDINGS)

from .core import (
    write_xcg, read_xcg, write_xco, read_xco,  # noqa: E402
    XferError,
    ElementMapError,
    XC_ELEMENT_NAMES,
    XC_NODE_COUNTS,
    VTK_TYPE_IDS,
    GMSH_TCODES,
    vtk_to_xc,
    gmsht_to_xc,
    xc_to_vtk,
    xc_to_gmsh,
    topo_nodes,
    topo_elements,
    field_values,
    MeshSummary,
    summarize_topology,
)
from .vtu import read_vtu, write_vtu  # noqa: E402
from .vtk import read_vtk, write_vtk  # noqa: E402
from .msh import read_msh, write_msh  # noqa: E402

__version__ = "0.1.0"

__all__ = [
    "XferError", "ElementMapError",
    "XC_ELEMENT_NAMES", "XC_NODE_COUNTS", "VTK_TYPE_IDS", "GMSH_TCODES",
    "vtk_to_xc", "gmsht_to_xc", "xc_to_vtk", "xc_to_gmsh",
    "write_xcg", "read_xcg", "write_xco", "read_xco",
    "topo_nodes", "topo_elements", "field_values", "MeshSummary", "summarize_topology",
    "read_vtu", "write_vtu", "read_vtk", "write_vtk", "read_msh", "write_msh",
    "__version__",
]