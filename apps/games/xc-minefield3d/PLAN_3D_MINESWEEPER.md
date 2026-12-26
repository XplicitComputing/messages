# PLAN — `minesweeper` on structured grids (v2, source-aligned)

**ProtoAI design document · rev 2.1 · 2026-12-22**
Supersedes v1: conventions now taken from xcompute source (`grid_geometry.{hpp,cpp}`,
`element.hpp`, `sdfops.h`) instead of invented ones. **2D validation gate passed** (§3);
3D bump awaits review.

*rev 2.1*: packaged as an XC-Messages `apps/` application (`minefield3d/`, gui+tui entry points per the
`apps/editor` convention); UI completion (flag mode, slice stepping, moves/timer, post-game board reveal,
win-lock fix); headless preview renders via `preview_render.py` (software marcher mirroring renderer.js).
See README.md for the app card.

---

## 0. Verified artifacts

| File | Status | Proves |
|---|---|---|
| `grid_core.py` | ✅ tests pass | fold/unfold (x-fastest) inverse; h/center/picking consistent with `GridGeometry`; id bands valid int16 |
| `game2d.py` | ✅ suite passes | full 2D state machine on ids alone: placement, safety, counts vs brute force, flood closure, flags, detonation, win; **102,400-cell scale check** |
| `spike_xcg.py` (v2) | ✅ round-trip asserted | XCG wire path with real `sdfops.h` opcodes + state-as-id in `Elements.element_ids` |
| `game3d.py` | ✅ suite passes | **M2 dimension bump**: 3D fold order, HEX8 corner order (getCell), Moore-26 counts vs brute force, slices, win/detonate; **103,823-cell scale check <1 ms**; exports `demo_snapshot.json` |
| `web/game.js` + `web/test_game.js` | ✅ node suite passes | client logic core: same conventions in JS (Int16Array), DDA picking incl. void passthrough, bundle round-trip, loud id validation; 103k fold sweep |
| `web/renderer.js`, `web/app.js`, `web/index.html` | built, syntax-checked; **GPU smoke test pending** | WebGL2 ray-marcher (boundary-clamped hybrid stepping over R16UI id texture), orbit/pick/flag/slice UI — standalone, no server needed |
| `parity.py` + `web/parity.js` | ✅ gate passes | **cross-language determinism**: bit-exact mulberry32 port; Python and JS mine masks identical for (n=8, m=15, seed=42) — foundation for replay / server-authority / client prediction |
| `replay.py` (+ `history.bin`) | ✅ suite passes | move history as concept.proto `Command`s (verb + exec_count/version audit trail + Record64 cell payload); full **and all 10 prefix replays exact** → "undo by truncation" verified on the wire; board constants round-trip via `System.physical_constants` |
| `xcg_writer.py` (+ `board.xcg`, `state.xco`, `mines.xcg`) | ✅ round-trips asserted | activation bridge: state-as-id `element_ids` + cell centers [m] under procedural GridControl; FP64/FP32 id mirrors exact (codes ≪ 2²⁴); mine-library DAG with real sdfops opcodes |
| `control_plane.py` (+ `session.json`) | ✅ round-trips asserted | M4 staging: `Meta{appearance.mode=3 implicit ray, properties=["cell.id"]}` + `CameraControl` (orbit/aov/znear–zfar scaled to board [m]) + slice `Variables` (SliceControl-deprecated path); JSON dump for pre-activation review |
| `shaders/scene.glsl` | design artifact | superseded in implementation by `renderer.js` FRAG (kept for the record: id-band decode + operator semantics) |
| `proto/*`, `board.xcg`, `state.xco` | vendored/regenerated | schema snapshot + sample outputs |

---

## 1. Conventions locked from source

### 1.1 Fold: topology is implied, indices are analytic
From `GridGeometry::unfold/fold` (cases 1–3): **x fastest-varying, then y, then z**.

```
2D:  n = j·Ix + i                     3D:  n = k·(Ix·Iy) + j·Ix + i
fold: Ak = Ix·Iy;  k = n/Ak;  r = n − k·Ak;  j = r/Ix;  i = r − j·Ix
```

- **Nodes** fold over `IJK = size`; **cells** fold over `IJK = size − 1` (`getCell`:
  `fold(cellIndex, this->size - 1u)`). A B×B board ⇒ node size (B+1)³. The two index spaces
  are never mixed — `GridLite.node_loc` vs `cell_loc` keep them apart.
- Positions: `locationToCoord` CARTESIAN → `p = min + h·loc`, `h = delta/(size−1)`; cell centers
  at `min + h·(loc+½)`. Picking: `location(p) = int((size−1)·(p−min)/delta)`.
- HEX8 corner order (for the 3D bump): `getCell` offsets d0=loc, +(1,0,0), +(1,1,0), +(0,1,0),
  +(0,0,1), +(1,0,+1), +(1,1,1), +(0,1,1) — mirrored verbatim when we bump.

### 1.2 State lives in `Element::Id` (int16) — the only declarative data
`element.hpp`: `Default=0`; negatives reserved for utility (`Invalid=-1 … Disabled=-8`, and
`empty()` is true iff id<0, visuals omit them); **positives are user space**. Hence:

| Band | Value | Meaning | Renderer material |
|---|---|---|---|
| Default | `0` | HIDDEN | opaque shell |
| Count band | `[1..64]` | REVEALED(k), id = **k+1** — distance code rides in the id | clear region + digit decal (k = id−1) |
| User band | `[65..999]` | reserved: future distance codes / terrain variants | — |
| Specials | `1000/1001/1002` | FLAGGED / MINE (exposed) / EXPLODED (crater) | opaque+marker / mine shape / charred crater |

The **+1 offset is forced**: id 0 must remain Default, so "revealed with count 0" cannot be 0.
int16 headroom: 3D counts k≤26 fit the band trivially; MaxID=32767 leaves room above.
`resize()`'s commented-out `cellIds` block ("region Ids must be declarative") is exactly this
design's hook — enabling it is a one-line upstream touch (`cellIds.resize(nCell(), Default)`);
`Structured::setCellId` already exists.

**Bonus alignment**: `makeRegions` groups elements by id → every distinct cell id *automatically
becomes a Volume region* ("Volume_1", "Volume_1000", …) staged as `Messages::Visual` through the
existing `visualizeVolumes()` path. State-as-id means the ecosystem's region/visual pipeline **is**
the game's rendering data path — zero new schema. Validated in `game2d.region_table()`.

### 1.3 Operators: real opcode values from `sdfops.h` (Shape.opcode)
`NO_OP=0, INVERT=130, SHELL=132, THICKEN=134, THIN=135, UNION=160, SMOOTH_UNION=161,
SUBTRACT=162, SMOOTH_SUBTRACT=163, DIFFERENCE=164, SMOOTH_DIFFERENCE=165, INTERSECT=166,
SMOOTH_INTERSECT=167, XOR=170, MIX=172`.

⚠ Naming trap (documented for review): `SUBTRACT(d₁,d₂) = max(−d₁,d₂)` removes **d₁ from d₂**;
the standard A∖B is `DIFFERENCE(d₁,d₂) = max(d₁,−d₂)`. Carving sockets in shells wants DIFFERENCE;
`SHELL=132` (`abs(sdf)−t`) gives thin opaque skins directly.

### 1.4 Shapes: implicit-shape element types already exist
`element.hpp::name()` lists `SPHERE2, CYLINDER3, GYROID2, DEATH_STAR4 ("DeathStar"), CUBOID2,
TORUS3, CUBOID_FRAME3…`, and `Element::distance` fixes their parameter conventions: SPHERE2 →
center = pos(i₀), radius = dist(pos i₀,i₁); CYLINDER3 → axis a,b + radius from third node.
**A mine is just an element instance composed by the Shape DAG** — no bespoke format, and the
numeric type codes live in `common/element_types.h` (not attached; spike uses flagged placeholders).

---

## 2. First principles (unchanged, now on rails)

- **Zeroth**: the game *is* the id field on a structured grid; geometry/color/opacity are derived.
  One int16 per cell → one R16UI texture → renderer material table (§1.2).
- **Conservation**: mine budget M global until detonation flips ids irreversibly; flag gauge F≤M;
  counts k(c) = discrete divergence of the private mine mask; flood-fill = diffusive front through
  zero-count cells (BFS closure tested).
- **Structure buys exactness**: fold/unfold is O(1); no BVH/octree for the board. Sphere tracing
  pays only for smooth primitives (mines, markers).
- **Determinism is a first-class citizen** (added this increment): mine placement runs on a canonical
  bit-exact-across-languages PRNG (`mulberry32`: `grid_core.py` == `web/game.js`, masked-uint32 port;
  ascending candidate list + partial Fisher-Yates), gated by `parity.py`. Replay, undo-by-prefix,
  server-authoritative play, and client prediction therefore share ONE placement algorithm.
- **Flag protection (classic semantics)**: flood-fill and manual reveal open only pristine HIDDEN
  cells — FLAGGED ids are opaque to propagation in both cores; the game-over latch (`over`) mirrors
  JS exactly. Discovered by test divergence, fixed symmetrically.
- **Privacy split mirrors schema**: mine mask = server-side truth (protected IP); clients receive
  ids only — until game-over staging flips mines to MINE/EXPLODED ids.

---

## 3. 2D validation gate — PASSED ✅

`game2d.py` exercises the full state machine where **the id array is the only state**:

- fold/unfold inverse over every index; x-fastest order probes (`cell_loc(1)=(1,0)`, `cell_loc(Ix)=(0,1)`);
- picking round-trip: 200 random jittered points inside cells → correct cell index;
- counts vs brute-force Moore-8 on 60 random cells; first-click safety (clicked + 8 neighbors excluded);
- flood closure: every revealed k=0 cell has all non-mine neighbors revealed;
- flag toggle within budget; detonation ids (`MINE` everywhere, exactly one `EXPLODED` crater);
- win ⇔ all non-mine cells carry revealed-band ids (flags don't block).

Mid-game ASCII render (pure function of the id field — what a client would receive):

```
##############          regions {id: nCells}:
######1212####            {0: 69,   # HIDDEN (Default)
######1..1####             1: 15,   # REVEALED(k=0)
######1.12####             2: 23,   # REVEALED(k=1)
###1111.1#####             3: 4,    # REVEALED(k=2)
###1....12####            1000: 1}  # FLAGGED — auto "Volume_1000" region
###1111..1111#
F#####1.....1#
```

**Scale check**: GridLite(size=(321,321)) → **102,400 cells**; vectorized fold round-trip + all cell
centers + shifted-sum counts complete in <1 ms (numpy). The conventions carry to 100k+ unchanged.

---

## 4. Rendering technique — decision for ≥100k cells

**Primary: id-field texture + sphere-traced ray marching** (`shaders/scene.glsl`).

| Resource | Scaling | At 100k cells | At 1M cells |
|---|---|---|---|
| State texture (R16UI, 2 B/cell) | O(nCell) memory | 200 KB | 2 MB |
| Per-pixel march cost | **O(steps), independent of nCell** — fold lookup is O(1) | unchanged | unchanged |
| State-change upload | O(dirty cells) via tex-sub-image | trivial | trivial |

The decisive property: *frame cost decouples from cell count*. Steps are bounded by board diagonal/ε,
not by N³. Wire ceiling is protobuf's 2³¹ element index limit — far above game scale (64 MB message
limit never approached; no `CodedFileStream` needed). This also matches the ecosystem direction:
garage states implicit geometry "rendered as continuous shapes" via ray-marching, and
`GraphicsControl.mode=3` ("implicit ray") exists precisely for this. The SDF headers are explicitly
dual-compiled CPU+GPU ("this C file is separate (embedded)… compiled by both CPU and GPU"), so GLSL
operators mirror `sdfops.h` semantics 1:1 — one mathematical source of truth across server and client.

**Complement: explicit-raster overlay** (`mode=0`, garage `explicit-render.html` pattern) for selection
wireframes, slice gizmos, HUD digits — tiny geometry staged exactly like `Element::visualizeQUAD4`
into `Messages::Visual`. No scaling concern (O(1) per interaction).

**Rejected as primary: full interface meshing** (extract hidden|clear boundary quads). Geometry ∝
interface area; adversarial noisy reveals degrade toward O(6·nCell) ≈ 600k triangles at 100k cells,
with per-move regeneration bookkeeping — worst exactly when gameplay gets interesting. Retained as an
*optional export path*: the ecosystem already ships MSH/STL/VTK/SDF exporters (`Geometry::exportFile`)
for offline review of the revealed interface.

**2D-stage rendering**: id field → colored quads (single instanced draw or canvas blit); the same
id→material band table carries into the 3D shader, so validation transfers without rework.

---

## 5. SDF scene composition (3D target)

```
d(p):  c = cellOf(p)                       # floor((p−min)·inv_h), O(1) [-]
       s = tex(uId, c)                     # R16UI fetch: Element::Id band [-]
       d_shell = cuboid(q, h/2)            # sdf3d.h `cuboid` — exact box [m]
       s ∈ [1..64]   → SHELL-band window frame (clear region; rays transmit)   [m]
       s ∈ {1001,1002} → mine DAG shape exposed (shell removed)                [m]
       s = 0/1000    → opaque shell (+ flag marker via UNION=160 bump)         [m]
```

- **Mines**: SPHERE2/CYLINDER3/GYROID2 element instances composed by Shape DAGs with sdfops opcodes;
  `Shape.value` carries the smooth-operator blend k [m]; direction/instance selectors ride in
  `element_index` (uint32-safe codes). DeathStar-style variants are free — they're already element types.
- **Slices**: `INTERSECT=166` with `plane(p,n,h)=dot(p,n)+h` → half-space or slab clip; cut faces get
  state-colored hatching. Parameters ride in `Variables` (SliceControl deprecated per meta.proto).
- **GPU port note**: source `SMOOTH_UNION` uses exp/log form; float32 underflows past ~88·k, collapsing
  far-field distance to +inf. Shader ships the polynomial smin as overflow-safe port (identical near
  surfaces); flag upstream for a clamped-exponent variant if CPU/GPU parity matters at extreme ranges.

### 5.1 Implementation notes (renderer.js, M3)
- **Boundary-clamped hybrid marching** replaced the window-frame void model: revealed cells contribute
  *no* geometry; steps inside void are exact slab-crossing distances (`distToExit`), and every geometry
  step is clamped by it — rays re-evaluate at each face crossing, so no tunneling and exact box hits.
- **Texture layout = fold convention**: R16UI memory order `z·N²+y·N+x` coincides with
  `n = k·Ix·Iy + j·Ix + i`, so the flat id array uploads with zero reordering. Conventions pay off.
- **Digit decals (Model D)**: on a box-face hit, the face's outward neighbor cell is fetched; if it lies
  in the revealed band, its count `k = id−1` renders as an emissive atlas glyph on that wall — numbers
  appear exactly where classic minesweeper puts them, with correct occlusion for free. Tangent frame from
  `right = forward × up`; flip-Y atlas upload keeps glyphs upright (sign constants are one-line fixes if
  any face reads mirrored on first GPU run).
- **Flags v1 = material tint** (signal-red shell), not bump geometry: a protruding marker would cross cell
  slabs and defeat per-cell evaluation; the XCG Shape-DAG flag instance returns with M5.
- **Slice clip** is point-based half-space skip (`p.z > uClipZ` → void stepping) — hollow section view;
  hatched cut-face shading via INTERSECT=166 plane SDF is an M4 polish item.
- **Void-model fragmentation (observed in previews, rev 2.1)**: at high reveal ratios the pure-void model
  leaves floating islands of remaining hidden mass instead of a cube-with-windows silhouette. Islands are
  honest state reads (and slice/hover/status carry navigation context), but the gestalt loss is real.
  Closed-shell "window frames" were analyzed and rejected for v1: `abs(sdBox)−wall` occludes the window
  it should open; edge-tube rims add per-step cost without GPU verification. Path forward: the plan §4
  explicit-raster complement — a faint board-envelope edge overlay (mode 0) or ghost shell — restores
  context at zero march cost; revisit with M4 polish.

---

## 6. Navigation & camera (unchanged mechanics, source-aligned)

`CameraControl{orbit, follow, subject}` → JS rig; `subject` = hovered cell center [m]. Slice step
(PageUp/Down) walks z-layers; layer isolation = id-band filter or static `Zone{dimensionality=3}`.
2D map view = orthographic preset over the same id field (the validated 2D renderer *is* this mode).

---

## 7. Python core & session flow

```
ms3d/
├── grid_core.py     # ✅ conventions port: fold/unfold, h/center/picking, id bands
├── game2d.py        # ✅ 2D validation suite + ASCII renderer + region table + scale check
├── spike_xcg.py     # ✅ v2 wire path: sdfops opcodes, state-as-id element_ids round-trip
├── shaders/scene.glsl  # aligned ray-marcher sketch
└── proto/           # vendored *.proto + generated bindings
```

Next code steps after review gate: `game3d.py` (dim=3 bump — HEX8 corners per getCell order, Moore-26
counts; id band already sized for k≤26) → `xcg_writer.py` (Board→Topology with cellIds state) →
WebGL client consuming the same id field.

---

## 8. Milestones

| # | Deliverable | Status / acceptance |
|---|---|---|
| M0 | Schema spike, source-aligned wire path | ✅ v2 round-trip with real opcodes + ids |
| M1 | **2D validation gate**: conventions + gameplay on ids alone | ✅ §3 suite; ASCII/region outputs |
| — | **Review gate (you)**: confirm encoding bands, fold usage, rendering decision | ← passed ("Proceed") |
| M2 | 3D bump: `game3d.py` dim=3, HEX8 corner order, Moore-26 counts | ✅ suite mirrors §3 at N³; scale 103,823 cells <1 ms |
| M3 | WebGL client (merged: 2D gate already passed at Python level; single 3D client built directly) | ✅ logic node-validated incl. pick semantics; ⏳ browser GPU smoke test (user-side) |
| M4 | Slices/layers/camera (`Variables` + `CameraControl`, INTERSECT=166 clip) | ◐ message staging round-trip verified (`control_plane.py`, session.json); web client has live half-space slice slider; remaining: hatched cut-face shading, server-driven camera/follow at activation |
| M5 | Mine shape library (element instances + DAGs), detonation staging, Command-history replay | ◐ mine-library DAG writer round-trips (`mines.xcg`, sdfops opcodes); Command replay incl. prefix determinism verified (`replay.py`); remaining: client-side DAG evaluation in shader (SPHERE2 leaf placeholder until then), server Meta/Visual detonation staging |

---

## 9. Risks & open questions (qualified uncertainty)

1. **`element_types.h` numeric codes** not attached — SPHERE2/HEX8/etc. placeholders flagged in
   spike; confirm before wire-format freeze.
2. **Observed inconsistency, `GridGeometry::getFace` at nDim=2**: `nFaceInSurface(0)` returns the full
   quad product `(sy−1)(sx−1)` and the surf-loop resolves every faceIndex into surface 0 — the 2D path
   looks incomplete (consistent with "nearly-finished but may contain technical errors"). My design
   sidesteps it by defining squares as cells folded over `size−1` with getFace's *winding order*
   (n1=loc, n2=+dim1, n3=+dim1+dim2, n4=+dim2); worth confirming upstream. Related: `resize()`'s
   face-id loop writes up to 4·nFace ids into a nFace-sized vector (guarded by setCellId bounds checks).
3. **SUBTRACT vs DIFFERENCE** semantics (§1.3) — easy to invert when carving; encoded in review checklist.
4. **exp/log SMOOTH_UNION float32 hazard** (§5) — polynomial port documented; upstream clamp suggested.
5. **Picking truncation**: C++ `int()` truncates toward zero vs floor for out-of-domain points; game
   clicks are interior → equivalent, but noted for edge-case parity.
6. **Gameplay rule assumption**: 3D neighborhood = Moore-26 (cube minus self). Face-only variant is a
   one-line change in the neighbor generator — product decision before M2.
7. **Desk-check ≠ compile** (rev 2.2, learned the hard way): v1.0 shipped `all(ivec3(...))` for the hover
   highlight — an invalid overload every conformant ES 3.0 translator rejects; the software marcher never
   compiled GLSL and previews masked it, while this sandbox has no browser/GPU toolchain to catch it.
   Fixed in v1.2 (component-wise compare). Compile gate where a browser exists:
   `xc-minefield3d-gui.py --browser-selftest` (headless Chromium compiles the real shaders; exit 2 =
   environment skip). Client self-reports boot failures via #diag + BOOT ERROR text since v1.1.

---

## Appendix A — reproduction

```sh
cd ms3d/proto && protoc --python_out=. vector.proto spatial.proto concept.proto meta.proto
cd .. && python3 grid_core.py && python3 game2d.py && python3 game3d.py && python3 spike_xcg.py
# → "grid_core OK …" / "game2d OK … 102400 cells …" / "game3d OK … 103823 cells …" / "round-trip OK …"

cd web && node test_game.js        # client logic core: conventions + gameplay + picking
# → "scale OK: 103823 cells fold round-trip" / "game.js OK …"
```

**Play the client**: open `web/index.html` directly (file:// works — classic scripts, no fetch in the
default path), or serve for demo-snapshot mode:

```sh
cd ms3d && python3 -m http.server 8080     # then browse to /web/?demo=1 (loads ../demo_snapshot.json)
```

Controls: drag orbit · wheel zoom · click reveal · right-click/shift+click flag · R new game ·
slice slider sections the board (keep p.z ≤ val·h). URL config: `?n=10&m=30&seed=7`.

## Appendix B — v1 → v2 delta
Invented opcodes (PLACE_AT_ELEMENT=103 etc.) replaced by real `sdfops.h` constants; state enum
replaced by Element::Id int16 bands on cell elements; node-grid size corrected to (N+1)³ with cells
folding over size−1 per getCell; rendering decision added (§4); 2D validation gate inserted (§3, M1).
