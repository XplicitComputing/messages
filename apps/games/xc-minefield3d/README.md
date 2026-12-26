# minefield3d — an XC-Messages `apps/` application

Structured-grid minesweeper on XCOMPUTE conventions: game state as `Element::Id` int16 bands,
x-fastest fold/unfold index algebra, real `sdfops.h` operator opcodes, XC-Messages wire artifacts.
Design rationale and full convention mapping: **PLAN_3D_MINESWEEPER.md**.

**Placement**: lives at `apps/minefield3d/` in the XC-Messages repo tree alongside `apps/editor/`,
following its gui+tui entry convention (`xc-<app>-gui.py` / `xc-<app>-tui.py`).

## Entry points (editor pattern)

| Script | Side | What it does |
|---|---|---|
| `xc-minefield3d-gui.py` | GUI | serves the WebGL2 ray-march client (`web/`) over stdlib http.server; `--selftest` verifies serving headlessly (no browser/GPU); `--demo` opens snapshot mode |
| `xc-minefield3d-tui.py`  | TUI | terminal-playable game on the same core — SSH-friendly, no GPU; `--demo` prints a scripted showcase session (capture material) |

## Prerequisites

| Tool | Needed for | Notes |
|---|---|---|
| python3 + numpy | all Python suites, TUI, previews | `pip install numpy` if missing |
| Pillow | preview PNG renders only | suite step skips gracefully without it |
| node (>=16) | client logic suite, parity harness | no npm packages required |
| protoc 3+ | *optional* — only to regenerate bindings | pre-generated in `proto/` already |
| WebGL2 browser | interactive GPU smoke test of the client | previews are software-rendered equivalents |

## Quick start

```sh
bash run_tests.sh                        # full chain -> "=== ALL GREEN — app verified ==="
python3 xc-minefield3d-tui.py            # play in the terminal (r/f/s commands, h for help)
python3 xc-minefield3d-gui.py --port 8000   # serve the WebGL client; open the printed URL
python3 preview_render.py                # regenerate previews/*.png headlessly
```

## What each suite step proves

| Step | File(s) | Proves |
|---|---|---|
| 0 | `legacy/board_core.py`, `legacy/game2d.py` | historical gates: v1 core invariants; 2D id-band state machine (102,400-cell scale check) |
| 1 | `grid_core.py` | fold/unfold x-fastest inverse; h/center/picking vs GridGeometry conventions; id bands valid int16 |
| 2 | `game3d.py` | 3D core: HEX8 corner order (getCell), Moore-26 counts vs brute force, slices, win/detonate; **103,823 cells <1 ms** |
| 3 | `spike_xcg.py` | XCG wire path: real sdfops opcodes + state-as-id in `Elements.element_ids` round-trip |
| 4 | `web/test_game.js` | client logic core (node): conventions, gameplay, DDA picking incl. void passthrough, bundle round-trip, loud id validation |
| 5 | `parity.py` (+`web/parity.js`) | **cross-language determinism**: Python and JS mine masks bit-identical for same seed |
| 6 | `replay.py`, `xcg_writer.py`, `control_plane.py` | Command-history replay (full + all prefixes exact); board/state/mine-library XCG round-trips; Meta/CameraControl/slice-Variables staging |
| 7 | `xc-minefield3d-tui.py --demo` | TUI plays a full scripted session to detonation; capture written to `previews/tui_session.txt` |
| 8 | `xc-minefield3d-gui.py --selftest` | GUI launcher serves every client file with expected markers (headless) |
| 9 | `preview_render.py` | software ray-marcher (independent numpy implementation of the renderer.js spec) renders 4 scene PNGs; hit-rate smoke asserts catch empty frames |

## Play / inspect

- **TUI**: `r i j k` reveal · `f i j k` flag · `s k` slice layer · glyphs: `#` hidden, `.`/digit open
  (count k), `F` flagged, `*` mine, `@` crater. Win/detonation lock the board; slicing still works.
- **GUI**: drag orbit · wheel zoom · click reveal · right-click/shift+click/**F** flag · **R** new game ·
  **PgUp/PgDn** step slice layers · "Reveal board" unlocks after detonation to inspect mines through
  opened windows. URL config: `?n=10&m=30&seed=7`; `?demo=1` loads the Python-exported snapshot (read-only).

## Layout

```
minefield3d/
├── README.md, run_tests.sh             app card + verification chain
├── xc-minefield3d-gui.py               GUI-side launcher (apps/editor naming convention)
├── xc-minefield3d-tui.py               TUI-side playable game (--demo for captures)
├── grid_core.py                        conventions port: fold/unfold, id bands, mulberry32 PRNG
├── game3d.py                           3D core (state-as-id; canonical placement)
├── spike_xcg.py / parity.py            wire-path proof; cross-language determinism gate
├── replay.py / xcg_writer.py           Command-history replay; XCG/XCO activation bridge
├── control_plane.py                    Meta/CameraControl/slice-Variables staging + session.json
├── preview_render.py                   software ray-marcher -> previews/*.png (headless screenshots)
├── legacy/                             historical validation artifacts (board_core v1, game2d gate)
├── proto/                              *.proto definitions + pre-generated Python bindings
├── web/                                interactive client: game.js, renderer.js, app.js, index.html
├── shaders/scene.glsl                  design-artifact sketch (superseded by renderer.js FRAG)
└── previews/                           generated: 4 scene PNGs + tui_session.txt capture
```

## Regenerating bindings (only if protos change)

```sh
cd proto && protoc --python_out=. vector.proto spatial.proto concept.proto meta.proto
```

## Known caveats

- The GPU client is desk-checked, not run in this environment: `previews/*.png` come from the software
  marcher that mirrors the same spec. If a digit reads mirrored on some face in-browser, the tangent-frame
  sign constants in `renderer.js` `faceUV()` are one-line fixes.
- Previews show sparse single-pixel shading specks at cell-edge/grazing hits: both implementations derive
  normals from the dominant axis of the hit offset, which ties at exact edges. Sub-1% cosmetic; the proper
  fix (face id carried by march direction) is an M4 polish item for renderer.js and preview_render.py alike.
- At high reveal ratios the void model leaves floating islands of remaining hidden mass (previews 02–04):
  honest state reads, but see PLAN §5.1 for the rejected frame variants and the envelope-overlay path
  forward that restores board context.
- Element-type numeric codes (HEX8=7 placeholder, SPHERE2=900) await confirmation against
  `common/element_types.h`; wire format unaffected (ids/opcodes already use real sdfops values).
