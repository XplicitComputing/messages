# jenga3d — an XC-Messages `apps/` application

3D Jenga (block tower) in WebGL. Drag blocks out of the tower, stack them on top,
don't let it fall. Follows the `minefield3d` app shape: pure logic core mirrored
in Python with a parity gate, gui+tui entry pair, software-rendered previews.
Design rationale and convention mapping: **PLAN_JENGA.md**.

## Entry points (editor pattern)

| Script | Side | What it does |
|---|---|---|
| `xc-jenga3d-gui.py` | GUI | serves the WebGL client (`web/`) over stdlib http.server; `--selftest` verifies serving headlessly (no browser/GPU); `--browser-selftest` builds the tower in headless Chromium (exit 2 = env skip) |
| `xc-jenga3d-tui.py` | TUI | terminal-playable game on the same core — SSH-friendly, no GPU; `--demo` plays a scripted session to collapse |

## Prerequisites

| Tool | Needed for | Notes |
|---|---|---|
| python3 | all Python suites, TUI, previews, control plane | stdlib only except preview step |
| numpy + Pillow | `preview_render.py` only | suite step skips gracefully without them |
| node (>=16) | client logic suite, parity harness | no npm packages required |
| WebGL2 browser | interactive GPU play of the client | previews are software-rendered equivalents |

## Quick start

```sh
bash run_tests.sh                        # full chain -> "=== ALL GREEN — jenga3d verified ==="
python3 xc-jenga3d-gui.py --port 8000    # serve the WebGL client; open the printed URL
python3 xc-jenga3d-tui.py                # play in the terminal (p/place/cpu, h for help)
python3 preview_render.py                # regenerate previews/*.png headlessly
```

## What each suite step proves

| Step | File(s) | Proves |
|---|---|---|
| 1 | `web/test_jenga.mjs`, `web/test_collapse.mjs` | logic core (incl. tribology shear) + kinetics collapse: tower shape, support fractions, pull/place rules, collapse latch, CPU determinism, snapshot round-trip (38 assertions) |
| 2 | `test_core.py` | Python mirror passes the same key invariants |
| 3 | `parity.py` (+`web/parity_dump.mjs`) | **cross-language determinism**: Python and JS produce bit-identical dumps for 5 op scenarios |
| 4 | `xc-jenga3d-gui.py --selftest` | GUI launcher serves every client file with expected markers (headless) |
| 5 | `control_plane.py` | staged `session.json` + importable mid-game `demo_snapshot.json`, deterministic |
| 6 | `web/collapse_dump.mjs` | kinetics collapse final state -> `previews/collapse_final.json` |
| 7 | `preview_render.py` | software ray-AABB renderer mirrors the WebGL scene spec; hit-rate asserts catch empty frames |
| 8 | `xc-jenga3d-tui.py --demo` | TUI plays a scripted session to collapse; capture written to `previews/tui_session.txt` |
| 9 | `xc-jenga3d-gui.py --browser-selftest` | real WebGL gate in headless Chromium (exit 2 = environment skip) |

## Play / inspect

- **GUI**: drag a block sideways to pull it out — release past halfway to take it —
  then click a glowing slot on top to place it. Drag empty space to orbit, wheel
  to zoom. Modes: vs CPU (default), Solo, 2 players (pass & play). URL config:
  `?layers=12&mode=2p&friction=0`. Keys: `1/2/3` place in slot · `R` new game.
- **Friction coupling** (on by default): pulling drags contacting neighbours up to
  4 mm along the pull direction — toggle via the panel checkbox or `?friction=0`.
- **TUI**: `p <layer> <slot>` pull (1-based from bottom) · `place <slot>` ·
  `cpu` CPU turn · `n` new game. Rows show `###` present, `...` empty, `!##`
  support below 50%.
- **Rules as implemented**: the top layer is the building surface and cannot be
  pulled. Stability is a net-moment test: load from above flows down through
  contact patches and a block tips when its resultant falls outside its support
  polygon (end+end pulls are safe; middle+anything is not).
- **Host integration**: `window.XCJenga` API (`getState`, `newGame`, `pull`,
  `place`); Export/Import buttons round-trip a full game as one JSON document
  (`xc.jenga.snapshot/1`) — `demo_snapshot.json` is an importable example.

## Layout

```
jenga3d/
├── README.md, run_tests.sh             app card + verification chain
├── PLAN_JENGA.md                       design rationale + convention mapping
├── xc-jenga3d-gui.py                   GUI-side launcher (apps/editor naming convention)
├── xc-jenga3d-tui.py                   TUI-side playable game (--demo for captures)
├── jenga_core.py                       Python mirror of web/jenga.js
├── test_core.py, parity.py             Python assertions; cross-language determinism gate
├── control_plane.py                    session.json + demo_snapshot.json staging
├── preview_render.py                   software ray-AABB renderer -> previews/*.png
├── session.json, demo_snapshot.json    staged artifacts (regenerate via control_plane.py)
├── web/                                interactive client: jenga.js, collapse.js (kinetics), app.js, xcbridge.js
│   │                                   + test_jenga.mjs, test_collapse.mjs, collapse_dump.mjs
│   └── vendor/                         three@0.160.0 + OrbitControls (vendored, offline-capable)
└── previews/                           generated: 4 scene PNGs + tui_session.txt capture
```

## Known caveats

- Gameplay physics is net-moment quasi-static stability (load distributed
  through contact patches); the collapse itself is a simultaneous kinetics
  simulation (`web/collapse.js`) with collision resolution and tipping.
  No friction-driven sliding during play yet. See PLAN §2.
- The GPU client is desk-checked in this environment: Chromium cannot launch here
  (SIGTRAP on startup), so `--browser-selftest` reports *skip* (exit 2) rather than
  a pass. Previews come from the software renderer that mirrors the same scene spec.
- Preview `04_collapsed.png` renders the kinetics sim's actual final state
  (`previews/collapse_final.json`, regenerated by `web/collapse_dump.mjs`).
