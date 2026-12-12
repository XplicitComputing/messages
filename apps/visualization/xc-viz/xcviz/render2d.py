"""
xcviz.render2d -- matplotlib 2-D drawing: planar projections + histograms.

The projection view collapses the SI-meter surface triangulation onto one of
the coordinate planes (XY / XZ / YZ) and draws filled contours of the nodal
values, so a volume solution reads as an engineering contour plot. The
histogram view shows the distribution of the same values -- together they
answer "where" and "how much" at a glance for the current iteration.
"""

from __future__ import annotations

import numpy as np

from . import style


PLANES = {"XY": (0, 1), "XZ": (0, 2), "YZ": (1, 2)}
PLANE_LABELS = {"XY": ("x [m]", "y [m]"), "XZ": ("x [m]", "z [m]"),
                "YZ": ("y [m]", "z [m]")}

# conventional engineering views, right-handed: top (XY) looks down -z from
# +z, front (XZ) looks along +y from -y, side (YZ) looks along -x from +x.
# The vector points toward the viewer -- screen-space depth ranking for culling.
VIEWER_DIRS = {"XY": np.array([0.0, 0.0, 1.0]),
               "XZ": np.array([0.0, -1.0, 0.0]),
               "YZ": np.array([1.0, 0.0, 0.0])}


def projection(ax, surface, values: np.ndarray, cmap_name: str, vmin: float,
               vmax: float, plane: str = "XY", n_levels: int = 24):
    """Filled-contour projection of nodal values onto a coordinate plane.

    surface : render3d.Surface (SI meters); its triangles are re-indexed into
              a matplotlib Triangulation on the two retained axes.
    """
    from matplotlib.tri import Triangulation

    style.apply()
    ax.clear()
    a, b = PLANES[plane]
    pts = surface.verts[:, [a, b]]                        # [m]
    tri = Triangulation(pts[:, 0], pts[:, 1], surface.tris)

    tcf = ax.tricontourf(tri, values, levels=n_levels, cmap=cmap_name,
                         vmin=vmin, vmax=vmax, extend="both")
    ax.triplot(tri, color="k", linewidth=0.15, alpha=0.25)  # faint mesh lines

    xl, yl = PLANE_LABELS[plane]
    ax.set_xlabel(xl)
    ax.set_ylabel(yl)
    ax.set_aspect("equal")
    return tcf


def annotate_extrema_2d(ax, surface, values: np.ndarray | None,
                        units: str, plane: str) -> None:
    """Mark and label the peak min/max in projected (screen) coordinates."""
    import matplotlib.pyplot as plt

    style.apply()
    if surface is None or values is None or len(surface.tris) == 0:
        return
    a, b = PLANES[plane]
    vis = np.unique(surface.tris)
    v = values[vis]
    finite = np.isfinite(v)
    if not finite.any():
        return
    i_max = int(vis[np.argmax(np.where(finite, v, -np.inf))])
    i_min = int(vis[np.argmin(np.where(finite, v, np.inf))])

    marks = [(i_max, "max", "^"), (i_min, "min", "v")]
    if i_max == i_min:
        marks = marks[:1]
    for idx, tag, marker in marks:
        p = surface.verts[idx][[a, b]]          # [m] projected
        ax.scatter(p[0], p[1], color=style.MARKER_COLOR, s=16,
                   marker=marker, zorder=5)
        label = f"{tag} {values[idx]:.6g}" + (f" {units}" if units else "")
        ax.annotate(label, xy=(p[0], p[1]), xytext=(6, 6),
                    textcoords="offset points",
                    fontsize=plt.rcParams["font.size"],   # tracks the scale
                    color=style.MARKER_COLOR, zorder=5)


def histogram(ax, values: np.ndarray, units: str, bins: int = 48):
    """Histogram of the current selection, with mean/median markers."""
    style.apply()
    ax.clear()
    v = np.asarray(values, dtype=np.float64).ravel()
    v = v[np.isfinite(v)]

    ax.hist(v, bins=bins, color="#4477aa", edgecolor="white", linewidth=0.3)
    if v.size:
        mean, median = float(v.mean()), float(np.median(v))
        lo, hi = float(v.min()), float(v.max())
        # peak markers stay black in every view (style.MARKER_COLOR)
        ax.axvline(lo, color=style.MARKER_COLOR, linestyle="-", linewidth=1.0,
                   label=f"min {lo:g}")
        ax.axvline(hi, color=style.MARKER_COLOR, linestyle="--", linewidth=1.0,
                   label=f"max {hi:g}")
        ax.axvline(mean, color="#cc3311", linestyle="--", linewidth=1.2,
                   label=f"mean {mean:g}")
        ax.axvline(median, color="#222222", linestyle=":", linewidth=1.2,
                   label=f"median {median:g}")
        ax.legend(loc="best")   # font follows the global scale

    ax.set_xlabel(f"value [{units}]" if units else "value")
    ax.set_ylabel("count")
