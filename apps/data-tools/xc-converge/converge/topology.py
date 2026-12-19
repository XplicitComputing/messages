"""Topology access: arena/packed arrays -> numpy, plus integrity and scale.

spatial_pb2.Elements is a structure-of-arrays with implicit layout: the record count is
fixed by one repeated field (node_indices, three per triangle) and siblings must agree.
Production files have been seen where they do not, so counts are derived, never assumed.

Coordinates are in the system's declared local units; areas [unit^2], volumes [unit^3].
"""
from __future__ import annotations

import math

import numpy as np

from .codes import Finding, Severity


class Mesh:
    """Resolved entity sets of one Topology, in local units."""

    def __init__(self, ndim, coords, faces, cells, n_nodes,
                 face_measures=None, cell_measures=None):
        self.ndim = ndim
        self.coords = coords            # [N, ndim] float64
        self.faces = faces              # [F, 3] int64 or empty
        self.cells = cells              # [C, k] int64 or empty
        self.n_nodes = n_nodes
        self.face_measures = face_measures
        self.cell_measures = cell_measures

    @property
    def has_volume(self) -> bool:
        return self.cells.size > 0

    @property
    def has_surface(self) -> bool:
        return self.faces.size > 0


def _f(msg, name):
    a = getattr(msg, name)
    return np.asarray(a, dtype=np.float64) if len(a) else np.empty(0)


def _i(msg, name):
    a = getattr(msg, name)
    return np.asarray(a, dtype=np.int64) if len(a) else np.empty(0, dtype=np.int64)


def read_topology(topo) -> Mesh:
    coords = _f(topo.nodes, "element_centers").reshape(-1, topo.ndim or 3)
    n_nodes = len(_i(topo.nodes, "node_indices")) or coords.shape[0]

    f_idx = _i(topo.faces, "node_indices")
    faces = f_idx.reshape(-1, 3) if f_idx.size and f_idx.size % 3 == 0 else np.empty((0, 3), np.int64)

    c_types = _i(topo.cells, "element_types")
    c_idx = _i(topo.cells, "node_indices")
    if c_types.size and c_idx.size:
        kinds = np.unique(c_types)
        cells = c_idx.reshape(-1, c_idx.size // kinds.size) if kinds.size == 1 else c_idx
    else:
        cells = np.empty((0, 0), np.int64)

    fm, cm = _f(topo.faces, "element_measures"), _f(topo.cells, "element_measures")
    ndim = topo.ndim or (coords.shape[1] if coords.size else 3)
    return Mesh(ndim, coords, faces, cells, n_nodes,
                fm if fm.size else None, cm if cm.size else None)


def triangle_areas(mesh: Mesh) -> np.ndarray:
    """Triangle areas [unit^2]; exact for planar triangles."""
    if mesh.faces.size == 0:
        return np.empty(0)
    a, b, c = (mesh.coords[mesh.faces[:, k]] for k in range(3))
    return 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)


def nodal_area_normals(mesh: Mesh) -> np.ndarray:
    """Area-weighted nodal normals [unit^2] -- the quantity Area|Normal stores."""
    wn = np.zeros_like(mesh.coords)
    if mesh.faces.size == 0:
        return wn
    a, b, c = (mesh.coords[mesh.faces[:, k]] for k in range(3))
    cr = np.cross(b - a, c - a) / 2.0
    for k in range(3):
        np.add.at(wn, mesh.faces[:, k], cr)
    return wn


def surface_area(mesh: Mesh) -> float:
    """Total surface area [unit^2]; prefers stored measures over recomputation."""
    if mesh.face_measures is not None and len(mesh.face_measures) == mesh.faces.shape[0]:
        return float(mesh.face_measures.sum())
    return float(triangle_areas(mesh).sum())


def characteristic_length(mesh: Mesh) -> tuple[float, str]:
    """Characteristic element size h [local units] and where it came from."""
    if mesh.cell_measures is not None and len(mesh.cell_measures):
        return float(np.median(np.cbrt(mesh.cell_measures))), "Cells.element_measures^(1/3)"

    areas = triangle_areas(mesh) if mesh.face_measures is None else np.asarray(mesh.face_measures)
    if areas.size:
        h = math.sqrt(4.0 / math.sqrt(3.0)) * float(np.median(np.sqrt(areas)))
        src = ("median triangle area -> equilateral equivalent" if mesh.face_measures is None
               else "median face measure -> equilateral equivalent")
        return h, src

    span = float(np.ptp(mesh.coords, axis=0).max()) if mesh.coords.size else 0.0
    return span / math.sqrt(max(1, mesh.n_nodes)), f"domain span / sqrt(N) over {mesh.n_nodes} nodes (proxy)"


def _edge_pairs(mesh: Mesh):
    e = np.concatenate([mesh.faces[:, [0, 1]], mesh.faces[:, [1, 2]], mesh.faces[:, [2, 0]]])
    return np.sort(e, axis=1)


def is_closed(mesh: Mesh) -> bool:
    """True when every edge is shared by exactly two triangles -- a closed manifold."""
    if mesh.faces.size == 0:
        return False
    _, counts = np.unique(_edge_pairs(mesh), axis=0, return_counts=True)
    return bool(np.all(counts == 2))


def audit_topology(topo, mesh: Mesh, name: str = "") -> list[Finding]:
    """Integrity findings T2xx -- structural facts, not quality judgements."""
    out: list[Finding] = []

    if mesh.face_measures is None and mesh.faces.size:
        out.append(Finding("T201", Severity.INFO, "element measures absent; areas recomputed from coordinates",
                           subject=name, detail={"faces": int(mesh.faces.shape[0])}))

    if mesh.faces.size and mesh.coords.size:
        used = np.unique(mesh.faces)
        if used.max() >= mesh.n_nodes:
            out.append(Finding("T204", Severity.ERROR, "face connectivity references nodes outside the node array",
                               subject=name, detail={"max_index": int(used.max()), "n_nodes": mesh.n_nodes}))

        if used.size == mesh.faces.shape[0] * 3 and mesh.n_nodes == used.size:
            out.append(Finding("T202", Severity.INFO, "surface is unwelded; each triangle carries its own vertices",
                               subject=name, detail={"nodes": int(mesh.n_nodes), "faces": int(mesh.faces.shape[0])}))
        elif not mesh.has_volume and is_closed(mesh):
            # Euler's rule holds only for closed manifolds; an open surface (a lifting plane,
            # a tunnel wall, a plate) legitimately has chi != 2.
            edges = np.unique(_edge_pairs(mesh), axis=0).shape[0]
            chi = mesh.n_nodes - edges + mesh.faces.shape[0]
            if abs(chi - 2) > max(2, 0.01 * mesh.faces.shape[0]):
                out.append(Finding("T203", Severity.WARNING,
                                   f"Euler characteristic {chi} deviates from 2 for a closed surface",
                                   subject=name, detail={"chi": int(chi)}))

    ndim = getattr(topo, "ndim", 0) or 0        # tolerate a Mesh built without its message
    if ndim and mesh.coords.size and mesh.coords.shape[1] != ndim:
        out.append(Finding("T205", Severity.WARNING,
                           f"coordinate width {mesh.coords.shape[1]} disagrees with ndim {topo.ndim}",
                           subject=name, detail={}))
    return out
