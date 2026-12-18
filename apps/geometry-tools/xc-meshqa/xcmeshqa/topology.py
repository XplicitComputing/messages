"""
xcmeshqa.topology -- index-level (graph) audit of a QA-ready Mesh.

Pure connectivity analysis: no coordinates are used, so every result here is
exact. The checks:

  out_of_range     elements referencing node indices outside [0, n_nodes)
  duplicate_nodes  elements with repeated node indices (degenerate by index)
  orphan_nodes     nodes referenced by no element
  nonmanifold      edges whose incident cells do not form a single ring
  components       connected components of the element incidence graph
  duplicate_elements  identical connectivities appearing more than once

Non-manifold edge test (3D cell meshes)
---------------------------------------
For each true edge e, let G_e be the graph whose vertices are the cells
incident to e, with an edge between two cells when they share a face that
contains e. A point in the interior of e has a spherical neighborhood whose
link is a circle exactly when G_e is a single cycle (all degrees 2); for two
cells, manifoldness requires them to share such a face. Two disjoint "books"
sharing a spine -- the classic sheet-touching defect -- give G_e with isolated
vertices and are flagged. In a valid hex grid an interior edge has four cells
in a 4-cycle; in a valid tetrahedral mesh the incident tets likewise form a
closed ring, so no false positives arise on conforming meshes.

For 2D face meshes the test reduces to the standard count: an edge shared by
more than two faces is non-manifold (interior edges have two, boundary edges
one).
"""

from __future__ import annotations

import numpy as np

from .mesh import Mesh, SUPPORTED_NODE_COUNTS, type_name

# true-edge masks per element type (same convention as xclab.mesh)
_EDGE_MASKS = {
    2: ((0, 1),),                                   # LINE2
    20: ((0, 1), (1, 2), (2, 0)),                   # TRI3
    24: ((0, 1), (1, 2), (2, 3), (3, 0)),           # QUAD4
    30: ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)),  # TET4
    45: ((0, 1), (1, 2), (2, 3), (3, 0),
         (4, 5), (5, 6), (6, 7), (7, 4),
         (0, 4), (1, 5), (2, 6), (3, 7)),           # HEX8
}

# face masks per cell type (vertex positions; orientation irrelevant here)
_FACE_MASKS = {
    30: ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)),          # TET4
    45: ((0, 1, 2, 3), (4, 5, 6, 7),
         (0, 1, 5, 4), (2, 3, 7, 6),
         (0, 3, 7, 4), (1, 2, 6, 5)),                          # HEX8
}


class AuditReport:
    """Container for the topology audit results."""

    def __init__(self):
        self.out_of_range: list[dict] = []      # {set, index, type, region_id, bad_nodes}
        self.duplicate_nodes: list[dict] = []   # {set, index, type, region_id, conn}
        self.orphan_nodes: list[int] = []
        self.nonmanifold_edges: list[dict] = []  # {edge, cells|faces}
        self.components: dict = {"count": 0, "sizes": []}
        self.duplicate_elements: list[dict] = []  # {set, index, type, count}
        self.notes: list[str] = []

    @property
    def hard_errors(self) -> int:
        return len(self.out_of_range) + len(self.duplicate_nodes)

    @property
    def soft_warnings(self) -> int:
        n = len(self.orphan_nodes) + len(self.nonmanifold_edges) + len(self.duplicate_elements)
        n += max(0, self.components["count"] - 1)
        return n

    def to_dict(self) -> dict:
        return {
            "out_of_range": list(self.out_of_range),
            "duplicate_nodes": list(self.duplicate_nodes),
            "orphan_nodes": list(self.orphan_nodes),
            "nonmanifold_edges": list(self.nonmanifold_edges),
            "components": dict(self.components),
            "duplicate_elements": list(self.duplicate_elements),
            "notes": list(self.notes),
        }


def _element_sets(mesh: Mesh) -> list[tuple[str, np.ndarray, np.ndarray, list[np.ndarray]]]:
    """The element sets present as (name, types, ids, conn-list)."""
    out = []
    if mesh.cell_conn:
        out.append(("cells", mesh.cell_types, mesh.cell_ids, mesh.cell_conn))
    if mesh.face_conn is not None and mesh.face_conn:
        out.append(("faces", mesh.face_types, mesh.face_ids, mesh.face_conn))
    if mesh.edge_conn is not None and mesh.edge_conn:
        out.append(("edges", mesh.edge_types, mesh.edge_ids, mesh.edge_conn))
    return out


def _true_edges(code: int, conn: np.ndarray) -> list[tuple[int, int]]:
    """Undirected node pairs forming the true edges of one element."""
    masks = _EDGE_MASKS.get(int(code))
    if masks is None:
        # unknown type: fall back to all pairs (conservative)
        return [(int(conn[i]), int(conn[j])) for i in range(len(conn))
                for j in range(i + 1, len(conn))]
    out = []
    for i, j in masks:
        a, b = int(conn[i]), int(conn[j])
        out.append((a, b) if a < b else (b, a))
    return out


def audit_topology(mesh: Mesh) -> AuditReport:
    """Run the full index-level audit on a mesh."""
    rep = AuditReport()
    n_nodes = mesh.n_nodes
    sets = _element_sets(mesh)

    used_nodes = np.zeros(n_nodes, dtype=bool)
    seen_conn: dict[tuple, list[int]] = {}
    edge_cells: dict[tuple, list[int]] = {}   # 3D: edge -> incident cell indices
    edge_faces: dict[tuple, list[int]] = {}   # 2D: edge -> incident face indices
    cell_faces: list[set[tuple] | None] = []  # per-cell set of face vertex-tuples

    for name, types, ids, conn in sets:
        is_cell_set = (name == "cells")
        for ei, c in enumerate(conn):
            code = int(types[ei])
            tag = {"set": name, "index": ei, "type": type_name(code), "region_id": int(ids[ei])}

            # -- index-level defects ----------------------------------------- #
            bad = [int(v) for v in c if v < 0 or v >= n_nodes]
            if bad:
                rep.out_of_range.append({**tag, "bad_nodes": bad})
                continue  # unusable for incidence bookkeeping
            if len(set(int(v) for v in c)) < len(c):
                rep.duplicate_nodes.append({**tag, "conn": [int(v) for v in c]})

            used_nodes[c.astype(np.int64)] = True
            key = (name, tuple(sorted(int(v) for v in c)))
            seen_conn.setdefault(key, []).append(ei)

            # -- incidence bookkeeping --------------------------------------- #
            if is_cell_set:
                for e in _true_edges(code, c):
                    edge_cells.setdefault(e, []).append(ei)
                masks = _FACE_MASKS.get(code)
                if masks is not None:
                    cell_faces.append({tuple(sorted(int(c[k]) for k in m)) for m in masks})
                else:
                    cell_faces.append(None)
            elif name == "faces":
                for e in _true_edges(code, c):
                    edge_faces.setdefault(e, []).append(ei)

    # -- duplicate elements (identical connectivity within one set) ---------- #
    for (name, key), idxs in seen_conn.items():
        if len(idxs) > 1:
            rep.duplicate_elements.append(
                {"set": name, "index": idxs[0], "type": type_name(int(sets[[s[0] for s in sets].index(name)][1][idxs[0]])),
                 "count": len(idxs), "indices": idxs[:8]})

    # -- orphan nodes --------------------------------------------------------- #
    rep.orphan_nodes = [int(i) for i in np.flatnonzero(~used_nodes)]

    # -- non-manifold edges ---------------------------------------------------- #
    if edge_cells:
        rep.nonmanifold_edges.extend(_nonmanifold_3d(mesh, edge_cells, cell_faces))
    elif edge_faces:
        for e, fidx in sorted(edge_faces.items()):
            if len(fidx) > 2:
                rep.nonmanifold_edges.append({"edge": list(e), "faces": fidx})

    # -- connected components (BFS over node incidence) ------------------------ #
    adj: dict[int, set[int]] = {}
    for name, types, ids, conn in sets:
        for c in conn:
            if np.any(c < 0) or np.any(c >= n_nodes):
                continue
            cs = [int(v) for v in c]
            for a in cs:
                adj.setdefault(a, set()).update(cs)
    seen: set[int] = set()
    sizes = []
    for start in range(n_nodes):
        if start in seen or start not in adj:
            continue
        stack, comp = [start], {start}
        while stack:
            u = stack.pop()
            for v in adj[u]:
                if v not in comp:
                    comp.add(v)
                    stack.append(v)
        seen |= comp
        sizes.append(len(comp))
    rep.components = {"count": len(sizes), "sizes": sorted(sizes, reverse=True)}
    return rep


def _nonmanifold_3d(mesh: Mesh, edge_cells: dict[tuple, list[int]],
                    cell_faces: list[set[tuple] | None]) -> list[dict]:
    """Link-based non-manifold edge test for 3D cell meshes (see module doc)."""
    bad = []
    # face -> owning cells, restricted to faces that contain a given edge pair
    face_owners: dict[tuple, set[int]] = {}
    for ci, faces in enumerate(cell_faces):
        if faces is None:
            continue
        for f in faces:
            face_owners.setdefault(f, set()).add(ci)

    for e, cells in sorted(edge_cells.items()):
        n = len(cells)
        if n <= 1:
            continue
        # adjacency: cells sharing a face that contains both nodes of e
        neigh: dict[int, set[int]] = {ci: set() for ci in cells}
        for ci in cells:
            for f in cell_faces[ci]:
                if e[0] in f and e[1] in f:
                    for cj in face_owners[f]:
                        if cj != ci:
                            neigh[ci].add(cj)
        ok = (n == 2 and len(neigh[cells[0]]) == 1) or \
             all(len(neigh[ci]) == 2 for ci in cells)
        if not ok:
            bad.append({"edge": list(e), "cells": sorted(cells)})
    return bad
