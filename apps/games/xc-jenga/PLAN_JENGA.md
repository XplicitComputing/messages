# PLAN — `jenga3d` on XC-Messages conventions (v1.0)

## 0. Verified artifacts

| Artifact | Proves |
|---|---|
| `web/test_jenga.mjs` (22 assertions) | tower construction, support fractions, pull/place rules, collapse latch, CPU determinism, snapshot round-trip |
| `test_core.py` | Python mirror passes the same key invariants |
| `parity.py` (5 scenarios) | JS and Python cores produce bit-identical canonical dumps for identical op sequences |
| `xc-jenga3d-gui.py --selftest` | every client file serves with expected markers, headless |
| `previews/*.png` + `preview_render.py` | software renderer mirrors the WebGL scene spec; hit-rate asserts catch empty frames |
| `control_plane.py` → `session.json`, `demo_snapshot.json` | staged session descriptor + importable mid-game snapshot (deterministic) |
| `xc-jenga3d-tui.py --demo` → `previews/tui_session.txt` | scripted terminal session plays to collapse |

## 1. Conventions locked from source

### 1.1 Units: SI globally, local geometry in metres

All physical quantities are SI (kg, m, s). Block dimensions are the real Jenga set:
L = 0.150 m (long axis), W = 0.050 m, H = 0.025 m (layer thickness). World origin
sits at table-top centre, +Y up; the table top is y = 0 [m] and the floor plane is
FLOOR_Y = −0.75 m. Block `y` is always the CENTRE height [m]. Three blocks tile a
layer exactly (3 × W = L), so slot centres sit at cross-axis offsets −W, 0, +W.

### 1.2 State as plain records — no hidden physics state

A block is `{id, layer, slot, x, z, y, yaw, state}` with `state ∈ {tower, held,
down}` and `yaw ∈ {0°, 90°}`. The whole game state is JSON-serialisable, which is
what makes snapshots (`xc.jenga.snapshot/1`), the Python mirror, and the parity
gate possible. There is no velocity/angular state in the core: motion exists only
as animation between two settled states.

### 1.3 Layer algebra

Even layers run along X (yaw 0), odd layers along Z (yaw 90). `layer` is always
recomputed from height after a drop (`round(y / H − 0.5)`), because every surface
in the model sits at a multiple of H — so `topLayerIndex`, pullability, and
placement occupancy stay consistent after cascades.

## 2. First principles: contacts, centre of moments, falling

Real rigid-body stacking (cannon-es et al.) is notoriously unstable for a 54-block
tower: jitter, sleep fighting, towers exploding on load. Jenga's *decision* is
support, not dynamics, so the core models exactly that — with real contact and
moment geometry instead of area-only heuristics:

- **Touching blocks**: `contactPatches` enumerates face-coincident patches between
  a block's bottom and the tops below it; `contactsOf` also reports above/side
  contacts (side contacts are reported, not load-bearing).
- **Centre of moments**: stability is a NET-MOMENT test. Each block's load
  (own mass + everything resting on it) flows down through contact patches in
  proportion to area, landing at patch centroids (`loadCentroids`); a block is
  stable iff its effective load centroid projects inside the support polygon
  (convex hull of its below-contact patches). Bearing area alone never decides:
  a block on one middle patch is moment-balanced and stays; a block whose
  resultant falls outside tips. End+end pulls are safe, middle+anything is not.
- **Falling without tunneling**: an unstable block drops vertically only onto a
  surface that is adequate at the landing height (moment-balanced) with a clear
  swept path — no tower block may intersect the fall column. Otherwise it tips
  off toward the unsupported side (direction = support centroid -> COM), and the
  first topple ends the game.
- **Tribology (optional)**: pulling a block drags contacting neighbours along the
  pull direction by `mu * contactWeight * |offset|` capped at 4 mm
  (`shearCoupling` in jenga.js, MU_SHEAR = 0.25). Live preview during drag; applied
  permanently on commit (and for CPU pulls) before settle runs. Toggle: panel
  checkbox or `?friction=0`. This keeps the stack from translating/superposing when
  key supports are extracted — neighbours move with it instead of snapping rigidly.
- **Collapse kinetics** (`web/collapse.js`, pure module): all tower blocks
  become dynamic bodies at once under gravity with pairwise AABB collision
  resolution (positional + impulse, restitution/friction) against each other,
  a static table box, and the floor plane. Support-polygon tipping triggers
  when the COM leaves the contact hull; fixed 1/240 s substeps prevent
  tunneling, mild aerodynamic drag (terminal ~5 m/s), and support-validity re-checks
  so sleeping bodies wake when their supporters rotate clear. Tips carry real
  rotational inertia, giving a natural ~2-3 s settle (asserted in the test suite).
  Physics steps are driven by the animation frame delta with fixed 1/240 s substeps
  for determinism. Headless-tested via `web/test_collapse.mjs`; preview scene 04
  renders its actual final state (`previews/collapse_final.json`).

Consequence: games last roughly one safe pull per layer (~25 pulls on an
18-layer tower); friction-driven sliding redistribution is future work (M5).

## 3. Rendering technique — decision

`minefield3d` ray-marches an id field because its state is a voxel grid. Jenga's
state is 54 axis-aligned boxes, so the right tool is a real-time mesh renderer:
**Three.js (vendored `three@0.160.0`, no CDN)** with shadows, procedural wood
texture, and OrbitControls. The preview renderer (`preview_render.py`) mirrors
the same scene spec independently in numpy + Pillow (ray-AABB slab test, Lambert
key light matching the app's sun direction, fov 42°) — two implementations of one
convention cross-check each other, as with minefield3d.

## 4. Interaction

Drag-to-pull along the block's long axis (outward from tower centre), release past
55% of L to take it; spring-back otherwise. Placement ghost snaps to free slots of
the next layer (top layer is the building surface, never pullable). OrbitControls
is disabled only while dragging a block. CPU opponent simulates every pullable
block on a clone and picks the safest (fewest drops, lowest layer, end slots first).

## 5. XC-Messages integration points

- `xcbridge.js`: versioned JSON event envelopes (`xc.jenga.event/1`) + snapshot
  documents for export/import; `window.XCJenga` host API.
- Core state is plain JSON with SI positions, so a host can stage, diff, or replay
  games without a GPU — parity gate proves Python == JS.
- No protobuf dependency: the wire shape is documented and versioned by schema;
  binding to `Messages.Meta`/`Variables` staging is a follow-on if a server-side
  session store is wanted (cf. minefield3d `control_plane.py`). `session.json`
  already stages Meta/CameraControl-style descriptors in that shape.

## 6. Milestones

| M | Scope | Status |
|---|---|---|
| M1 | Pure core + Python mirror + parity gate | ✅ done |
| M2 | WebGL client: scene, drag-pull, settle animation, placement ghost | ✅ done (desk-checked; see §7) |
| M3 | CPU opponent, 2-player mode, XC bridge + snapshots | ✅ done |
| M4 | Previews, control-plane artifacts, packaging (v1.0) | ✅ this release |
| M5 | Real-browser smoke on a GPU host; optional rigid-body polish | open |

## 7. Risks & open questions (qualified uncertainty)

- The GPU client is desk-checked in this environment: Chromium cannot launch here
  (SIGTRAP on startup), so `--browser-selftest` reports *skip* (exit 2) rather than
  a pass. Scene code is syntax- and import-verified under Node; first real-browser
  run is on the tester's machine.
- Quasi-static settle can look abrupt when several blocks drop in one cascade;
  sequential gravity animation mitigates this but does not simulate inter-block
  collisions during falls.
- The net-moment model assumes rigid blocks and area-proportional load sharing;
  real friction/sliding redistribution is future work (M5).

## Appendix A — reproduction

```sh
bash run_tests.sh                          # full chain -> "=== ALL GREEN ==="
python3 xc-jenga3d-gui.py --port 8000      # WebGL client
python3 xc-jenga3d-tui.py --demo           # scripted terminal session to collapse
python3 preview_render.py                  # regenerate previews/*.png headlessly
python3 control_plane.py                   # regenerate session.json + demo_snapshot.json
```
