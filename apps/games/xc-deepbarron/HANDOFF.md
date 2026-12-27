# Handoff -- continuing xc-deepbarron in a fresh session

Written for an LLM (or human) picking this up cold. Everything below was verified by running it, not
asserted from memory. Repo: `https://github.com/XplicitComputing/messages`, app at
`apps/games/xc-deepbarron`, developed against master `51ab52e`.

## Run it first

```bash
cd <repo>/apps/games/xc-deepbarron
./tests/run_tests.sh          # expect ALL TESTS PASSED, exit 0
python3 xc-deepbarron.py sim --ticks 16 --seed 7
```

The suite runs every module's self-checks, an end-to-end simulation, a re-read of the written `.xcs`,
determinism across two runs, tamper detection, and a C++ cross-check through libprotobuf. A missing
toolchain is reported as `SKIP`, never as a silent pass.

## House rules that shaped this app (do not undo them)

From `HANDOFF-xcmessages-field-conventions.md` at the workspace root, plus what the code itself shows:

* SI units; geometric length units resolve through `*_control.length_units` (0 = metres).
* Determinism is a feature: identical inputs must produce byte-identical outputs. No wall clock anywhere.
* Exit codes 0 Complete / 3 Warning / else Error, preserved through pipes.
* The schema *is* the interchange representation -- no private mesh or ledger classes.
* JSON is for `System` (`.xcs`) only; never for `.xcg` / `.xco`.
* Bindings are **links**, not copies: `python3 bindings/link_apps.py --check` is a preflight in the harness.
* Never fabricate an engineering demo mesh. Game assets are authored content, which is a different thing;
  that distinction is worth stating in `apps/README.md` when someone raises it.

## Conventions discovered here (reuse, do not reinvent)

| question | answer, and where it came from |
|---|---|
| SDF encoding | group node opcode 0; per-primitive opcode = server element type code (`HEX8=45` box, `SPHERE2=60` sphere, `CYLINDER3=80` cylinder along +Y); parameters ride in `Topology.data` channels because `Shape.value` is one double. Inherited from xc-testbed's `xctb_scene.py`. |
| per-primitive names | not encodable -- `Vector64` holds doubles and `Topology` has no string slot. Select structurally, never by name. |
| `Rule.op` | uint32 meaning *either* comparator or queue priority; xc-ledger reads 1..8 as comparators. This app uses the proto's own listing order (`1=!= 2=== 3=< 4=>`) and writes the mapping into every `.xcs`. |
| unit notation | brackets are a wrapper: `[m] == m`, `[ ]` dimensionless; slash groups negate, inline exponents carry sign; chained denominators read left to right. |
| `size_hint` | always write `[n, components]`; it is the only reliable FP32/FP64 discriminator (HANDOFF Issue B). |
| zone ids | non-negative -- xcompute-server reserves negatives for utility states (`Invalid -1`, `Degenerate -2`, ...). |
| property keys | whole phrase before head fallback: `Mass|Density` is kg/m^3, not kg. Getting this backwards mis-dimensions every compound key. |

## Traps already hit (so you do not re-hit them)

1. **`np.linalg.norm(a, b)` reads `b` as `ord`, not a second vector.** It silently returned 1.0 where the
capped-cylinder distance was 1.5. Hand-computed SDF checks caught it; keep those checks.
2. **The entry point is hyphenated** (`xc-deepbarron.py`), so no `import` can name it. Load it with
   `importlib.util.spec_from_file_location` *and register it in `sys.modules`* -- dataclasses resolve their
   module through that mapping and break otherwise.
3. **Mass minor unit is the gram**, not the milligram (`Quantity("Mass", "kg", 1_000)`). Moving raw grams
   into an account without converting misprices everything by 1000x.
4. **Never assign a balance directly in a test** to force a state; it deletes value from the books and the
   audit will (rightly) fail. Drain by spending, or fund declared supply.
5. **Creating an object is a declared event.** Bumping `Count` via `balances[...] += 1` produces `T201`.
6. Cost is a **step function** of depth (refinement levels), so assert "never falls, rises at each level"
   rather than strict monotonic increase.
7. **Supply must travel with balances.** Exported `.xcs` files carry `opening|qty|minor` and
   `event|tick|sign|qty|account|minor|reason` notes; `ledger_from_system()` replays them. Dropping that
   history makes a correct re-read fail its own audit with `T201`, because the world no longer explains itself.
8. **Scale matters as much as correctness.** Solar at realistic irradiance dwarfs toy-scale mining costs;
   if generation and demand are not on one scale, curtailment is 99.9% and day/night becomes decorative.
9. **Two modules must not both own the clock.** `xdb_craft.step(advance_clock=False)` exists because the
   world increments `ledger.tick`; left to itself craft would run every job at double speed silently.
10. **Account names are per-site now.** Anything drawing power needs `power_account=` passed in; a hardcoded
    `"grid"` finds nothing in a per-site world and stalls forever while looking merely slow.
11. **protobuf raises on corrupt wire format** rather than returning False -- catch it or a truncated file
    crashes the loader instead of producing a finding.

## Current state, honestly

| area | state |
|---|---|
| conservation ledger, units, assets, zones, mining, crafting, thermal, solar, grid | built, tested, green |
| CLI `sim` | runs on real per-site solar: harvest, declared supply events, mining from the site's own account |
| `xdb_mine.mine()` | accounts are parameters now (`power_account`, `work_account`, `heat_account`, ground/store) |
| progression | one recipe wired: ore backlog buys a drill, which then digs cheaper at the same depth |
| foreign asset intake | `xdb_world.validate_asset()` + `xc-deepbarron.py inspect <file.xcg>`; our own assets validate clean |
| TUI / WebGL / server hosting | designed in `PLAN.md` §4, §6; not started |
| hauling between zones | decided (structural repairs need it); not built |

Tuning notes worth keeping: panel areas are deliberately tiny (0.01 m^2) because a tick is one minute and
real hardware would out-generate the whole economy by five orders of magnitude; the working face is capped at
the ore body's extent (`MAX_FACE_DEPTH_M`) because unbounded depth makes cost explode as 8^level and late
game stops being a decision.

## Suggested order for the next session

1. **More of the progression ladder**: `xdb_craft.PROGRESSION` currently holds one recipe (hydraulic drill).
   Add tiers with rising mass/credit costs and efficiency, and let depth gates require them -- that turns
   "dig deeper" into a decision rather than a ramp.
2. **Hauling** via `Coupling` so structural repairs cost time and energy, not just a menu option.
3. **TUI (M4)** over this economy -- balance first, interface second.
4. **WebGL ray-marched world (M5)**: render the same SDF field physics uses; xc-testbed's Python/JS parity
   tests are the precedent for keeping the two honest.
5. **File the schema feedback** (`PLAN.md` §5): `Credit` key, agreed `Rule.op` values, CSG composition
   semantics, `repeated Zone zones` on `Topology`, server-populated `size_hint`.

## Design decisions already locked (do not relitigate without reason)

Name is `xc-deepbarron`; TUI first then WebGL ray-marched; solo plus NPC now with multi-agent planned;
C++ cross-check in v1; numpy acceptable with xcompute-server doing heavy work; zones minted at runtime from
seeds rather than stored in assets; compute expressed as energy/time/credits rather than a fourth ledger;
per-site solar and storage with `Coupling` as interconnect; repairs split between in-place (thermal) and
haul (structural); planet rotates so day/night is geometry.

## Files

```
xc-deepbarron.py     entry point: sim | report | world | sun | --self-test
xdb_units.py         property keys, unit strings, dimensional checks
xdb_tally.py         accounts, transfers, declared events, audit (T201/T202/D-codes)
xdb_world.py         SDF assets as .xcg; analytic bounds
xdb_zone.py          seeded runtime zone partitions
xdb_mine.py          depth-priced mining, equipment efficiency
xdb_craft.py         queued fabrication with intermediates and escrow
xdb_thermal.py       envelopes (Rule pairs), diffusion, breakdown, repair tiers
xdb_solar.py         rotating planet, insolation field (Energy|Flux, kg/s^3)
xdb_grid.py          per-site solar, storage ceilings, Coupling transmission
cpp/                 ledger_crosscheck.cpp + build.sh (out of tree; keeps git clean)
tests/run_tests.sh   harness: preflight link check, module self-checks, e2e, parity
make_screenshots.py  deck previews via the shared termshot kit
PLAN.md              full design, §1-§9
README.md            what a player or reviewer needs
```

`schema/` and `bindings/python/` hold relative symlinks onto the repository root; extract this app at the
same depth inside a clone, or run `python3 bindings/link_apps.py --copy` for a degraded checkout.