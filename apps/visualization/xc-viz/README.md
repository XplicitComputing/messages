# xc-viz

A Python 2D/3D visualizer for **XC-Messages** files (`*.xcs`, `*.xcg`,
`*.xco`), built on the open schema in this repository and its generated
Python bindings. Where `xc-fieldlab` (data-lab) is the terminal post-processor,
xc-viz takes the same data through a **graphical** path: shaded 3-D surfaces,
2-D contour projections, histograms, iteration seeking, and charted
statistics -- with the schema's dimensional conventions kept intact.

```
open .xcs/.xcg  ->  Session (mesh + per-iteration field series)
                ->  3-D surface | 2-D projection + histogram
                ->  statistics table / statistics-vs-iteration charts
```

## Package layout

```
xc-viz.py              GUI entry point (python3, no install step)
make_sample_data.py    generates the demo data set (all three layouts)
make_screenshots.py    regenerates screenshots/ headlessly (Agg backend)
screenshots/           README images -- drawn through the app's own code
xcviz/                 the library package
  units.py             unit-string parser + length-unit enum -> SI   (vendored from xclab)
  mesh.py              Topology *.xcg -> Mesh; boundary-face extraction (vendored)
  fields.py            Vector64 *.xco -> Field, layout resolution    (vendored)
  session.py           system/geometry sessions; _system_data/# and
                       _geometry_data/# iteration discovery;
                       system_summary() for the .xcs metadata view
  stats.py             descriptive statistics + per-iteration series
  clip.py              crinkle clip predicates (plane / box), SI meters
  style.py             chart typography (0.75x default fonts, black markers)
  charts.py            reusable chart builders (series chart, system info)
  render3d.py          matplotlib 3-D scene (Lambert-shaded surface),
                       screen-space triangle cap, region filter, extrema
                       call-outs, point-cloud fallback
  render2d.py          planar contour projections + histograms, call-outs
  app.py               Tkinter GUI shell
bindings/python/       generated python protobuf bindings (protoc 3.20.x)
schema/                the four .proto files + their README (license terms)
tests/                 unit tests (python unittest, headless Agg backend)
```

## Quickstart

```bash
# one-shot demo: generates data for all three layouts
python3 make_sample_data.py

# launch the GUI
python3 xc-viz.py                                   # open via dialogs
python3 xc-viz.py --system data/demo_system/system.xcs
python3 xc-viz.py --geometry data/demo_geometry/wiggles.xcg
python3 xc-viz.py --geometry data/demo_points/wiggles_nodes.xcg  # point cloud

# regenerate the README screenshots (headless)
python3 make_screenshots.py

# tests (headless)
bash tests/run_tests.sh
```

Python dependencies: `numpy`, `matplotlib` (Tkinter ships with CPython).
The generated bindings need a protobuf runtime compatible with the generator
(3.20.x); from this checkout they are picked up automatically from
`bindings/python`.

## Demo subject

The demo geometry is **wiggles.xcg** (bundled under `data_src/`): a wavy
benchmark solid with 40,527 nodes, 183,292 TET4 cells and an explicit
40,600-triangle boundary face set carrying region ids 1..13 (sides / top /
bottom / x-bands). Two adoption details matter:

* **Units re-stamped.** The file's coordinates are meters but
  `mesh_control.length_units` says 2 (= mm); per the schema convention
  ("files written under the old enum must be re-stamped") the adopted copy is
  re-stamped to 0 (meters) so SI stays consistent end to end.
* **Explicit faces preferred for display.** The face set is what the writer
  exported as the visual skin, carries region ids for filtering, and avoids
  the O(cells) pairwise cancellation of the 183k-cell volume (surface extract:
  ~0.07 s vs seconds). The cell volume still feeds divergence-theorem checks.

The carried field is a traveling wave across the sheet,
`T = 300 + 50 sin(2 pi x/Lx - 2 pi t/6) cos(2 pi y/Ly)` [K], with a matching
in-plane pulsation velocity; band [250, 350] by construction.

## Session layouts

**System mode** -- one `*.xcs` (`Messages::System`) setup file; the geometry
is resolved from `system.referenced_files`, then `meta.directory`, then a lone
sibling `*.xcg`:

```
demo_system/
  system.xcs                     Messages::System
  wiggles.xcg                    referenced Messages::Topology
  _system_data/
    1/ temperature.xco velocity.xco
    2/ ...                       iteration directories are plain integers
    ...6/
```

**Geometry mode** -- one `*.xcg` (`Messages::Topology`) loaded directly:

```
demo_geometry/
  wiggles.xcg                    Messages::Topology
  _geometry_data/
    1/ temperature.xco velocity.xco
    ...6/
```

An iteration is any numerically-named subdirectory of the data root, sorted by
integer value. Each `*.xco` (`Messages::Vector64`) becomes one frame of a
named field series; frames whose node count disagrees with the mesh are
skipped with a warning in the status bar.

## GUI tour

* **Field list** -- every named field found across iterations; select one.
* **Component** -- `magnitude` (Euclidean norm, vector fields) or an index.
* **View** -- 3-D shaded surface of the mesh's external boundary, or 2-D:
  a filled-contour projection onto XY/XZ/YZ plus a histogram with mean/median
  markers.
* **Lock color range across iterations** (default on) -- one fixed scale for
  the whole series so iteration-to-iteration differences stay visually
  honest; unlock for per-iteration auto-range.
* **Color by region (index hash)** -- colorize faces by element id through
  the XCOMPUTE `color(UIndex)` hash (`render3d.index_color`): semi-unique
  RGBA per index, no colormap involved.
* **Region filter** -- restrict the displayed surface to one element region
  id (`spatial.proto` Zones / `Elements.element_ids`); choices come from the
  loaded mesh ("All" plus every id present).
* **System info...** -- parsed `Messages::System` metadata: identity, referenced
  geometry, models/algorithms/dofs, and physical constants (`Record64` ->
  `Vector64` literals with their unit strings), rendered by `xcviz.charts`.
* **Clipping (crinkle)** -- a clip *plane* (normal preset ±X/±Y/±Z plus an
  offset slider over the mesh bounds) and a clip *box* (six spinboxes in SI
  meters, seeded from the bounds, resettable). Both are crinkle cuts: whole
  elements survive iff their centroid passes every active predicate -- no
  sliced triangles, geometry stays conformal to the mesh. Predicates are
  evaluated in SI meters.
* **Render limits** -- a configurable triangle cap (default 100,000). When
  the displayed count exceeds it, triangles are culled by screen-space depth:
  centroids are projected on the toward-viewer direction and the deepest in z
  are dropped first until the count fits. The `tris` readout reports the
  rendered count, how many the cap culled, and whether clipping is active.
* **Labels and call-outs** -- every chart carries an object+data title
  (mesh · field [units] · iteration), axis labels in SI meters, colorbar unit
  labels, and peak min/max markers with value call-outs over the *visible*
  (surface) nodes. In-scene text runs at `xcviz.style.FONT_SCALE = 0.75`
  (1.5x the earlier half-scale, per request); the render entry points apply
  the scale themselves, so no chart can escape it.
* **Bottom-middle strip** -- seek controls (prev/slider/next/Play/speed),
  the helper/status text, and view tools (controls pane toggle, reset view)
  consolidated in one bottom row; the side control pane is collapsible so the
  scene can claim its width.
* **Camera** -- mouse wheel zooms (axis limits rescale, so grid and tick scale
  follow), middle-button hold-and-drag rotates, right-button drag pans in the
  camera's right/up axes, "reset view" returns to the default orbit at zoom 1
  with pan cleared. Camera state persists across redraws. The view-control
  strip under the canvas is themed text buttons (reset view / save png) --
  matplotlib's PNG-icon toolbar was unreadable in dark mode.
* **Selection color** -- highlighting or selecting any item uses `#0E445D`
  (`theme` palette key `sel`, both light and dark modes).
* **Mode-aware widgets** -- the projection-plane combo is enabled only in 2-D;
  cell slab and index-hash coloring only in 3-D; irrelevant controls disable
  themselves instead of inviting dead clicks.
* **Default color map** -- jet.
* **Iteration bar** -- prev/next buttons, slider, and a looping Play with
  selectable speed for seeking through the series.
* **Statistics panel** -- min / p5 / median / mean / std / rms / p95 / max of
  the current selection (population std: the nodal set *is* the sample).
* **Statistics vs iteration...** -- charts any metric across all iterations
  beside a numeric table.

## Conventions (inherited from the schema and xc-fieldlab)

* **Spatial-physical consistency**: node coordinates stay in the file's local
  length units on the `Mesh`; every derived/displayed quantity (surface
  geometry, axis extents, volumes) is computed in SI meters via the
  `length_units` enum (0-8: m cm mm um km in ft yd mi). Field values keep
  their own unit string literals -- displayed, never silently converted.
* **Vector64 layout**: per-node channel interleaving (the convention of
  `examples/hello_vector`), resolved via the message flag / `size_hint` /
  mesh node count as in `xcviz.fields`.
* **Element types**: xcompute-server `common/element_types.h` codes; linear
  types NODE1/LINE2/TRI3/QUAD4/TET4/HEX8 are supported by the surface and
  projection machinery.

## Limitations (honest ones)

* Rendering is matplotlib: comfortable up to ~10^5 triangles; beyond that,
  prefer a VTK-based viewer. The triangle cap exists precisely to keep
  pathological meshes drawable.
* The cap ranks depth with the axes' default view angles (elev 30°, azim -60°
  in 3-D; the conventional engineering view per projection plane in 2-D).
  Rotating the 3-D view resets on redraw, so screen-space culling stays
  deterministic rather than view-dependent.
* The display surface is rebuilt per redraw (boundary extraction + clip);
  fine for meshes up to ~10^5 faces, not a streaming renderer.
* `magnitude` requires >= 2 components (a scalar field has no norm).
* Pure node-cloud topologies (no cells/faces) render as 3-D point clouds;
  the 2-D projection needs a surface.

## GPU backend and dark mode

**GPU view (optional).** `xcviz.gpu` is a moderngl-backed interactive window
for meshes too large for the matplotlib path: triangles/points rasterized on
the GPU at frame rate, orbit camera (drag to rotate, wheel to zoom, ESC to
close), driven from Tk's event loop so there is no second mainloop. The look
follows xcompute-client: `xcviz.style_bits` ports style.h verbatim and
`xcviz.gpu_shaders` carries the client's raster-vertex/raster-fragment GLSL
(HasStyle, MVP via VIEW_PROJECTION, DISPLACEMENTS/ANIMATE, point-size logic,
illumination/shine in global space, saturation mix, SELECTED highlight in
xcBlue, TRANSPARENT/PULSING/BLINKING). The xc-viz extension is marked in the
shader source: per-cell centroid (location 5) and region id (location 6)
attributes plus clip/region uniforms, so the crinkle clip and region filter
evaluate on the GPU with whole-element semantics -- a rejected cell collapses
wholly outside the clip volume instead of being sliced.

moderngl is an OPTIONAL dependency: without it the GUI simply reports that the
GPU view needs `pip install moderngl`, and every other feature (including all
screenshots and tests) runs on matplotlib as before.

**Dark mode.** The toolbar's "dark mode" checkbox switches operation to a
two-tone scheme (`xcviz.theme`): GUI chrome dark grey (#383b3e), scene darker
still -- charcoal (#232629) for the matplotlib figure/axes and the GPU clear
color -- so field colors keep contrast against a near-black backdrop. Tk
widgets are restyled directly (ttk via a clam override); mplot3d panes darken
to match; the toggle is reversible.

![gui](screenshots/0_gui.png)
*Typical GUI view for xc-viz (dark mode).*

## Screenshots

Generated headlessly by `make_screenshots.py` through the same library entry
points the GUI uses, so these images are the app's own output.


![hero](screenshots/00_hero_sinusoid.png)
*Traveling wave over the wiggles benchmark solid (40.5k nodes / 183k TET4
 cells): diverging color map centered on 300 K, Lambert-shaded, black min/max
call-outs. All 3-D demo views are shaded; none ships unshaded.*

![system info](screenshots/01_system_info.png)
*System setup metadata parsed from `*.xcs` (`concept.proto`): models,
algorithms, and physical constants carried as `Record64` unit-tagged literals.*

![clip plane reversed](screenshots/02_clip_plane_reversed.png)
*Crinkle clip plane with the cut direction reversed (x <= 0.457 m kept):
element-level centroid test, no sliced triangles; the jagged edge is the cut
through whole faces.*

![vector magnitude](screenshots/03_vector_magnitude.png)
*Multi-component `Vector64` shown as magnitude (Euclidean norm over components).*

![yz projection](screenshots/04_projection_yz.png)
*YZ planar projection with peak call-outs, beside the value histogram.*

![series chart](screenshots/05_series_chart.png)
*Post-processing series over 24 iterations with a min–max envelope; the five
statistic curves ride on top, min/max in black. (Sampled extrema hug the band
edges every iteration -- 40k nodes always catch a crest and a trough; the std
curve is where the wave evolution reads.)*

![point cloud](screenshots/06_point_cloud.png)
*Node-only topology (dimensionality-0 `Elements`, no connectivity) rendered as
a 3-D point cloud.*

![region filter](screenshots/07_region_filter.png)
*Region filter isolating element id 4 (the top sheet patch) -- `spatial.proto`
Zones / face region ids from the writer's boundary set.*

![clip plane z](screenshots/09_clip_plane_z.png)
*Crinkle clip in Z at mid-height halves the solid (lower half kept): the cell
band sitting exactly at the cut shows the clipped faces/cells as discrete
TET4s, while the remaining unclipped skin stays visible below it -- element-
level centroid test, no sliced triangles. The GUI's plane presets carry
±X/±Y/±Z with an offset slider over the bounds.*

![cell slice](screenshots/10_cell_slice.png)
*Cell slice: whole TET4 centroids inside a thin Z band, drawn with element
edges -- the boundary skin alone cannot show the interior discretization.
The GUI carries this as "show cells (Z slab)", composed OVER the (clipped)
skin so cells and remaining faces stay visible together.*

![clip box cap](screenshots/08_clip_box_cap.png)
*Crinkle clip box over the left half of the solid plus the screen-space
triangle cap: kept/culled counts in the title. A small window on the skin
yields scattered fragments -- a half-space box reads as a clipped body.*

![region colors](screenshots/11_region_colors.png)
*Regions colorized by the XCOMPUTE `color(UIndex)` index hash (semi-unique
RGBA per element id): top sheet, hole walls, sides and bottom each take their
own hue. The GUI carries this as "color by region (index hash)".*

## License

BSD-3-Clause, as the XC-Messages schema and this repository. The vendored
`units.py` / `mesh.py` / `fields.py` derive from `apps/data-lab/xclab`
(c) Xplicit Computing, Inc.
