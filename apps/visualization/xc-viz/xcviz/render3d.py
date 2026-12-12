"""
xcviz.render3d -- matplotlib 3-D drawing of a mesh colored by nodal values.

Geometry policy: surface triangles come from the mesh's external boundary
(interior faces cancel in pairs), with coordinates converted to SI meters
(mesh.nodes_si) so global physical quantities stay SI regardless of the
file's local length units.

Shading: each face carries the mean of its nodes' values through the color
map, then a Lambert term from a fixed light direction modulates brightness --
cheap, deterministic, and enough to read curvature without a real renderer.
"""

from __future__ import annotations

import numpy as np
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

from . import style
from .mesh import MeshError


class Surface:
    """Triangulated display surface of a mesh, in SI meters.

    verts : (N, 3) node coordinates [m]
    tris  : (M, 3) int array of vertex indices per triangle
    """

    def __init__(self, verts: np.ndarray, tris: np.ndarray):
        self.verts = verts
        self.tris = tris


def mesh_surface(mesh, clip=None, region_id=None, with_ids=False):
    """Boundary surface as triangles; None when the mesh has no surface
    (a pure node cloud -- the caller then draws points instead).

    clip : optional xcviz.clip.ClipSet. Crinkle cut: a face survives iff its
           centroid passes every active predicate, applied BEFORE triangulation
           so quads are kept or dropped whole (element-level, no slicing).
    region_id : optional element region id (spatial.proto Zones); only faces
           owned by elements of that region are returned.

    When the topology carries an explicit face set, it is preferred over the
    cell boundary: it is what the writer exported as the visual skin, it
    carries region ids for filtering, and it avoids the O(cells) pairwise
    cancellation (wiggles.xcg ships 183k cells + a 40.6k-face boundary).
    """
    ids = None
    if mesh.face_conn is not None:
        sel = [i for i in range(len(mesh.face_conn))
               if region_id is None or int(mesh.face_ids[i]) == int(region_id)]
        faces = [mesh.face_conn[i] for i in sel]
        ids = np.asarray([int(mesh.face_ids[i]) for i in sel], dtype=np.int64)
    else:
        try:
            faces, _areas = mesh.boundary_faces(region_id=region_id)
        except MeshError:
            return (None, None) if with_ids else None

    x = mesh.nodes_si                      # [m]
    if clip is not None and clip.active:
        keep = np.asarray([clip.keeps(x[list(f)].mean(axis=0)) for f in faces])
        faces = [f for f, k in zip(faces, keep) if k]
        if ids is not None:
            ids = ids[keep]
    if not faces:
        return (None, None) if with_ids else None

    tris: list[tuple[int, int, int]] = []
    tri_ids: list[int] = []
    for fi, f in enumerate(faces):
        idx = [int(i) for i in f]
        fid = int(ids[fi]) if ids is not None else -1
        if len(idx) == 3:
            tris.append(tuple(idx))
            tri_ids.append(fid)
        elif len(idx) == 4:                # fan-split the quad (0-1-2, 0-2-3)
            tris.append((idx[0], idx[1], idx[2]))
            tris.append((idx[0], idx[2], idx[3]))
            tri_ids += [fid, fid]
        else:                              # polygon: fan from the first vertex
            for k in range(1, len(idx) - 1):
                tris.append((idx[0], idx[k], idx[k + 1]))
                tri_ids.append(fid)
    surf = Surface(x, np.asarray(tris, dtype=np.int64))
    if with_ids:
        # one id per triangle; fan splits repeat the owning face's id
        return surf, (np.asarray(tri_ids, dtype=np.int64)
                      if ids is not None else None)
    return surf


# fixed light direction (from upper-left-front), normalized
_LIGHT = np.array([-0.4, -0.6, 1.0])
_LIGHT = _LIGHT / np.linalg.norm(_LIGHT)


def face_colors(surface: Surface, values: np.ndarray, cmap, vmin: float,
                vmax: float, shade: bool = True) -> np.ndarray:
    """Per-triangle RGBA: color map of the mean nodal value, Lambert-shaded.

    values : (N,) per-node scalars in the field's units
    returns: (M, 4) float array in [0, 1]
    """
    tri_vals = values[surface.tris].mean(axis=1)          # [field unit]
    span = max(vmax - vmin, 1e-30)
    t = np.clip((tri_vals - vmin) / span, 0.0, 1.0)
    rgb = cmap(t)[:, :3]                                  # (M, 3)

    if shade:
        p = surface.verts[surface.tris]                   # (M, 3, 3) [m]
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        area2 = np.linalg.norm(n, axis=1)                 # 2*area [m^2]
        ok = area2 > 0
        lambert = np.zeros(len(n))
        lambert[ok] = np.abs(n[ok] @ _LIGHT) / area2[ok]  # |cos| in [0, 1]
        rgb = rgb * (0.35 + 0.65 * lambert)[:, None]

    rgba = np.ones((len(rgb), 4))
    rgba[:, :3] = rgb
    return rgba


def draw_scene(ax, mesh, surface: Surface | None, values: np.ndarray | None,
               cmap_name: str, vmin: float, vmax: float, edges: bool = False,
               colors: np.ndarray | None = None):
    """Render the mesh (surface, or point cloud) into a 3-D axes.

    edges : draw thin black element boundaries -- with a cell_slab_surface
            this makes individual TET4 cells readable in cross-section.
    Returns the ScalarMappable for the caller's colorbar (None if no values).
    """
    import matplotlib.pyplot as plt

    style.apply()          # viewer typography is mandatory, never escapable
    ax.clear()
    cmap = plt.get_cmap(cmap_name)

    if surface is not None:
        if colors is not None:             # explicit per-triangle RGBA
            fc = colors
        else:
            fc = (face_colors(surface, values, cmap, vmin, vmax)
                  if values is not None else np.tile([0.75, 0.78, 0.82, 1.0],
                                                      (len(surface.tris), 1)))
        pc = Poly3DCollection(surface.verts[surface.tris], facecolors=fc,
                              edgecolors="k" if edges else "none",
                              linewidths=0.15 if edges else 0.0)
        ax.add_collection3d(pc)
    else:
        pts = mesh.nodes_si                               # [m]
        c = values if values is not None else np.zeros(len(pts))
        ax.scatter(pts[:, 0], pts[:, 1], pts[:, 2], c=c, cmap=cmap,
                   vmin=vmin, vmax=vmax, s=4)

    _equal_box(ax, mesh)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=_norm(vmin, vmax))
    return sm


# the four triangular faces of a TET4, as vertex-position masks
_TET4_FACES = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))


def index_color(indices):
    """Semi-unique RGBA per integer index -- the XCOMPUTE color(UIndex) hash.

        t     = double(index)
        omega = (0.5, 0.6, 0.1)
        r     = .5 - .5 sin(omega1 (t + 53))
        g     = .5 - .5 cos(omega2 (t + 53))
        b     = exp(-omega1 t) + .5 sin^2(omega3 t)

    Vectorized over an array of indices; returns (M, 4) float in [0, 1].
    """
    t = np.asarray(indices, dtype=np.float64)
    omega1, omega2 = 0.5, 0.6
    omega3 = omega2 - omega1
    r = 0.5 - 0.5 * np.sin(omega1 * (t + 53.0))
    g = 0.5 - 0.5 * np.cos(omega2 * (t + 53.0))
    beta = np.sin(omega3 * t)
    b = np.exp(-omega1 * t) + 0.5 * beta * beta
    out = np.ones((t.size, 4))
    out[:, 0], out[:, 1], out[:, 2] = r, g, b
    return out


def cell_slab_surface(mesh, axis: int = 2, lo: float | None = None,
                      hi: float | None = None) -> tuple[Surface | None, int]:
    """Surface of whole TET4 cells whose centroid lies in [lo, hi] along axis.

    A volume slice at element granularity: every kept tet contributes its four
    faces, so with edges drawn the individual cells read in cross-section --
    the boundary skin alone cannot show the interior discretization. Returns
    (surface, n_cells); None surface when the mesh carries no TET4 cells.
    """
    if not mesh.cell_conn or mesh.cell_types is None:
        return None, 0
    idx = np.asarray([c for c in mesh.cell_conn], dtype=np.int64)   # (M, nn)
    types = np.asarray(mesh.cell_types)
    tet = idx[types == 30]
    if tet.size == 0:
        return None, 0
    centroids = mesh.nodes_si[tet].mean(axis=1)                     # (M, 3) [m]
    z = centroids[:, axis]                                          # [m]
    keep = np.ones(len(z), dtype=bool)
    if lo is not None:
        keep &= z >= lo
    if hi is not None:
        keep &= z <= hi
    cells = tet[keep]
    tris = np.concatenate([cells[:, list(m)] for m in _TET4_FACES], axis=0)
    return Surface(mesh.nodes_si, tris), int(len(cells))


def viewer_direction(elev_deg: float, azim_deg: float) -> np.ndarray:
    """Unit vector pointing from the scene TOWARD the matplotlib 3-D camera.

    elev/azim are the axes' view angles in degrees; the camera sits at that
    spherical position looking at the origin, so this is its line of sight
    reversed -- the screen-space "up toward viewer" direction used to rank
    triangle depth for culling.
    """
    e, a = np.radians(elev_deg), np.radians(azim_deg)
    return np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])


def cap_triangles(surface: Surface, limit: int,
                  toward_viewer: np.ndarray) -> tuple[Surface, int]:
    """Drop the deepest triangles until the count fits `limit`.

    Depth is measured in screen space: each triangle centroid is projected on
    the unit vector pointing toward the viewer; the farthest (deepest in z)
    are culled first. Returns (kept surface, number culled). When the count
    already fits, the surface is returned unchanged with 0 culled.
    """
    n = len(surface.tris)
    if n <= limit:
        return surface, 0
    centroids = surface.verts[surface.tris].mean(axis=1)      # (M, 3) [m]
    depth = centroids @ np.asarray(toward_viewer, dtype=np.float64)   # [m]
    keep = np.sort(np.argsort(-depth)[:limit])                # nearest first
    return Surface(surface.verts, surface.tris[keep]), n - limit


def annotate_extrema(ax, surface: Surface | None, values: np.ndarray | None,
                     units: str = "") -> None:
    """Mark and label the peak min/max over the VISIBLE (surface) nodes.

    Restricting to surface vertices keeps the call-outs honest: an interior
    extremum would otherwise be annotated at a point hidden inside the mesh.
    """
    import matplotlib.pyplot as plt

    style.apply()
    if surface is None or values is None or len(surface.tris) == 0:
        return
    # Call-outs are overlay annotations, not scene geometry: disable mplot3d's
    # depth-sorting of artists so the explicit z-order wins and markers on the
    # far side of a solid stay visible instead of being occluded.
    ax.computed_zorder = False
    vis = np.unique(surface.tris)
    v = values[vis]
    finite = np.isfinite(v)
    if not finite.any():
        return
    vf = np.where(finite, v, np.inf)
    i_max = int(vis[np.argmax(np.where(finite, v, -np.inf))])
    i_min = int(vis[np.argmin(vf)])

    marks = [(i_max, "max", "^"), (i_min, "min", "v")]
    if i_max == i_min:
        marks = marks[:1]                       # constant field: one call-out
    for idx, tag, marker in marks:
        p = surface.verts[idx]                  # [m]
        ax.scatter(p[0], p[1], p[2], color=style.MARKER_COLOR, s=16,
                   marker=marker, depthshade=False, zorder=10)
        label = f"{tag} {values[idx]:.6g}" + (f" {units}" if units else "")
        ax.text(p[0], p[1], p[2], f"  {label}",
                fontsize=plt.rcParams["font.size"],   # tracks the global scale
                color=style.MARKER_COLOR, zorder=10)


def draw_points(ax, mesh, values: np.ndarray, cmap_name: str,
                vmin: float, vmax: float):
    """Point-cloud fallback for meshes without any surface elements."""
    import matplotlib.pyplot as plt

    style.apply()
    ax.clear()
    pts = mesh.nodes_si                                   # [m]
    pc = ax.scatter(pts[:, 0], pts[:, 1], pts[:, 2], c=values,
                    cmap=cmap_name, vmin=vmin, vmax=vmax, s=4)
    _equal_box(ax, mesh)
    return pc


def _norm(vmin: float, vmax: float):
    import matplotlib.colors as mcolors
    span = max(vmax - vmin, 1e-30)
    return mcolors.Normalize(vmin=vmin, vmax=vmin + span)


def _equal_box(ax, mesh):
    """Equal-aspect axes box centered on the mesh bounds (SI meters)."""
    lo, hi = mesh.bounds_si                               # [m]
    center = 0.5 * (lo + hi)
    half = float(np.max(hi - lo)) / 2.0 or 1.0
    ax.set_xlim(center[0] - half, center[0] + half)
    ax.set_ylim(center[1] - half, center[1] + half)
    ax.set_zlim(center[2] - half, center[2] + half)
    ax.set_box_aspect((1, 1, 1))
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_zlabel("z [m]")
