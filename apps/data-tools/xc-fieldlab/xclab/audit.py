"""
xclab.audit -- cross-check declared units against the geometry that produced them.

A unit string is a claim; a mesh is evidence. When both are available for the
same quantity, we can test the claim instead of trusting it. This module exists
because real client output has been observed to disagree with itself:

    _geometry_data/0/Area|Normal.xco  declares units="m^2", yet its values
    reproduce -- to 2e-15 -- the nodal accumulation of boundary face-area
    vectors computed from node coordinates taken *as stored* (millimetres).

Either the label or the magnitudes are wrong, and only XC-Operations can say
which. So this module never rewrites anything: it measures, reports, and lets
the caller decide. Every result carries its residual so a false alarm is
visible rather than silent.

Scope is deliberately narrow -- 3-component fields whose dimension is exactly
length^2 (area-like) on a mesh with a boundary surface. Everything else
returns None rather than guessing.
"""

from __future__ import annotations

import numpy as np

from .mesh import Mesh, MeshError
from .fields import Field

# relative residual below which two interpretations are called "the same data"
_MATCH_TOL = 1e-6


def geometry_scale_audit(mesh: Mesh, field: Field) -> dict | None:
    """Test an area-like vector field's magnitudes against the mesh geometry.

    Returns a report dict, or None when the field is not auditable (wrong
    component count, wrong dimension, or no boundary surface to measure).

    The report compares two readings of the same numbers:
      declared -- values are in the units the file claims (SI-converted);
      local    -- values are in the mesh's own length units squared.
    Whichever reproduces the recomputed geometry identifies what was stored.
    """
    if field.components != 3 or mesh.ndim != 3:
        return None
    dims = field.units.dims
    if set(dims) != {"m"} or abs(dims.get("m", 0.0) - 2.0) > 1e-12:
        return None                                    # not an area-like quantity

    try:
        faces, area_si = mesh.boundary_faces()         # [m^2], outward
    except MeshError:
        return None
    if not len(faces):
        return None

    area_si = np.asarray(area_si, dtype=np.float64)   # [m^2]
    m_per_unit = mesh.m_per_unit                      # [m per local unit]
    area_local = area_si / (m_per_unit ** 2)          # [local unit^2]

    n_nodes = mesh.n_nodes
    acc_declared = np.zeros((n_nodes, 3))             # [m^2] if values are SI
    acc_local = np.zeros((n_nodes, 3))                # [unit^2] if values are local
    for f, a_si, a_lo in zip(faces, area_si, area_local):
        share_d = a_si / len(f)
        share_l = a_lo / len(f)
        np.add.at(acc_declared, f, share_d)
        np.add.at(acc_local, f, share_l)

    v = np.asarray(field.values, dtype=np.float64)    # as stored, (N, 3)
    if v.shape != acc_local.shape:
        return None

    def residual(ref: np.ndarray) -> float:
        scale = max(float(np.linalg.norm(ref)), 1e-300)
        return float(np.linalg.norm(v - ref) / scale)

    res_declared, res_local = residual(acc_declared), residual(acc_local)
    # implied scale factor between stored magnitudes and the SI reading
    denom = max(float(np.linalg.norm(acc_declared)), 1e-300)
    implied = float(np.linalg.norm(v) / denom)

    if res_local <= _MATCH_TOL < res_declared:
        verdict = "local_units"
        note = (f"{field.name}: magnitudes match geometry in local units squared "
                f"(residual {res_local:.2e}); declared '{field.units.to_string()}' "
                f"implies SI -- values are larger than declared by ~{implied:.6g}")
    elif res_declared <= _MATCH_TOL:
        verdict = "declared_si"
        note = f"{field.name}: magnitudes agree with the declared '{field.units.to_string()}' (SI)"
    else:
        verdict = "unresolved"
        note = (f"{field.name}: neither reading reproduces the geometry "
                f"(declared residual {res_declared:.2e}, local residual {res_local:.2e}); "
                f"face convention may differ")

    return {"verdict": verdict, "note": note,
            "residual_declared_si": res_declared, "residual_local_units": res_local,
            "implied_scale_vs_si": implied,
            "m_per_unit": m_per_unit, "boundary_faces": len(faces)}
