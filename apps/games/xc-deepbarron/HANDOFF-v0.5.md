# Handoff v0.5 -- maturation pass (addendum P1-P5 + SDF excavation)

Written 2026-12-27 after implementing `HANDOFF-addendum-candidate-extensions.md` against a fresh
clone of `https://github.com/XplicitComputing/messages` at `f708656`. Baseline `./tests/run_tests.sh`
was green before any change; it is green again after (ALL TESTS PASSED, C++ parity OK).
PLAN §7-§9 were read in full first: P2 does not duplicate §7's monetary sinks (no collateral rule
there) and P5 does not duplicate §8's incentives (no win condition there).

## What landed, in addendum order

1. **P1 `xdb_compute.py`** -- FLOP/energy/time/credit conversions with every constant declared as a
   Vector64 channel in `physical_constants` (`constants_record()`); priced surveying reusing
   `refinement_level`/`element_count`, one debit per (asset digest, seed, cell), `Survey|Done` +
   `Grade` channels, no NaN sentinel. Survey is priced at 10% of dig work per element -- information
   cheaper than extraction, still depth-priced.
2. **P2 `xdb_mint.py`** -- collateralized minting: lock refined Mass in `mint_escrow`, mint at a
   declared rate (1 Credit/gram). Lock/unlock/mint are one ordered event stream (`Event.kind`);
   `build_system`/`ledger_from_system` round-trip them. Unbacked mint -> T301, stranding unlock ->
   T302, escrow/record mismatch -> T303. Forgery is covered in `tests/tamper_check.py`.
3. **P3 progression + research** -- second tier (plasma extractor, 16 m depth gate) in
   `xdb_craft.PROGRESSION`; test-specimen validation before install; inventions export/import as
   `.xcs` with digest binding (tampered import -> findings, exit 3 via CLI). The sim researches
   before submitting. Fix found en route: the craft queue was process-global and leaked jobs between
   worlds -- `new_tally()` now clears it.
4. **P4 `xdb_haul.py`** -- hauling first (Coupling-style mass transfer with losses + energy debit,
   atomic), then support Rules over adjacency and exactly-once collapse ground -> talus.
5. **P5 `xdb_campaign.py`** -- `--campaign` only; targets are Rules over existing ledgers, terminal
   verdict recorded as a `terminal` event so the `.xcs` replays its own outcome (this required
   restoring `tick` on re-read).

## SDF excavation (`xdb_excavate.py`) -- the mining model from the 2026-12-27 direction note

The planet is an implicit shape loaded from xc-world output or a native asset. Digs are drill-bit
primitives (cylinder segment, capsule, sphere, round cone) placed by origin + axis; the net hole is
their union and the exposed surface is `max(planet, -hole_union)` -- i.e. `DIFFERENCE(planet, holes)`.
Extracted mass = newly-exposed voxel volume x declared density (2700 kg/m^3), so geometry and ledger
share one scale: a 1 m^3 dig displaces ~2.7 t, and ground stocks in tests are planet-sized for that
reason. Tunnels are overlapping placements; waste-built structures re-add solid with `min()`.
The xc-world operator tree is ported literally (reversed `mix`, SUBTRACT/DIFFERENCE asymmetry pinned
by hand tests); CYLINDER3 is supported locally though xcw_sdf raises on it. The sim loop still prices
face digs through `xdb_mine` -- promoting the loop onto the net field is deliberately left as the M5
step, because rescaling opening ground to planet volume changes every published digest.

## Realtime graphics (TBD -> first steps)

- `live`: one TUI frame per tick over the real sim (`on_tick` hook), q to stop.
- `web/index.html`: WebGL2 ray marcher of the net field from `render`-generated `world.json`
  (planet prims + demo holes). `web/xdb_sdf.js` is an FP64 mirror; `tests/web_parity_test.py`
  pins Python/JS agreement to 1e-9 on planet and net fields (205 points, currently exact).
Still TBD: interactive play against live state (click-to-dig), server hosting (M6), multi-agent.

## Traps re-checked before each item

3 (gram minor unit -- collateral rate and displacement mass both go through it), 6 (step-function
costs asserted as never-falls/rises-at-level), 7 (supply + lock/unlock/terminal notes travel with
balances; tick restored on re-read), 8 (survey priced against dig work, not solar income alone;
planet-scale ground stocks), 10 (per-site power accounts passed explicitly everywhere new).
