"""
xcmeshqa.quality -- per-element geometric quality metrics, computed in SI.

All measures use node coordinates converted to meters (see xcmeshqa.mesh),
so areas come out in m^2, volumes in m^3, and angles in degrees regardless of
the file's local length units. Metric definitions follow the conventions of
the commercial mesh checkers (ANSYS Meshing / Altair HyperMesh); each is
documented below with its ideal value.

  length          [m]    LINE2 edge length. Ideal: near the target size.
  area            [m^2]  TRI3/QUAD4 vector-area magnitude (shoelace).
  volume          [m^3]  TET4/HEX8 enclosed volume (divergence theorem).
  jacobian_ratio  [-]    min/max of the mapping determinant at the element's
                         corners (bilinear map for QUAD4/HEX8; a linear TRI3/
                         TET4 has a constant Jacobian, so it reports 1.0 when
                         valid). Ideal: 1. Values <= 0 mean folded.
  skewness        [-]    equiangle skewness (ANSYS): max_i |theta_i - theta_e|
                         / (180 - theta_e) over corner angles, theta_e = 60deg
                         (triangles) or 90deg (quads); for cells the maximum
                         over their faces. Ideal: 0 (equiangular).
  aspect_ratio    [-]    longest true edge / shortest true edge. Ideal: 1.
  taper           [-]    QUAD4 only (HyperMesh): 1 - min_i(2 A_i / A), where
                         A_i is the corner triangle at vertex i and its two
                         neighbours, projected to the best-fit plane.
                         Ideal: 0 (parallelogram).
  warp            [-]    max corner deviation from the plane of the other
                         three corners, normalized by sqrt(area). Ideal: 0.
  warp_deg        [deg]  QUAD4/HEX8 faces (HyperMesh): larger angle between
                         the two triangle normals of a diagonal split.
                         Ideal: 0 (planar).
  min_angle       [deg]  smallest corner angle (faces) or interior dihedral
                         angle (cells). TET4 ideal ~70.5, QUAD4/HEX8 90,
                         TRI3 60.
  max_angle       [deg]  largest corner/dihedral angle. Ideal as above.

Defects detected alongside the metrics:
  zero_measure  degenerate element (zero length/area/volume)
  inverted      HEX8 whose trilinear Jacobian changes sign between corners
                (the mapping folds; independent of node-ordering convention).
                A TET4 cannot be inverted -- any ordering of four non-coplanar
                points spans the same solid -- so only coplanarity is flagged.
  bowtie        QUAD4 whose stored vertex order self-intersects (the raw
                shoelace area collapses while the point set has extent).
Defective elements are reported but excluded from criteria evaluation.
"""

from __future__ import annotations

import numpy as np

from .mesh import Mesh, type_name

# canonical metric order for tables/CSV
METRIC_ORDER = ["length", "area", "volume", "jacobian_ratio", "skewness",
                "aspect_ratio", "taper", "warp", "warp_deg", "min_angle", "max_angle"]

METRIC_UNITS = {"length": "m", "area": "m^2", "volume": "m^3", "warp_deg": "deg",
                "min_angle": "deg", "max_angle": "deg"}

# true-edge and face masks (same convention as xclab.mesh / xcmeshqa.topology)
_EDGE_MASKS = {
    2: ((0, 1),),
    20: ((0, 1), (1, 2), (2, 0)),
    24: ((0, 1), (1, 2), (2, 3), (3, 0)),
    30: ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)),
    45: ((0, 1), (1, 2), (2, 3), (3, 0),
         (4, 5), (5, 6), (6, 7), (7, 4),
         (0, 4), (1, 5), (2, 6), (3, 7)),
}
_FACE_MASKS = {
    30: ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)),
    45: ((0, 3, 2, 1), (4, 5, 6, 7),
         (0, 4, 7, 3), (1, 2, 6, 5),
         (0, 1, 5, 4), (2, 3, 7, 6)),
}

_EPS = 1e-14


class ElementResult:
    """Metrics for one element."""

    __slots__ = ("set", "index", "type", "region_id", "metrics", "defects")

    def __init__(self, set_name: str, index: int, type_code: int, region_id: int):
        self.set = set_name            # 'cells' | 'faces' | 'edges'
        self.index = index             # index within its element set
        self.type = type_name(type_code)
        self.region_id = region_id
        self.metrics: dict[str, float] = {}
        self.defects: list[str] = []   # 'inverted' | 'zero_measure'

    def to_row(self) -> dict:
        return {"set": self.set, "index": self.index, "type": self.type,
                "region_id": self.region_id, **self.metrics}


class MetricTable:
    """Per-element metric results plus summary statistics."""

    def __init__(self):
        self.results: list[ElementResult] = []

    def add(self, r: ElementResult) -> None:
        self.results.append(r)

    @property
    def n_elements(self) -> int:
        return len(self.results)

    def statistics(self) -> dict:
        """min/max/mean per metric over the elements that carry it."""
        out = {}
        for name in METRIC_ORDER:
            vals = [r.metrics[name] for r in self.results if name in r.metrics]
            if not vals:
                continue
            v = np.asarray(vals, dtype=np.float64)
            out[name] = {"min": float(v.min()), "max": float(v.max()),
                         "mean": float(v.mean()), "n": int(v.size)}
        return out

    def worst(self, name: str, n: int = 5) -> list[dict]:
        """The n elements with the most adverse value of a metric.

        Low-is-bad metrics (jacobian_ratio, min_angle, length/area/volume as
        degeneracy indicators) are ordered ascending; high-is-bad metrics
        descending. Zero/negative measures always rank first.
        """
        low_is_bad = name in ("jacobian_ratio", "min_angle")
        rows = [r for r in self.results if name in r.metrics]
        rows.sort(key=lambda r: r.metrics[name], reverse=not low_is_bad)
        return [{"set": r.set, "index": r.index, "type": r.type,
                 "region_id": r.region_id, "value": r.metrics[name]}
                for r in rows[:n]]

    def to_rows(self) -> list[dict]:
        return [r.to_row() for r in self.results]


# --------------------------------------------------------------------------- #
#  primitive geometry                                                          #
# --------------------------------------------------------------------------- #

def _shoelace_area_vec(pts: np.ndarray) -> np.ndarray:
    """Vector area of a polygon, A = 1/2 sum_i (p_i x p_{i+1}) [m^2].

    Exact for triangles and planar quads; magnitude equals the area. For a
    bowtie-ordered quad the vector area collapses to ~zero; the vertices are
    then re-ordered by polar angle about the centroid (same remedy as
    xclab.mesh) so the magnitude stays meaningful.
    """
    def raw(order) -> np.ndarray:
        a = np.zeros(3)
        n = len(order)
        for i in range(n):
            a += np.cross(pts[order[i]], pts[order[(i + 1) % n]])
        return 0.5 * a

    order = list(range(len(pts)))
    a = raw(order)
    scale = max(1.0, float(np.max(np.ptp(pts, axis=0))) ** 2)
    if np.linalg.norm(a) < _EPS * scale and len(pts) > 3:
        c = pts.mean(axis=0)
        d = pts - c
        _, _, vt = np.linalg.svd(d, full_matrices=False)
        ang = np.arctan2(d @ vt[1], d @ vt[0])
        order = list(np.argsort(ang))
        a = raw(order)
    return a


def _corner_angles(pts: np.ndarray) -> np.ndarray:
    """Interior corner angles of a (possibly non-planar) polygon, in radians.

    The angle at vertex i is between the chords to its two neighbours -- the
    3-D definition used by commercial checkers.
    """
    n = len(pts)
    out = np.empty(n)
    for i in range(n):
        a = pts[(i - 1) % n] - pts[i]
        b = pts[(i + 1) % n] - pts[i]
        ca = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + _EPS))
        out[i] = np.arccos(np.clip(ca, -1.0, 1.0))
    return out


def _equiangle_skewness(angles_rad: np.ndarray, ideal_deg: float) -> float:
    """ANSYS equiangle skewness in [0, 1]; 0 = equiangular."""
    ideal = np.deg2rad(ideal_deg)
    return float(np.max(np.abs(angles_rad - ideal)) / (np.pi - ideal))


def _edge_lengths(pts: np.ndarray, mask) -> np.ndarray:
    return np.array([np.linalg.norm(pts[i] - pts[j]) for i, j in mask])


def _aspect_ratio(pts: np.ndarray, code: int) -> float:
    lens = _edge_lengths(pts, _EDGE_MASKS[int(code)])
    lo, hi = float(lens.min()), float(lens.max())
    return hi / lo if lo > _EPS else float("inf")


def _quad_jacobian_ratio(pts: np.ndarray) -> tuple[float, bool]:
    """min/max of |dp/dxi x dp/deta| at the four corners of a bilinear quad.

    Returns (ratio, all_same_sign_of_area). For planar quads this is exactly
    the 2-D Jacobian ratio; for warped quads it measures the area-element
    variation of the bilinear surface.
    """
    # shape-function derivatives at a corner (xi, eta) in {-1, +1}^2
    dets = []
    for xi in (-1.0, 1.0):
        for eta in (-1.0, 1.0):
            dpx = 0.25 * np.array([-(1 - eta), (1 - eta), (1 + eta), -(1 + eta)]) @ pts
            dpy = 0.25 * np.array([-(1 - xi), -(1 + xi), (1 + xi), (1 - xi)]) @ pts
            dets.append(np.linalg.norm(np.cross(dpx, dpy)))
    dets = np.asarray(dets)
    if float(dets.max()) < _EPS:
        return 0.0, True
    return float(dets.min() / dets.max()), True


# trilinear shape-function sign patterns: node i <-> (s_ix, s_iy, s_iz)
_HEX_SIGNS = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                       [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], dtype=np.float64)


def _hex_detJ(pts: np.ndarray, corner: np.ndarray) -> float:
    """det J of the trilinear map at one reference point.

    p(xi,eta,zeta) = sum_i N_i p_i with N_i = 1/8 prod_k (1 + s_ik coord_k),
    so dN_i/d(coord_k) = 1/8 s_ik prod_{j != k} (1 + s_ij coord_j).
    """
    J = np.empty((3, 3))
    for k in range(3):  # column k = dp/d(coord_k)
        coeff = np.empty(8)
        for i in range(8):
            prod = _HEX_SIGNS[i][k] / 8.0
            for j in range(3):
                if j != k:
                    prod *= (1.0 + _HEX_SIGNS[i][j] * corner[j])
            coeff[i] = prod
        J[:, k] = coeff @ pts
    return float(np.linalg.det(J))


def _hex_jacobian_ratio(pts: np.ndarray) -> tuple[float, bool]:
    """min/max of |det J| at the eight corners of a trilinear hex.

    Returns (ratio, all_same_sign): a sign change between corners means the
    mapping folds somewhere inside -- the element is inverted. The test is
    independent of the stored node-ordering convention.
    """
    dets = np.array([_hex_detJ(pts, c) for c in _HEX_SIGNS])
    if float(np.max(np.abs(dets))) < _EPS:
        return 0.0, True
    same_sign = bool(np.all(dets > 0) or np.all(dets < 0))
    return float(np.min(np.abs(dets)) / np.max(np.abs(dets))), same_sign


def _hex_volume_signed(pts: np.ndarray) -> float:
    """Enclosed volume [m^3] via V = int det J d(xi,eta,zeta).

    det J of a trilinear map is a cubic polynomial, so the 2x2x2 Gauss rule
    (nodes at +/-1/sqrt(3), unit weights) integrates it exactly -- eight
    evaluations, no approximation. The sign follows the mapping orientation.
    """
    g = 1.0 / np.sqrt(3.0)
    vol = 0.0
    for xi in (-g, g):
        for eta in (-g, g):
            for zeta in (-g, g):
                vol += _hex_detJ(pts, np.array([xi, eta, zeta]))
    return vol


def _poly_area_2d(t2d: np.ndarray) -> float:
    """Shoelace area of a 2-D polygon [m^2]."""
    x, y = t2d[:, 0], t2d[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _warp_quad(pts: np.ndarray) -> tuple[float, float]:
    """(warp, warp_deg) of a quad.

    warp     : max corner distance from the plane of the other three corners,
               normalized by sqrt(area) (dimensionless; 0 = planar).
    warp_deg : HyperMesh definition -- larger angle between the two triangle
               normals over the two diagonal splits (0 = planar).
    """
    a_vec = _shoelace_area_vec(pts)
    area = float(np.linalg.norm(a_vec))
    # corner deviations from the opposite-corner plane
    dev = 0.0
    for i in range(4):
        others = [pts[j] for j in range(4) if j != i]
        n = np.cross(others[1] - others[0], others[2] - others[0])
        nn = np.linalg.norm(n)
        if nn < _EPS:
            dev = max(dev, float(np.max(np.linalg.norm(pts[i] - others[0], axis=1))))
        else:
            d = abs(float(np.dot(pts[i] - others[0], n))) / nn
            dev = max(dev, d)
    warp = dev / np.sqrt(area) if area > _EPS else float("inf")
    # diagonal splits: angle between the two triangle normals of each split
    angles = []
    for (a, b) in ((0, 2), (1, 3)):
        c = (a + 1) % 4
        d = (b + 1) % 4
        n1 = np.cross(pts[c] - pts[a], pts[b] - pts[a])
        n2 = np.cross(pts[d] - pts[b], pts[a] - pts[b])
        nn1, nn2 = np.linalg.norm(n1), np.linalg.norm(n2)
        if nn1 < _EPS or nn2 < _EPS:
            continue
        ca = float(np.dot(n1, n2) / (nn1 * nn2))
        angles.append(float(np.degrees(np.arccos(np.clip(ca, -1.0, 1.0)))))
    warp_deg = max(angles) if angles else 0.0
    return warp, warp_deg


def _dihedral_angles(pts: np.ndarray, code: int, ref: np.ndarray) -> np.ndarray:
    """Interior dihedral angles (deg) between faces sharing an edge.

    Each face normal is oriented outward relative to `ref` (the cell centroid),
    which makes the result independent of the stored node-ordering convention;
    the interior dihedral is 180 - angle(n1, n2). (For a severely warped cell
    whose centroid escapes a face's outward hemisphere the orientation can
    misfire -- such cells are already flagged by other metrics.)
    """
    faces = [pts[list(m)] for m in _FACE_MASKS[int(code)]]
    normals = []
    for f in faces:
        n = np.cross(f[1] - f[0], f[2] - f[0])
        if np.linalg.norm(n) > _EPS and float(np.dot(n, f.mean(axis=0) - ref)) < 0.0:
            n = -n  # enforce outward orientation against the centroid
        normals.append(n)
    # edge (face-pair) incidence: which face pairs share an edge
    pairs = []
    if int(code) == 30:      # TET4: every pair of faces shares an edge
        pairs = [(i, j) for i in range(4) for j in range(i + 1, 4)]
    else:                    # HEX8: face adjacency by shared vertex pair
        for i in range(6):
            for j in range(i + 1, 6):
                vi = set(_FACE_MASKS[45][i])
                vj = set(_FACE_MASKS[45][j])
                if len(vi & vj) == 2:
                    pairs.append((i, j))
    out = []
    for i, j in pairs:
        n1, n2 = normals[i], normals[j]
        nn1, nn2 = np.linalg.norm(n1), np.linalg.norm(n2)
        if nn1 < _EPS or nn2 < _EPS:
            continue
        ca = float(np.dot(n1, n2) / (nn1 * nn2))
        out.append(180.0 - float(np.degrees(np.arccos(np.clip(ca, -1.0, 1.0)))))
    return np.asarray(out)


# --------------------------------------------------------------------------- #
#  per-type metric assembly                                                    #
# --------------------------------------------------------------------------- #

def _metrics_line(pts: np.ndarray) -> tuple[dict, list[str]]:
    m = {"length": float(np.linalg.norm(pts[1] - pts[0]))}
    return m, []


def _metrics_tri(pts: np.ndarray) -> tuple[dict, list[str]]:
    defects = []
    a_vec = _shoelace_area_vec(pts)
    area = float(np.linalg.norm(a_vec))
    if area < _EPS:
        return {"area": 0.0}, ["zero_measure"]
    ang = _corner_angles(pts)
    m = {
        "area": area,
        "jacobian_ratio": 1.0,  # linear triangle: constant Jacobian
        "skewness": _equiangle_skewness(ang, 60.0),
        "aspect_ratio": _aspect_ratio(pts, 20),
        "min_angle": float(np.degrees(ang.min())),
        "max_angle": float(np.degrees(ang.max())),
    }
    return m, defects


def _metrics_quad(pts: np.ndarray) -> tuple[dict, list[str]]:
    defects: list[str] = []
    # raw (stored-ordering) vector area: a bowtie-ordered quad collapses to ~0
    raw = 0.5 * sum(np.cross(pts[i], pts[(i + 1) % 4]) for i in range(4))
    scale = max(1.0, float(np.max(np.ptp(pts, axis=0))) ** 2)
    if np.linalg.norm(raw) < _EPS * scale:
        defects.append("bowtie")  # self-intersecting vertex order
    a_vec = _shoelace_area_vec(pts)  # re-orders bowties so the area stays meaningful
    area = float(np.linalg.norm(a_vec))
    if area < _EPS:
        return {"area": 0.0}, defects + ["zero_measure"]
    ang = _corner_angles(pts)
    jratio, _ = _quad_jacobian_ratio(pts)
    warp, warp_deg = _warp_quad(pts)
    # taper (HyperMesh): project to the best-fit plane, compare each corner
    # triangle with half the quad area
    c = pts.mean(axis=0)
    d = pts - c
    _, _, vt = np.linalg.svd(d, full_matrices=False)
    u, w = vt[0], vt[1]
    if np.linalg.norm(u) < _EPS or np.linalg.norm(w) < _EPS:
        taper = float("nan")  # degenerate point set
    else:
        t2d = d @ np.stack([u, w], axis=1)  # planar coordinates [m]
        def tri_area(i: int) -> float:
            p0, p1, p2 = t2d[(i - 1) % 4], t2d[i], t2d[(i + 1) % 4]
            # scalar (z-component) cross product of the two edge vectors [m^2]
            return 0.5 * abs(float((p1[0] - p0[0]) * (p2[1] - p0[1])
                                    - (p1[1] - p0[1]) * (p2[0] - p0[0])))
        quad_area_2d = _poly_area_2d(t2d)
        taper = (1.0 - float(min(2.0 * tri_area(i) / quad_area_2d for i in range(4)))
                 if quad_area_2d > _EPS else float("nan"))
    m = {
        "area": area,
        "jacobian_ratio": jratio,
        "skewness": _equiangle_skewness(ang, 90.0),
        "aspect_ratio": _aspect_ratio(pts, 24),
        "taper": taper,
        "warp": warp,
        "warp_deg": warp_deg,
        "min_angle": float(np.degrees(ang.min())),
        "max_angle": float(np.degrees(ang.max())),
    }
    return m, defects


def _metrics_tet(pts: np.ndarray) -> tuple[dict, list[str]]:
    # a tetrahedron cannot be "inverted": any ordering of four non-coplanar
    # points spans the same solid, so only coplanarity is a defect.
    vol = abs(float(np.linalg.det(
        np.stack([pts[1] - pts[0], pts[2] - pts[0], pts[3] - pts[0]])))) / 6.0
    if vol < _EPS:
        return {"volume": 0.0}, ["zero_measure"]
    dihedrals = _dihedral_angles(pts, 30, ref=pts.mean(axis=0))
    m = {
        "volume": vol,
        "jacobian_ratio": 1.0,  # linear tet: constant Jacobian
        "skewness": max(_equiangle_skewness(_corner_angles(pts[list(f)]), 60.0)
                        for f in _FACE_MASKS[30]),
        "aspect_ratio": _aspect_ratio(pts, 30),
        "min_angle": float(dihedrals.min()),
        "max_angle": float(dihedrals.max()),
    }
    return m, []


def _metrics_hex(pts: np.ndarray) -> tuple[dict, list[str]]:
    vol = abs(_hex_volume_signed(pts))  # [m^3], exact Gauss integration
    if vol < _EPS:
        return {"volume": 0.0}, ["zero_measure"]
    jratio, same_sign = _hex_jacobian_ratio(pts)
    dihedrals = _dihedral_angles(pts, 45, ref=pts.mean(axis=0))
    # face warps: worst over the six quad faces
    warp, warp_deg = 0.0, 0.0
    for mask in _FACE_MASKS[45]:
        w, wd = _warp_quad(pts[list(mask)])
        warp = max(warp, w if np.isfinite(w) else 0.0)
        warp_deg = max(warp_deg, wd)
    # cell skewness: worst face (all hex faces are quads)
    m = {
        "volume": vol,
        "jacobian_ratio": jratio,
        "skewness": max(_equiangle_skewness(_corner_angles(pts[list(f)]), 90.0)
                        for f in _FACE_MASKS[45]),
        "aspect_ratio": _aspect_ratio(pts, 45),
        "warp": warp,
        "warp_deg": warp_deg,
        "min_angle": float(dihedrals.min()),
        "max_angle": float(dihedrals.max()),
    }
    return m, (["inverted"] if not same_sign else [])


_TYPE_FUNCS = {2: _metrics_line, 20: _metrics_tri, 24: _metrics_quad,
               30: _metrics_tet, 45: _metrics_hex}


def element_metrics(mesh: Mesh) -> MetricTable:
    """Compute the metric table for every auditable element of a mesh.

    Elements with out-of-range or duplicated node indices are skipped (the
    topology audit reports them); everything else is measured in SI.
    """
    table = MetricTable()
    x = mesh.nodes_si  # [m]
    n_nodes = mesh.n_nodes

    def run(set_name: str, types: np.ndarray, ids: np.ndarray,
            conn: list[np.ndarray]) -> None:
        for ei, c in enumerate(conn):
            code = int(types[ei])
            fn = _TYPE_FUNCS.get(code)
            if fn is None:
                continue  # unknown type: reported by the audit, not measured
            if np.any(c < 0) or np.any(c >= n_nodes) or len(set(int(v) for v in c)) < len(c):
                continue  # defective index set: reported by the audit
            m, defects = fn(x[c.astype(np.int64)])
            r = ElementResult(set_name, ei, code, int(ids[ei]))
            r.metrics = m
            r.defects = defects
            table.add(r)

    if mesh.cell_conn:
        run("cells", mesh.cell_types, mesh.cell_ids, mesh.cell_conn)
    if mesh.face_conn is not None and mesh.face_conn:
        run("faces", mesh.face_types, mesh.face_ids, mesh.face_conn)
    if mesh.edge_conn is not None and mesh.edge_conn:
        run("edges", mesh.edge_types, mesh.edge_ids, mesh.edge_conn)
    return table
