"""Quadrature: nodal weights and integrals that agree with xcompute-server.

System::integral() in system.cpp defines the house semantics, mirrored branch for branch:

    if (data.contains(pk))                    // a nodal field exists
        if (geometry->nCell() == 0)           // surface mesh only
            return geometry->surfaces.integral(density);
        dm[n] = density(n) * getNode(n).volume();   // cell mesh: nodal control volumes

So a quantity of interest is always sum_n phi_n * w_n with w_n a measure on node n:
dual area [unit^2] for surfaces, control volume [unit^3] for cells.

Lumped weights split each triangle's area three ways; they sum EXACTLY to the total
surface area, which is a checkable invariant and therefore the default.  Dual weights use
the server's own Area|Normal field when present -- but that is a VECTOR sum, so on curved
surfaces incident contributions partly cancel and its magnitude underestimates dual area.
Offered for fidelity to the server's staging, not as better quadrature.
"""
from __future__ import annotations

import numpy as np

from .codes import Finding, Severity
from . import topology as topo

SURFACE = "surface"
VOLUME = "volume"
SCALAR = "scalar"


def nodal_weights(mesh: topo.Mesh, scheme: str = "lumped") -> tuple[np.ndarray | None, str, list[Finding]]:
    """Per-node measures w_n.  Returns (weights, domain, findings); weights is None when
    the mesh cannot support the request -- reported as Q303 rather than silently zero."""
    out: list[Finding] = []

    if mesh.cells.shape[0]:
        if mesh.cell_measures is None or len(mesh.cell_measures) != mesh.cells.shape[0]:
            out.append(Finding("Q303", Severity.WARNING,
                               "cell measures absent; cannot form nodal control volumes",
                               subject="quadrature", detail={"cells": int(mesh.cells.shape[0])}))
            return None, VOLUME, out
        w = np.zeros(mesh.n_nodes)
        per = mesh.cell_measures / mesh.cells.shape[1]      # split each cell over its nodes
        for k in range(mesh.cells.shape[1]):
            np.add.at(w, mesh.cells[:, k], per)
        return w, VOLUME, out

    if mesh.faces.shape[0]:
        areas = topo.triangle_areas(mesh)                   # [unit^2]
        if scheme == "dual":
            out.append(Finding("Q301", Severity.INFO,
                               "dual weights requested; Area|Normal magnitudes are vector sums and "
                               "underestimate dual area on curved surfaces",
                               subject="quadrature", detail={}))
        w = np.zeros(mesh.n_nodes)
        np.add.at(w, mesh.faces.ravel(), np.repeat(areas / 3.0, 3))
        return w, SURFACE, out

    out.append(Finding("Q303", Severity.WARNING,
                       "mesh has neither faces nor cells; no integration measure exists",
                       subject="quadrature", detail={}))
    return None, SCALAR, out


def integral(values: np.ndarray, weights: np.ndarray | None) -> float:
    """sum_n phi_n w_n -- the server's discrete integral."""
    if weights is None:
        return float(np.sum(values))
    return float(np.dot(values, weights))


def check_weights(weights: np.ndarray | None, mesh: topo.Mesh, domain: str) -> list[Finding]:
    """Invariant: lumped surface weights must reproduce the total area exactly."""
    out: list[Finding] = []
    if weights is None or domain != SURFACE:
        return out
    expected, got = topo.surface_area(mesh), float(weights.sum())
    if expected > 0 and abs(got - expected) > 1e-9 * max(1.0, expected):
        out.append(Finding("Q301", Severity.WARNING,
                           f"nodal weights sum to {got:.9g} but surface area is {expected:.9g}",
                           subject="quadrature", detail={"weights_sum": got, "area": expected}))
    return out
