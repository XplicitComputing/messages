# Handoff v0.6 -- excavation tests, previews, playable dig

Written 2026-12-27 on top of HANDOFF-v0.5.md (clone at `f708656`, all P1-P5 + SDF excavation).
`./tests/run_tests.sh` is green before and after this pass.

## What landed

- **Playable dig**: `xdb_excavate.run_demo_digs()` is the shared session (starter shaft,
  hydraulic capsule tunnel, plasma cone, waste-built structure over the shaft); the new
  `xc-deepbarron.py dig` CLI prints receipts and net-field probes from it. Previews render
  the same session, so printed numbers and pictures cannot drift.
- **Voxel-centre fix**: `newly_exposed_volume` sampled on bounding-box edges, biasing every
  displacement low by O(cell/r). Sampling at voxel centres fixed convergence: cylinder
  volume now approaches pi r^2 L monotonically (pinned in the new test suite).
- **`tests/excavation_tests.py`** (31 checks): planet encodings incl. DIFFERENCE/SUBTRACT
  asymmetry and SMOOTH_UNION; bit shapes and axis normalisation; hole-union accounting
  (re-dig displaces zero, partial overlap < fresh dig); volume convergence; depth pricing;
  atomic refusals on energy and ground stock; tunnel continuity; structures from slag.
- **Previews** (`make_excavation_previews.py` -> `previews/`): CPU sphere tracing of
  `net_field` itself (active-ray marching, ~5 s), before/after pair from a high-angle camera
  so dig mouths are visible (12,460 differing pixels), z=0 cross-section slice, and a
  receipts panel. Plus console shot `screenshots/05_excavation.png` via termshot.
- Harness now runs excavation tests, the dig demo, and preview generation.

## Bundle for testing

`xc-deepbarron-v0.6.0-test-bundle.tar.gz` / `.zip` at the workspace root: the full app
(including `previews/`, `screenshots/`, `web/`) plus a top-level `TESTING.md`. Extract at
the same depth inside a messages clone (bindings are relative symlinks onto the repo root)
or run `python3 bindings/link_apps.py --copy` for a degraded checkout, then
`./tests/run_tests.sh`.

## Still open

Sim loop still prices face digs via `xdb_mine`; promoting it onto the net field (with
planet-scale opening ground) is the next gameplay step. Click-to-dig in the WebGL viewer
and server hosting (M6) remain TBD.
