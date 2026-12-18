"""
xcmeshqa.samples -- reference meshes with known quality.

Each builder returns (nodes, elements): nodes is an (N, 3) float array in the
file's local units and elements a list of (type_code, [node indices]) pairs.
The expected metric values are derived analytically (see README "Sample
data") so that the demo can verify the pipeline against exact numbers.
"""

from __future__ import annotations

import numpy as np

# element type codes (xcompute-server common/element_types.h)
NODE1, LINE2, TRI3, QUAD4, TET4, HEX8 = 1, 2, 20, 24, 30, 45


def _cube_nodes(origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
                size: tuple[float, float, float] = (1.0, 1.0, 1.0)) -> np.ndarray:
    """Eight cube corners in the house ordering: bottom face CCW seen from
    above, top face directly above (the ordering implied by the standard
    HEX8 face masks)."""
    ox, oy, oz = origin
    sx, sy, sz = size
    return np.array([
        [ox,     oy,     oz],
        [ox + sx, oy,     oz],
        [ox + sx, oy + sy, oz],
        [ox,     oy + sy, oz],
        [ox,     oy,     oz + sz],
        [ox + sx, oy,     oz + sz],
        [ox + sx, oy + sy, oz + sz],
        [ox,     oy + sy, oz + sz],
    ])


def unit_hex() -> tuple[np.ndarray, list]:
    """One unit cube. Every metric is exactly ideal: volume 1 m^3, jacobian
    ratio 1, skewness 0, warp 0, aspect ratio 1, all angles 90 deg."""
    nodes = _cube_nodes()
    return nodes, [(HEX8, [0, 1, 2, 3, 4, 5, 6, 7])]


def grid_hex(n: int = 4) -> tuple[np.ndarray, list]:
    """Uniform n x n x n hex grid on the unit cube. Every cell is a perfect
    cube of side 1/n; total volume is exactly 1 m^3."""
    s = n + 1
    nodes = np.array([[i / n, j / n, k / n] for k in range(s) for j in range(s)
                      for i in range(s)])

    def idx(i: int, j: int, k: int) -> int:
        return k * s * s + j * s + i

    elements = []
    for k in range(n):
        for j in range(n):
            for i in range(n):
                b = idx(i, j, k)
                elements.append((HEX8, [b, b + 1, b + s + 1, b + s,
                                        b + s * s, b + s * s + 1, b + s * s + s + 1,
                                        b + s * s + s]))
    return nodes, elements


def shear_hex(s: float = 2.0) -> tuple[np.ndarray, list]:
    """Two unit hexes side by side along x; the top face is sheared by (s,0,0).

    Each cell is a parallelepiped, so its trilinear map is affine and the
    jacobian ratio is exactly 1. The y-normal faces are parallelograms with
    corner angles theta = atan2(1, s) and 180 - theta (equiangle skewness
    (90 - theta_deg)/90); the cell's min/max dihedral angles are theta and
    180 - theta; the x-normal faces stay rectangles.
    """
    # 2 x 1 x 1 grid of unit cells on [0,2] x [0,1] x [0,1]; idx = k*6 + j*3 + i
    nodes = np.array([[i, j, k] for k in range(2) for j in range(2)
                      for i in range(3)], dtype=np.float64)
    elements = []
    for i in range(2):
        b = i  # idx(i, 0, 0)
        elements.append((HEX8, [b, b + 1, b + 4, b + 3,
                                b + 6, b + 7, b + 10, b + 9]))
    nodes[6:, 0] += s  # top layer (k=1): indices 6..11
    return nodes, elements


def taper_hex(t: float = 0.5) -> tuple[np.ndarray, list]:
    """One hex whose top face is shrunk by fraction t in x (centered).

    Analytic values for the trilinear map (see README): the two y-normal
    faces are trapezoids with taper t/(2 - t); det J = 1/8 (1 + b + (b - 1)
    zeta) with b = 1 - t/2, so jacobian ratio = b/2 and volume = (1 + b)/2
    exactly. For t = 0.5: taper 1/3, jacobian ratio 0.75, volume 0.875 m^3.
    """
    a, b = t / 2.0, 1.0 - t / 2.0
    nodes = np.array([
        [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1.0, 0.0], [0.0, 1.0, 0.0],
        [a, 0.0, 1.0], [b, 0.0, 1.0], [b, 1.0, 1.0], [a, 1.0, 1.0],
    ])
    return nodes, [(HEX8, [0, 1, 2, 3, 4, 5, 6, 7])]


def warp_hex(h: float = 0.25) -> tuple[np.ndarray, list]:
    """Unit cube with the (1, 1) top corner lifted by h. The top face warps;
    the larger diagonal split gives warp_deg = arccos(1 / (1 + h^2))... for
    h = 0.25 that is ~19.65 deg (> the 15 deg default limit)."""
    nodes, elements = unit_hex()
    nodes[6, 2] += h
    return nodes, elements


def taper_quad(t: float = 0.5) -> tuple[np.ndarray, list]:
    """Trapezoid QUAD4 in the z=0 plane: bottom edge 1, top edge 1-t (centered).

    Analytic expectations (t = 0.5):
      area            = (1 + (1-t))/2 * 1 = 0.75 m^2
      taper           = t/(2-t) = 1/3   (HyperMesh definition, exact)
      jacobian_ratio  = 0.5             (det J: 0.25 at the bottom corners,
                                         0.125 at the top -- derived from the
                                         bilinear map, exact)
      min_angle       = atan(1/(t/2)) = atan(4) deg; max_angle = 180 - that
    """
    a, b = t / 2.0, 1.0 - t / 2.0
    nodes = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0],
                      [b, 1.0, 0.0], [a, 1.0, 0.0]])
    return nodes, [(QUAD4, [0, 1, 2, 3])]


def sliver_tet() -> tuple[np.ndarray, list]:
    """A tet with a near-collinear base: (0,0,0), (1,0,0), (0.02,0.02,0),
    (0,0,1). The base face has a ~134 deg corner, so the equiangle skewness
    exceeds 0.6 and the min-angle criterion is violated."""
    nodes = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0],
                      [0.02, 0.02, 0.0], [0.0, 0.0, 1.0]])
    return nodes, [(TET4, [0, 1, 2, 3])]


def inverted_hex() -> tuple[np.ndarray, list]:
    """Unit cube with two adjacent bottom nodes swapped: the trilinear map
    folds (det J changes sign between corners) -- a hard defect."""
    nodes = _cube_nodes()
    return nodes, [(HEX8, [0, 2, 1, 3, 4, 5, 6, 7])]


def disconnected() -> tuple[np.ndarray, list]:
    """Two unit cubes separated by a gap (two connected components) plus two
    orphan nodes that no element references."""
    a = _cube_nodes((0.0, 0.0, 0.0))
    b = _cube_nodes((3.0, 0.0, 0.0))
    orphans = np.array([[10.0, 0.0, 0.0], [11.0, 0.0, 0.0]])
    nodes = np.vstack([a, b, orphans])
    return nodes, [(HEX8, [0, 1, 2, 3, 4, 5, 6, 7]),
                   (HEX8, [8, 9, 10, 11, 12, 13, 14, 15])]


def nonmanifold() -> tuple[np.ndarray, list]:
    """Three unit cubes meeting along a single common edge: A = [0,1]^3,
    B = [1,2]x[0,1]x[0,1], C = [1,2]x[0,1]x[1,2]. The shared edge
    (1,0,1)-(1,1,1) is incident to three cells whose adjacency graph is the
    path A-B-C (A and C share no face containing it) -- non-manifold.
    """
    a = _cube_nodes((0.0, 0.0, 0.0))
    b = _cube_nodes((1.0, 0.0, 0.0))
    c = _cube_nodes((1.0, 0.0, 1.0))
    # deduplicate nodes by coordinate
    uniq: dict[tuple, int] = {}
    nodes: list[list[float]] = []

    def nid(p) -> int:
        key = tuple(float(v) for v in p)
        if key not in uniq:
            uniq[key] = len(nodes)
            nodes.append(list(key))
        return uniq[key]

    elements = []
    for cube in (a, b, c):
        conn = [nid(p) for p in cube]
        elements.append((HEX8, conn))
    return np.array(nodes), elements


def bad_indices() -> tuple[np.ndarray, list]:
    """Unit cube plus a second cell that references node 999 (out of range).
    The loader must not crash; the audit must flag the element."""
    nodes = _cube_nodes()
    return nodes, [(HEX8, [0, 1, 2, 3, 4, 5, 6, 7]),
                   (HEX8, [0, 1, 2, 3, 4, 5, 6, 999])]


def write_topology(path: str, name: str, nodes: np.ndarray,
                   elements: list[tuple[int, list[int]]]) -> None:
    """Serialize (nodes, elements) to a Messages::Topology file (*.xcg).

    Node positions are carried in Elements.element_centers of the node set
    (the house convention used by fieldlab/xfer); the element set is chosen
    from the highest dimension present (cells > faces > edges).
    """
    import spatial_pb2  # generated XC-Messages binding (see bindings/python)

    topo = spatial_pb2.Topology(name=name, ndim=3)
    nset = topo.nodes
    n = len(nodes)
    nset.element_indices.extend(range(n))
    nset.element_types.extend([NODE1] * n)
    nset.element_ids.extend([0] * n)
    nset.element_centers.extend(float(v) for p in nodes for v in p)

    if elements:
        code = max(t for t, _ in elements)
        target = topo.cells if code >= TET4 else (topo.faces if code >= TRI3 else topo.edges)
        pos = 0
        for ei, (t, conn) in enumerate(elements):
            target.element_indices.append(pos)
            target.element_types.append(t)
            target.element_ids.append(0)  # region id: 0 (unset)
            target.node_indices.extend(int(v) for v in conn)
            pos += len(conn)
    with open(path, "wb") as fout:
        fout.write(topo.SerializeToString())


SAMPLES = {
    "unit_hex": unit_hex,
    "grid_hex": grid_hex,
    "shear_hex": shear_hex,
    "taper_hex": taper_hex,
    "taper_quad": taper_quad,
    "warp_hex": warp_hex,
    "sliver_tet": sliver_tet,
    "inverted_hex": inverted_hex,
    "disconnected": disconnected,
    "nonmanifold": nonmanifold,
    "bad_indices": bad_indices,
}
