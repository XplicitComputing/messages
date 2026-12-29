"""xc-xpress — assemble reports from XC-Messages systems (read-only).

Public API: discover / inventory / build_bundle. It solves no physics and
never writes an input file.
"""
from .discover import discover, iter_nodes
from .inventory import ReportModel, inventory

__version__ = "0.1.0"
__all__ = ["discover", "iter_nodes", "inventory", "ReportModel"]
