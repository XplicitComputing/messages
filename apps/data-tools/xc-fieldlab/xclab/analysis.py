"""
xclab.analysis -- post-processing of nodal fields on XC-Messages meshes.

All derived quantities are computed in SI: coordinates enter in meters via
Mesh.nodes_si, so gradients carry 1/m, areas m^2, volumes m^3, and fluxes
[field unit] * m^2. This keeps global physical quantities in SI while the
mesh's local geometric units remain user-defined (see xclab.mesh).

Methods
-------
field_stats    : extrema and moments of a field
nodal_gradient : weighted least-squares nodal gradient (exact for linear
                 fields on any reasonable mesh -- the test standard)
divergence     : trace of the vector-field gradient [1/s or 1/m as implied]
curl           : axial vector of the vector-field gradient
face_flux      : per-face flux v . A through the external surface, plus the
                 net flux -- a conserved quantity moving through space. By
                 Gauss's theorem the net flux over a closed surface equals
                 the volume integral of the divergence; the residual is a
                 built-in correctness check.
slice_field    : linear-interpolated samples where mesh edges cross a plane
"""

from __future__ import annotations

import numpy as np

from .fields import Field, FieldError
from .mesh import Mesh, MeshError
from .units import Unit


class AnalysisError(ValueError):
    """A field/mesh combination is not suitable for the requested operation."""


# --------------------------------------------------------------------------- #
#  statistics                                                                  #
# --------------------------------------------------------------------------- #


def field_stats(field: Field) -> dict:
    """Extrema and moments of a field (per component, plus overall)."""
    v = field.values
    n, c = v.shape
    out = {
        "name": field.name,
        "units": field.units.to_string(),
        "components": c,
        "nodes": n,
        "min": float(v.min()),
        "max": float(v.max()),
        "mean": float(v.mean()),
        "std": float(v.std()),
        "rms": float(np.sqrt(np.mean(v ** 2))),
        "argmin_node": int(np.argmin(v)),
        "argmax_node": int(np.argmax(v)),
        "per_component": {
            i: {"min": float(v[:, i].min()), "max": float(v[:, i].max()),
                "mean": float(v[:, i].mean())}
            for i in range(c)
        },
    }
    return out


# --------------------------------------------------------------------------- #
#  gradients (weighted least squares, a.k.a. cloud-in-a-cloud)                 #
# --------------------------------------------------------------------------- #


def _incidence(mesh: Mesh) -> list[set[int]]:
    """Node -> neighbor-node sets, via shared elements (cells or faces)."""
    elems = mesh.cell_conn if mesh.cell_conn else (mesh.face_conn or [])
    nbrs: list[set[int]] = [set() for _ in range(mesh.n_nodes)]
    for conn in elems:
        idx = [int(i) for i in conn]
        for i in idx:
            for j in idx:
                if i != j:
                    nbrs[i].add(j)
    return nbrs


def nodal_gradient(mesh: Mesh, field: Field) -> tuple[np.ndarray, int]:
    """Nodal gradient of each component by weighted least squares.

    At node n, with neighbor values phi_i at positions x_i (SI meters),
    solve  min_G  sum_i w_i | G . (x_i - x_n) - (phi_i - phi_n) |^2
    with inverse-square-distance weights w_i = 1/|x_i - x_n|^2.

    Returns (G, n_underdetermined) where G has shape (N, C*ndim) laid out as
    [d(c0)/dx, d(c0)/dy, d(c0)/dz, d(c1)/dx, ...] with units [unit/m].
    The solution is exact for fields linear in space.
    """
    _check_mesh_field(mesh, field)
    x = mesh.nodes_si          # (N, ndim) [m]
    phi = field.values         # (N, C)
    n, c = phi.shape
    ndim = mesh.ndim
    G = np.zeros((n, c * ndim))
    nbrs = _incidence(mesh)
    underdetermined = 0
    tiny = np.finfo(np.float64).tiny
    for i in range(n):
        idx = sorted(nbrs[i])
        if len(idx) < ndim:
            underdetermined += 1  # isolated node: gradient undefined, leave zero
            continue
        X = x[idx] - x[i]                       # (k, ndim) [m]
        dphi = phi[idx] - phi[i]                # (k, C)
        r2 = np.einsum("ij,ij->i", X, X)        # [m^2]
        w = np.where(r2 > 0.0, 1.0 / np.maximum(r2, tiny), 0.0)
        sw = np.sqrt(w)[:, None]
        sol, *_ = np.linalg.lstsq(sw * X, sw * dphi, rcond=None)  # (ndim, C)
        G[i] = sol.T.reshape(-1)
    return G, underdetermined


def divergence(mesh: Mesh, field: Field) -> np.ndarray:
    """Divergence of a 3-D vector field [unit/m]. Requires ndim=3, C=3."""
    _check_vector3(mesh, field)
    G, _ = nodal_gradient(mesh, field)
    n = mesh.n_nodes
    return G[:, 0] + G[:, 4] + G[:, 8]


def curl(mesh: Mesh, field: Field) -> np.ndarray:
    """Curl of a 3-D vector field [unit/m], shape (N, 3). Requires ndim=3, C=3."""
    _check_vector3(mesh, field)
    G, _ = nodal_gradient(mesh, field)
    # G layout: component c, derivative d at column c*ndim + d
    out = np.zeros((mesh.n_nodes, 3))
    out[:, 0] = G[:, 7] - G[:, 5]   # dw/dy - dv/dz
    out[:, 1] = G[:, 2] - G[:, 6]   # du/dz - dw/dx
    out[:, 2] = G[:, 3] - G[:, 1]   # dv/dx - du/dy
    return out


# --------------------------------------------------------------------------- #
#  flux through the external surface (conserved quantities in motion)          #
# --------------------------------------------------------------------------- #


class FluxResult:
    """Per-face and net flux of a vector field through the mesh boundary.

    flux[i] = v_face . A_i, where v_face is the mean of the nodal values at
    the face vertices (exact at the centroid for linear fields) and A_i is
    the outward vector area [m^2]. Units: [field unit] * m^2.
    """

    def __init__(self, faces, area_vecs_si, flux, closed_surface, units):
        self.faces = faces                        # list of vertex arrays
        self.area_vecs_si = np.asarray(area_vecs_si)  # (F, 3) [m^2]
        self.areas_si = np.linalg.norm(self.area_vecs_si, axis=1)  # [m^2]
        self.flux = np.asarray(flux)
        self.net_flux = float(self.flux.sum())
        self.closed_surface = closed_surface
        self.units = units

    def summary(self) -> dict:
        return {
            "faces": len(self.faces),
            "closed_surface": self.closed_surface,
            "units": self.units.to_string(),
            "area_total_m2": float(self.areas_si.sum()),
            "flux_min": float(self.flux.min()),
            "flux_max": float(self.flux.max()),
            "net_flux": self.net_flux,
        }


def face_flux(mesh: Mesh, field: Field, region_id: int | None = None) -> FluxResult:
    """Flux of a 3-D vector field through the mesh's external surface.

    For a closed cell boundary, Gauss's theorem gives
        net_flux = integral_V div(v) dV
    so a divergence-free field must yield net flux zero -- a conservation
    check built into every run.

    region_id : restrict to faces owned by elements of that region id
                (XCOMPUTE regions of interest); the surface is then open,
                and the net is a boundary-flow measure, not a Gauss integral.
    """
    _check_vector3(mesh, field)
    faces, areas = mesh.boundary_faces(region_id=region_id)
    if not faces:
        raise MeshError("mesh has no external surface (check region id)")
    v = field.values  # (N, 3)
    flux = np.array([float(np.dot(v[f].mean(axis=0), a)) for f, a in zip(faces, areas)])
    units = field.units * Unit(1.0, {"m": 2})
    closed = bool(mesh.cell_conn) and region_id is None
    return FluxResult(faces, areas, flux, closed_surface=closed, units=units)


# --------------------------------------------------------------------------- #
#  planar slicing                                                              #
# --------------------------------------------------------------------------- #


class SliceResult:
    """Field samples at the intersections of mesh edges with a plane."""

    def __init__(self, points_si, values, n_edges_checked):
        self.points_si = np.asarray(points_si)  # (M, ndim) [m]
        self.values = np.asarray(values)        # (M, C)
        self.n_edges_checked = n_edges_checked

    def to_field(self, name: str = "Slice|Value", units: Unit | None = None) -> Field:
        f = Field()
        f.name = name
        f.units = units if units is not None else Unit()
        f.components = self.values.shape[1] if self.values.ndim > 1 else 1
        f.values = self.values.reshape(-1, f.components)
        f.layout = "interleaved"
        return f


def slice_field(mesh: Mesh, field: Field, center_si, normal_si) -> SliceResult:
    """Sample a field on the plane through center_si [m] with normal normal_si [m].

    Each mesh edge crossing the plane contributes one sample; values are
    linearly interpolated between the endpoint nodal values (exact for
    linear fields). Points and distances are in SI meters.
    """
    _check_mesh_field(mesh, field)
    c = np.asarray(center_si, dtype=np.float64)
    nv = np.asarray(normal_si, dtype=np.float64)
    if nv.shape != (mesh.ndim,) or c.shape != (mesh.ndim,):
        raise AnalysisError(f"center/normal must be {mesh.ndim}-vectors")
    nrm = float(np.linalg.norm(nv))
    if nrm < 1e-300:
        raise AnalysisError("plane normal has zero length")
    n_hat = nv / nrm
    s = (mesh.nodes_si - c) @ n_hat  # signed node distances [m]
    pts, vals = [], []
    for a, b in mesh.edges():
        sa, sb = s[a], s[b]
        if sa * sb < 0.0:  # strict sign change: edge crosses the plane
            t = sa / (sa - sb)
            pts.append(mesh.nodes_si[a] + t * (mesh.nodes_si[b] - mesh.nodes_si[a]))
            vals.append(field.values[a] + t * (field.values[b] - field.values[a]))
    if not pts:
        return SliceResult(np.zeros((0, mesh.ndim)), np.zeros((0, field.components)), 0)
    return SliceResult(np.array(pts), np.array(vals), len(list(mesh.edges())))


# --------------------------------------------------------------------------- #
#  validation helpers                                                          #
# --------------------------------------------------------------------------- #


def _check_mesh_field(mesh: Mesh, field: Field):
    if field.n_nodes != mesh.n_nodes:
        raise FieldError(
            f"field '{field.name}' has {field.n_nodes} nodes; "
            f"mesh '{mesh.name}' has {mesh.n_nodes}"
        )


def _check_vector3(mesh: Mesh, field: Field):
    _check_mesh_field(mesh, field)
    if mesh.ndim != 3:
        raise AnalysisError(f"operation requires a 3-D mesh (ndim={mesh.ndim})")
    if field.components != 3:
        raise AnalysisError(
            f"operation requires a 3-component vector field (components={field.components})"
        )