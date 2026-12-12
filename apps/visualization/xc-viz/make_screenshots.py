#!/usr/bin/env python3
"""
make_screenshots -- generate the README screenshots headlessly (Agg backend).

Every image is drawn through the same library entry points the GUI uses
(render3d / render2d / charts), so a screenshot is the app's own output, not
a re-implementation. Run after make_sample_data.py:

    python3 make_sample_data.py && python3 make_screenshots.py

Outputs into ./screenshots/ (referenced by README.md).
"""
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)

import matplotlib
matplotlib.use("Agg")

import numpy as np
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

import xcviz  # typography installs at import, before any artist exists
from xcviz import (ClipBox, ClipPlane, ClipSet, charts, component_values,
                   global_range, open_session, render2d, render3d, series_table)

OUT = os.path.join(_ROOT, "screenshots")
DATA = os.path.join(_ROOT, "data")
DPI = 110


def _save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    fig.tight_layout()
    fig.savefig(path, dpi=DPI)
    plt.close(fig)
    print(f"wrote {os.path.relpath(path, _ROOT)}")


def main():
    s = open_session(system_path=os.path.join(DATA, "demo_system", "system.xcs"))
    # iteration 4: the dipole-modulated pulse crosses the surface with strong
    # banding (at t=3 the radial sine vanishes on r=R and the ball is flat)
    vals = component_values(s.frame("temperature", 4), 0)
    glo, ghi = global_range(s, "temperature", 0)
    full = render3d.mesh_surface(s.mesh)

    # -- 00 hero: traveling wave, diverging map, Lambert-shaded ------------- #
    fig = plt.figure(figsize=(7.5, 6))
    ax = fig.add_subplot(111, projection="3d")
    sm = render3d.draw_scene(ax, s.mesh, full, vals, "seismic", glo, ghi)
    ax.view_init(elev=35, azim=-60)     # iso over the wavy sheet
    ax.set_title("demo-wiggles · temperature [K] · iteration 4 — traveling wave")
    render3d.annotate_extrema(ax, full, vals, "K")
    fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.02).set_label("K")
    _save(fig, "00_hero_sinusoid.png")

    # -- 01 system setup metadata (.xcs) ------------------------------------ #
    fig = plt.figure(figsize=(7, 3.9))
    charts.draw_system_info(fig.add_subplot(111), s.system_summary())
    _save(fig, "01_system_info.png")

    # -- 02 crinkle clip plane, cut direction REVERSED (keep x <= mid) ------ #
    mid = 0.457                                          # [m] sheet midpoint
    clip_r = ClipSet([ClipPlane(origin=[mid, 0, 0], normal=[-1, 0, 0])])
    surf_r = render3d.mesh_surface(s.mesh, clip=clip_r)
    fig = plt.figure(figsize=(6.5, 5))
    ax = fig.add_subplot(111, projection="3d")
    sm = render3d.draw_scene(ax, s.mesh, surf_r, vals, "turbo", glo, ghi)
    ax.set_title(f"crinkle clip plane, cut reversed (x <= {mid} m kept) — iteration 4")
    fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.02).set_label("K")
    _save(fig, "02_clip_plane_reversed.png")

    # -- 03 vector magnitude (multi-component Vector64) --------------------- #
    mv = component_values(s.frame("velocity", 4), "magnitude")
    fig = plt.figure(figsize=(6.5, 5))
    ax = fig.add_subplot(111, projection="3d")
    sm = render3d.draw_scene(ax, s.mesh, full, mv, "viridis", 0.0, np.sqrt(2.0))
    ax.set_title("demo-wiggles · velocity magnitude [m/s] · iteration 4")
    fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.02).set_label("m/s")
    _save(fig, "03_vector_magnitude.png")

    # -- 04 YZ projection + histogram ---------------------------------------- #
    fig = plt.figure(figsize=(9, 4))
    ax1 = fig.add_subplot(121)
    ax2 = fig.add_subplot(122)
    tcf = render2d.projection(ax1, full, vals, "turbo", glo, ghi, plane="YZ")
    ax1.set_title("demo-wiggles · temperature [K] · iteration 4 — YZ projection")
    render2d.annotate_extrema_2d(ax1, full, vals, "K", "YZ")
    fig.colorbar(tcf, ax=ax1, shrink=0.85, label="K")
    render2d.histogram(ax2, vals, "K")
    ax2.set_title("demo-wiggles · temperature [K] · iteration 4 — distribution")
    _save(fig, "04_projection_yz.png")

    # -- 05 statistics vs iteration (post-processing series) ---------------- #
    tab = series_table(s, "temperature", 0)
    fig = plt.figure(figsize=(7.5, 4.5))
    charts.draw_series_chart(fig.add_subplot(111), tab,
                             title="temperature [K] — statistics vs iteration (component 0)",
                             ylabel="statistic [K]")
    _save(fig, "05_series_chart.png")

    # -- 06 point-cloud topology (dimensionality-0 Elements) ---------------- #
    p = open_session(geometry_path=os.path.join(DATA, "demo_points", "wiggles_nodes.xcg"))
    pv = component_values(p.frame("temperature", 2), 0)
    fig = plt.figure(figsize=(6.5, 5))
    ax = fig.add_subplot(111, projection="3d")
    pc = render3d.draw_points(ax, p.mesh, pv, "turbo", *global_range(p, "temperature", 0))
    ax.set_title("node-only topology (no connectivity) — temperature [K] · iteration 2")
    fig.colorbar(pc, ax=ax, shrink=0.6, pad=0.02).set_label("K")
    _save(fig, "06_point_cloud.png")

    # -- 07 region filter (element region ids / Zones) ----------------------- #
    surf_f = render3d.mesh_surface(s.mesh, region_id=4)   # top sheet patch
    fig = plt.figure(figsize=(6.5, 5))
    ax = fig.add_subplot(111, projection="3d")
    sm = render3d.draw_scene(ax, s.mesh, surf_f, vals, "turbo", glo, ghi)
    ax.set_title("region filter: element id 4 (top sheet) — turbo [K] · iteration 4")
    fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.02).set_label("K")
    _save(fig, "07_region_filter.png")

    # -- 09 crinkle clip in Z at mid-height + cell band at the cut ----------- #
    # The halving plane keeps the lower shell; a thin band of whole TET4s
    # sitting exactly at the cut makes the clipped faces/cells read as cells,
    # while the remaining skin stays visible below it.
    z_mid = -0.076                                       # [m] mid-height
    clip_z = ClipSet([ClipPlane(origin=[0, 0, z_mid], normal=[0, 0, -1])])
    surf_z = render3d.mesh_surface(s.mesh, clip=clip_z)
    slab, n_cells = render3d.cell_slab_surface(s.mesh, axis=2,
                                               lo=z_mid - 0.003, hi=z_mid + 0.003)
    fig = plt.figure(figsize=(6.5, 5))
    ax = fig.add_subplot(111, projection="3d")
    sm = render3d.draw_scene(ax, s.mesh, surf_z, vals, "turbo", glo, ghi)
    fc = render3d.face_colors(slab, vals, plt.get_cmap("turbo"), glo, ghi)
    ax.add_collection3d(Poly3DCollection(slab.verts[slab.tris], facecolors=fc,
                                         edgecolors="k", linewidths=0.15))
    ax.view_init(elev=38, azim=-60)     # look into the cutaway bowl
    ax.set_title(f"crinkle clip in Z at mid-height (lower half kept) + "
                 f"{n_cells:,}-cell band at the cut — iteration 4")
    fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.02).set_label("K")
    _save(fig, "09_clip_plane_z.png")

    # -- 10 cell slice: whole TET4 centroids in a thin Z band ---------------- #
    slab, n_cells = render3d.cell_slab_surface(s.mesh, axis=2,
                                               lo=z_mid - 0.003, hi=z_mid + 0.003)
    fig = plt.figure(figsize=(6.5, 5))
    ax = fig.add_subplot(111, projection="3d")
    sm = render3d.draw_scene(ax, s.mesh, slab, vals, "turbo", glo, ghi, edges=True)
    # zoom window around the middle hole so individual TET4s resolve
    x0, x1 = 0.32, 0.60
    y0, y1 = 0.05, 0.26
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_zlim(z_mid - 0.02, z_mid + 0.02)
    ax.set_box_aspect((x1 - x0, y1 - y0, 0.04))
    ax.view_init(elev=35, azim=-60)
    ax.set_title(f"cell slice: {n_cells:,} TET4 centroids in z in [{z_mid - 0.003:.3f}, {z_mid + 0.003:.3f}] m (zoom)")
    fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.02).set_label("K")
    _save(fig, "10_cell_slice.png")

    # -- 11 regions colorized by the color(UIndex) index hash ---------------- #
    surf_r, ids_r = render3d.mesh_surface(s.mesh, with_ids=True)
    fig = plt.figure(figsize=(6.5, 5))
    ax = fig.add_subplot(111, projection="3d")
    render3d.draw_scene(ax, s.mesh, surf_r, None, "turbo", 0.0, 1.0,
                        colors=render3d.index_color(ids_r))
    ax.view_init(elev=35, azim=-60)
    ax.set_title("regions colorized by color(UIndex) index hash — face ids")
    _save(fig, "11_region_colors.png")

    # -- 08 crinkle clip box + triangle cap ---------------------------------- #
    # box over the LEFT HALF of the solid: a small window on the skin yields
    # scattered fragments, a half-space box reads as a clipped body
    box = ClipSet([ClipBox(lo=[-0.01, -0.01, -0.16], hi=[0.457, 0.31, 0.01])])
    surf_b = render3d.mesh_surface(s.mesh, clip=box)
    # cap at 60% of the kept faces: culling is visible but the solid stays
    # readable (a fixed tiny limit once left "a few triangles" on screen)
    n_kept = len(surf_b.tris)
    surf_k, culled = render3d.cap_triangles(
        surf_b, max(1, int(0.6 * n_kept)), render3d.viewer_direction(30, -60))
    fig = plt.figure(figsize=(6.5, 5))
    ax = fig.add_subplot(111, projection="3d")
    sm = render3d.draw_scene(ax, s.mesh, surf_k, vals, "turbo", glo, ghi)
    ax.set_title(f"crinkle clip box + triangle cap (kept {n_kept:,}, "
                 f"culled {culled:,}) — iteration 4")
    render3d.annotate_extrema(ax, surf_k, vals, "K")
    fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.02).set_label("K")
    _save(fig, "08_clip_box_cap.png")


if __name__ == "__main__":
    main()
