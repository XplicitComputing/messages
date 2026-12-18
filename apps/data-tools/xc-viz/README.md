# xc-viz

A 2D/3D **WebGL browser visualizer** for **XC-Messages** files (`*.xcs`,
`*.xcg`, `*.xco`), built on the open schema in this repository and its
generated Python bindings. Where `xc-fieldlab` (data-lab) is the terminal
post-processor, xc-viz takes the same data through a **graphical** path: a
Python backend decodes the schema and serves typed-array blobs over HTTP; a
zero-dependency browser frontend renders them with WebGL2 -- shaded 3-D
surfaces at frame rate, 2-D contour projections, histograms, iteration
seeking, GPU crinkle clipping, and charted statistics -- with the schema's
dimensional conventions kept intact.

```
open .xcs/.xcg  ->  Session (mesh + per-iteration field series)   [Python backend]
                ->  JSON descriptors + binary typed-array blobs    [/api routes]
                ->  WebGL2 scene | 2-D projection + histogram      [browser frontend]
                ->  statistics table / statistics-vs-iteration charts
```

The conversion from the Tkinter/matplotlib desktop app keeps every feature and
every convention: the vendored schema loaders are untouched, the look is still
xcompute-client's GLSL (now served to the browser as the single source of
truth), and crinkle clipping / region filtering run **on the GPU** with
whole-element semantics -- what used to be an optional moderngl window is now
the renderer itself.

## Package layout

```
xc-viz.py              entry point: serves the app + opens the browser (python3)
make_sample_data.py    generates the demo data set (all three layouts) over the committed geometries
make_colormaps.py      bakes matplotlib LUTs into web/js/colormaps.js (build-time only)
make_screenshots.py    regenerates screenshots/ through the live app (playwright)
screenshots/           README images (see provenance note below)
web/                   the frontend -- zero dependencies, native ES modules
  index.html           one dark panel: toolbar / control pane / scene / iteration bar
  css/style.css        chrome; theme tokens arrive from /api/env at boot
  js/main.js           app shell: state, UI wiring, playback, overlays, modals,
                       automation hooks (window.xcViz) for the screenshot tool
  js/api.js            fetch wrappers + binary blob parsers (layout per xcviz.api)
  js/renderer.js       WebGL2 scene: one program driven by the style.h bitfield;
                       skin / slab / edge draw passes, cap-cull index buffer
  js/camera.js         orbit camera + look_at/perspective/ortho (column-major)
  js/coloring.js       selection scalars, per-triangle colors, extrema, normals
  js/crinkle.js        client mirror of xcviz.clip predicates (readout + cap ranking)
  js/slab.js           cell-slice overlay geometry (whole TET4s in a thin Z band)
  js/indexcolor.js     the XCOMPUTE color(UIndex) hash port
  js/cmap.js           color-map sampling over the baked LUTs (+ band quantization)
  js/colormaps.js      GENERATED uint8 LUT data (make_colormaps.py; do not edit)
  js/views2d.js        histogram panel + projection axis labels (canvas 2D)
  js/charts.js         series chart, numeric table, system-info panel
xcviz/                 the backend package -- schema decoding and statistics only
  units.py             unit-string parser + length-unit enum -> SI   (vendored from xclab)
  mesh.py              Topology *.xcg -> Mesh; boundary-face extraction (vendored;
                       with_owner ids feed the GPU region filter)
  fields.py            Vector64 *.xco -> Field, layout resolution    (vendored)
  session.py           system/geometry sessions; _system_data/# and
                       _geometry_data/# iteration discovery;
                       system_summary() for the .xcs metadata view
  stats.py             descriptive statistics + per-iteration series
  clip.py              crinkle clip predicates (plane / box), SI meters
  theme.py             light/dark palette tokens -- single source, served to the css
  style_bits.py        xcompute-client style.h bitfield port -- served to the shaders'
                       driver code via /api/env
  gpu_shaders.py       client-derived GLSL ES 3.00 (WebGL2) -- single source,
                       served verbatim; ATTRIBUTE_LOCATIONS bound at link time
  api.py               session registry + JSON/binary payload builders;
                       display-surface assembly and blob layout contracts
  server.py            stdlib HTTP surface (ThreadingHTTPServer, loopback default)
bindings/python/       generated python protobuf bindings (protoc 3.20.x)
schema/                the four .proto files + their README (license terms)
tests/                 unit tests: test_xcviz.py (python) + test_web.mjs (node smoke)
```

## Quickstart

```bash
# one-shot demo data for all three layouts (idempotent; gitignored artifacts)
python3 make_sample_data.py

# launch the app (serves http://127.0.0.1:8790 and opens your browser)
python3 xc-viz.py
python3 xc-viz.py --system data/demo_system/system.xcs     # pre-open a session
python3 xc-viz.py --geometry data/demo_geometry/ball.xcg   # point cloud / surfaces
python3 xc-viz.py --port 9000 --no-browser                 # headless serving

# regenerate the README screenshots (needs playwright + chromium)
python3 make_screenshots.py

# tests (headless; python unittest + node smoke test when node exists)
bash tests/run_tests.sh
```

Python dependencies: `numpy` and a protobuf runtime compatible with the
generator (the bindings in `bindings/python` are picked up automatically from
this checkout). **No matplotlib, no Tkinter, no browser-side packages** -- the
frontend is plain ES modules + WebGL2. Build-time extras only:
matplotlib for `make_colormaps.py`, playwright for `make_screenshots.py`.

The browser cannot open files on the server's filesystem by itself: the Open
dialog takes a **server-side path** (or one of the bundled demo entries), and
the backend resolves geometry + iteration data beside it, exactly as the CLI
do. Sessions are keyed by a short hash of the source path, so reopening is
idempotent and a page reload restores its session from the URL hash.

## Demo subject

The committed demo solid is **ball.xcg** -- Xplicit Computing's intentional
compact benchmark (the "quarter-ball cutaway" ball): a watertight faceted
sphere, R ~ 0.05 m, with 1,800 nodes and 9,886 TET4 cells shipped in local mm
units (`mesh_control.length_units` = 2; the SI conversion keeps every derived
and displayed quantity in meters -- global physical quantities stay SI no
matter what the file stamps). It is small enough to stream instantly, and it
exercises the cell-derived boundary path that explicit-face meshes bypass:
interior faces cancel in pairs during extraction (all ~1,860 boundary edges are
shared by exactly two faces -- watertight), and owner element ids feed the GPU
region filter. The skin and cells split across the x=0 plane into two
hemisphere region ids (-x half = 0, +x half = 1); cutaway views come from the
region filter and crinkle clips over this solid rather than from missing
geometry. When a topology DOES carry an explicit face set (larger benchmark
solids do), it remains the preferred display skin -- writer-exported visual
surface with region ids, avoiding the O(cells) cancellation.

**ball_nodes.xcg** is the same solid as a pure node cloud (dimensionality-0
`Elements`, no connectivity): the point-cloud fallback path.

Iteration data is synthesized by `make_sample_data.py` over all three layouts
(idempotent; artifacts match the repo's gitignore patterns), carrying the
documented traveling wave:

    T = 300 + 50 sin(2 pi x/Lx - 2 pi t/6) cos(2 pi y/Ly)   [K]
    v = ramp(r) * (sin phi, cos phi, 0)                      [m s^-1]

Band [250, 350] by construction -- on this mesh every iteration spans ~99.5 K
of it; the radial ramp keeps |v| in [0.15, 1] < sqrt(2) so the magnitude view
carries a meaningful locked range (a constant-magnitude pulsation would
degenerate one). The system layout adds a `Messages::System` setup
file ("demo-ball-system") with the referenced geometry resolved from a sibling
`*.xcg`, an advecting thermal model, and Record64 physical constants carried as
Vector64 unit-tagged literals -- the metadata the System info view renders.

## Session layouts

**System mode** -- one `*.xcs` (`Messages::System`) setup file; the geometry
is resolved from `system.referenced_files`, then `meta.directory`, then a lone
sibling `*.xcg`:

```
demo_system/
  system.xcs                     Messages::System
  ball.xcg                    referenced Messages::Topology
  _system_data/
    1/ temperature.xco velocity.xco
    2/ ...                       iteration directories are plain integers
    ...6/
```

**Geometry mode** -- one `*.xcg` (`Messages::Topology`) loaded directly:

```
demo_geometry/
  ball.xcg                    Messages::Topology
  _geometry_data/
    1/ temperature.xco velocity.xco
    ...6/
```

An iteration is any numerically-named subdirectory of the data root, sorted by
integer value. Each `*.xco` (`Messages::Vector64`) becomes one frame of a
named field series; frames whose node count disagrees with the mesh are
skipped with a warning in the status bar.

## UI tour

The panel mirrors the desktop window control-for-control:

* **Field list** -- every named field found across iterations; select one.
* **Component** -- `magnitude` (Euclidean norm, vector fields) or an index;
  magnitude appears only when the field has >= 2 components.
* **View** -- 3-D shaded surface of the mesh's external boundary, or 2-D: a
  banded contour projection onto XY/XZ/YZ plus a histogram with mean/median
  markers beside it. Point clouds disable 2-D (a node set has no surface).
* **Lock color range across iterations** (default on) -- one fixed scale for
  the whole series so iteration-to-iteration differences stay visually
  honest; unlock for per-iteration auto-range. The locked scale is computed
  server-side (`stats.global_range`, cached) -- never re-derived in JS.
* **Color by region (index hash)** -- colorize faces by element id through
  the XCOMPUTE `color(UIndex)` hash (`web/js/indexcolor.js`, ported from
  `render3d.index_color`): semi-unique RGBA per index, no colormap involved.
  Cell-derived boundaries now carry owner ids too, so this works on meshes
  without an explicit face set (the desktop app silently fell back there).
* **Region filter** -- restrict the displayed surface to one element region
  id (`spatial.proto` Zones / `Elements.element_ids`); choices come from the
  loaded mesh ("All" plus every id present). Evaluated on the GPU per element;
  a CPU mirror keeps the tris readout and call-outs honest.
* **System info...** -- parsed `Messages::System` metadata: identity,
  referenced geometry, models/algorithms/dofs, and physical constants
  (`Record64` -> `Vector64` literals with their unit strings), rendered by
  `web/js/charts.js` in the desktop document's line structure.
* **Clipping (crinkle)** -- a clip *plane* (normal preset ±X/±Y/±Z plus an
  offset slider over the mesh bounds) and a clip *box* (six number inputs in
  SI meters, seeded from the bounds, resettable). Both are crinkle cuts: whole
  elements survive iff their centroid passes every active predicate -- no
  sliced triangles, geometry stays conformal to the mesh. Predicates are
  evaluated in SI meters **on the GPU** (plane AND box conjunction, one uniform
  bundle); dragging a slider moves uniforms only -- zero buffer traffic.
* **Render limits** -- an optional triangle cap (checkbox + limit input;
  desktop defaults kept: on, 100,000). When the visible count exceeds it,
  triangles are culled by screen-space depth: centroids project on the
  toward-viewer direction and the deepest are dropped first until the count
  fits -- now ranked against the *live* camera (the desktop pinned default
  angles because matplotlib reset views; free orbit makes that moot). Uncheck
  it to draw everything: the GPU path renders millions of triangles at frame
  rate. The `tris` readout reports the rendered count, cap culls and clip state.
* **Labels and call-outs** -- every view carries an object+data title
  (mesh · field [units] · iteration), SI-meter bounds readouts, projection axis
  labels in SI meters, colorbar unit labels, and peak min/max markers with
  value call-outs over the *visible* (surface) nodes -- black markers in every
  view (`theme.MARKER`), projected through the live camera matrix.
* **Bottom-middle strip** -- seek controls (prev/slider/next/Play/speed), the
  helper/status text and the controls-pane toggle consolidated in one bottom
  row; the side control pane is collapsible so the scene can claim its width.
  The view tools under the canvas are themed text buttons (reset view / save png).
* **Camera** -- mouse wheel zooms (perspective distance or ortho window scale,
  clamped like the desktop GPU view), left-drag rotates, right-drag pans in
  the camera's right/up axes, "reset view" returns to the default orbit at
  elev 30° / azim −60° with pan cleared. Camera state persists across redraws and
  mode switches; 2-D snaps to the conventional engineering views (top looks
  down −z, front along +y, side along −x) at equal aspect.
* **Selection color** -- highlighting or selecting any item uses `#0E445D`
  (`theme` palette key `sel`, both light and dark modes), applied through the
  CSS custom property seeded from `/api/env`.
* **Mode-aware widgets** -- the projection-plane combo is enabled only in 2-D;
  cell slab and index-hash coloring only in 3-D; irrelevant controls disable
  themselves instead of inviting dead clicks.
* **Default color map** -- jet. The seven maps are baked uint8 LUTs sampled
  from matplotlib (`make_colormaps.py`), so colors match the desktop renders.
* **Iteration bar** -- prev/next buttons, slider, and a looping Play with
  selectable speed (500/250/100/50 ms, default 250) for seeking through the
  series; frames arrive as FP32 blobs, cached client-side (oldest-first
  eviction) and race-guarded while seeking fast.
* **Statistics panel** -- min / p5 / median / mean / std / rms / p95 / max of
  the current selection, computed server-side by `xcviz.stats.summarize`
  (population std: the nodal set *is* the sample) and formatted with Python
  `%g` parity (`web/js/fmt.js`).
* **Statistics vs iteration...** -- charts any metric across all iterations
  beside a numeric table: min–max envelope first, then max/mean/min/std/rms
  curves with markers, min/max in black -- the desktop chart's conventions,
  drawn on canvas from `stats.series_table` data.
* **Save png** -- composites backdrop + GL frame + call-out overlay into
  `xc-viz-view.png`, the desktop button's intent and filename.

## HTTP surface (loopback only)

| route | meaning |
|---|---|
| `GET /`, `/js/...`, `/css/...` | static frontend, traversal-safe under `web/` |
| `GET /api/env` | version, theme tokens, style bit values, attribute locations, GLSL sources, convention lists (cmaps, planes, clip axes, speeds, metrics) |
| `GET /api/demos` | bundled demo sessions discovered under `data/` |
| `POST /api/open` `{system\|geometry}` | open a session; returns the summary descriptor |
| `GET /api/session/<id>` | cached summary: mesh SI bounds, fields, region ids, notes, system metadata |
| `GET /api/session/<id>/geometry.bin` | display-surface blob (nodes/tris/centroids/regions) or point cloud |
| `GET /api/session/<id>/cells.bin` | lazy TET4 subset for the cell-slab overlay |
| `GET /api/session/<id>/frame?field&iteration` | FP32 interleaved values (client-side precision convention) |
| `GET /api/session/<id>/stats\|ranges\|series` | JSON statistics -- `summarize` / `global_range` / `series_table`, server-side only |

Blob layouts are documented in `xcviz/api.py`; the browser parses them into
zero-copy typed-array views (`web/js/api.js`).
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

* **Single-source conventions**: theme tokens (`xcviz.theme`), style bitfield
  values (`xcviz.style_bits`) and the GLSL itself (`xcviz.gpu_shaders`) are
  served to the browser via `/api/env`; colormap lists, clip axes, playback
  speeds, projection planes and metric names come from `xcviz.api`. The
  frontend holds no private copies, so conventions cannot drift between
  server and client.
* **Wire precision**: field values travel as FP32 interleaved arrays -- the
  xcompute-client convention for client-side vectors -- while statistics stay
  FP64 server-side (`xcviz.stats` is the single source; `fmt.js` mirrors
  Python `%g` so labels match).

## Limitations (honest ones)

* Rendering is GPU-rasterized now, so the old matplotlib ceiling (~10^5
  triangles) is gone; the triangle cap survives as an OPTIONAL legacy
  safeguard with its desktop defaults (on, 100,000). Uncheck it for meshes of
  any size -- culling only ever removes detail, never adds it.
* The display surface uploads ONCE per session (boundary extraction happens
  server-side); clip/region changes are uniform updates and seeking iterations
  re-uploads only the color attribute (~12 bytes per vertex). Per-frame CPU
  work stays O(visible triangles) for readouts/extrema -- comfortable to ~10^6,
  not a streaming renderer.
* The cell-slab overlay ignores active clips (desktop parity: it composites
  OVER the clipped skin so cells and remaining faces stay visible together).
* `magnitude` requires >= 2 components (a scalar field has no norm).
* Pure node-cloud topologies (no cells/faces) render as 3-D point clouds;
  the 2-D projection needs a surface, so 2-D disables itself for them.
* The browser must support WebGL2 (every current engine does); the server
  binds 127.0.0.1 by default and `/api/open` reads files from the SERVER's
  filesystem with your user privileges -- point it at a trusted checkout only,
  as with the deck.

## WebGL backend and dark mode

**One shader source of truth.** `xcviz.gpu_shaders` carries xcompute-client's
raster-vertex/raster-fragment GLSL (HasStyle, MVP via VIEW_PROJECTION,
DISPLACEMENTS/ANIMATE, point-size logic, illumination/shine in global space,
saturation mix, SELECTED highlight in xcBlue, TRANSPARENT/PULSING/BLINKING),
retargeted to GLSL ES 3.00 for WebGL2: precision header added, interface
blocks flattened to plain varyings, integer literals in mixed-type arithmetic
explicitly float-typed (ESSL forbids desktop GLSL's implicit int<->float
conversions; values are identical), attribute locations bound explicitly at
link time from `ATTRIBUTE_LOCATIONS` (no driver drift). Both sources compile
clean under the reference glslangValidator, and the test suite exercises it
automatically when `$GLSLANG_VALIDATOR` or a `glslangValidator` on PATH is
present. The browser fetches the sources -- and the style bit values from
`xcviz.style_bits` -- via `/api/env`; nothing is duplicated in JavaScript.

The xc-viz extensions are marked in-source: per-element centroid (location 5)
and region id (location 6) attributes plus clip/region uniforms, so the crinkle
clip and region filter evaluate on the GPU with whole-element semantics -- a
rejected element collapses wholly outside the clip volume instead of being
sliced. The extension now covers the FULL `xcviz.clip.ClipSet`: plane AND box
predicates run as one conjunction in the vertex shader, exactly what the
desktop ClipSet did on CPU.

Style bits drive the passes: shaded surfaces render VARYING_COLOR|FILL|SHADED|
VIEW_PROJECTION (+PERSPECTIVE for interactive zoom; drop it for the ortho look),
point clouds add POINTS with the client's point-size logic, and slab element
edges draw as black LINES under UNIFORM_COLOR. The moderngl dependency is gone
entirely -- the backend is stdlib HTTP + numpy + protobuf only.

**Dark mode.** The toolbar's "dark mode" checkbox (default on) switches
operation to a two-tone scheme (`xcviz.theme`): GUI chrome dark grey (#383b3e),
scene darker still -- charcoal (#232629) for the page behind the canvas and
the WebGL clear color -- so field colors keep contrast against a near-black
backdrop. Tokens are CSS custom properties seeded from `/api/env` at boot; the
toggle is reversible and the selection color `#0E445D` holds in both modes.

## Screenshots

**Provenance:** the committed images below are desktop-era renders (the
Tkinter/matplotlib front end) kept for subject-matter continuity and deck
previews -- the conversion did not fabricate new ones it cannot verify here.
`make_screenshots.py` regenerates the set through the LIVE web app: it drives
the real UI state via the `window.xcViz` automation hooks in a headless
Chromium, so every regenerated image is the converted app's own output. It
synthesizes the README's traveling-wave iteration set over the committed
ball geometry when `data/` lacks one, and skips the system-info shot honestly
when no real `*.xcs` exists.

```bash
pip install playwright && python3 -m playwright install chromium-headless-shell
python3 make_screenshots.py        # requires a machine where Chromium can run
```


![hero](screenshots/00_hero_sinusoid.png)
*Traveling wave over the ball benchmark solid (40.5k nodes / 183k TET4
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
