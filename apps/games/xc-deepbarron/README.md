# xc-deepbarron -- a closed-economy sandbox where compute is the scarce input

A mining economy on a rotating planet, built entirely out of XC-Messages. Mass, energy and credits are
**conserved exactly**, not approximately: balances count integer minor units, every operation moves value
between accounts or splits it, and supply changes only through declared events that the audit can name.
Mining is expensive because resolving rock at depth needs finer elements -- the scarcity curve falls out of
refinement arithmetic rather than a difficulty table.

```bash
python3 xc-deepbarron.py sim --ticks 16 --seed 7      # run a world and audit it
python3 xc-deepbarron.py world --seed 7               # author an asset, mint zones, draw the partition
python3 xc-deepbarron.py sun                          # insolation across one rotation
python3 xc-deepbarron.py inspect some_asset.xcg       # validate a foreign asset before trusting it
python3 xc-deepbarron.py planet                       # generate the 6e6 m demo planet package
python3 xc-deepbarron.py dig                          # SDF excavation demo: shaft, tunnel, cone
python3 xc-deepbarron.py prospect --seed 7            # priced survey sweep over minted zones
python3 xc-deepbarron.py live --ticks 24              # realtime TUI prototype, one frame per tick
# explore the surface interactively: open web/explorer.html in a browser (WASD + mouse,
# V toggles first/third person); terrain kernel parity is pinned by tests/
python3 xc-deepbarron.py render                       # web/world.json for the ray-marched viewer
./tests/run_tests.sh                                  # every module's exact-invariant checks
```

Assets produced elsewhere are welcome: `inspect` reports unknown opcodes, missing or mis-shaped parameter
channels, undeclared units and absent `size_hint`, and exits 0/3/1 by severity rather than guessing at what
was meant. This app's own assets validate clean against the same checks.

Exit codes follow house semantics: **0** Complete, **3** Warning, anything else Error.

## Screenshots

![hero](screenshots/00_hero_ledger.png)

| preview | what it shows |
|---|---|
| `00_hero_ledger.png` | dig cost stepping 0.285 J -> 2.276 J -> 18.205 J as the face descends through refinement levels, with ledger totals and a clean audit |
| `01_world_zones.png` | an SDF asset's bounds, seeded zone partition, and a slice of it drawn one character per cell |
| `02_sun_rotation.png` | day and night computed from rotation -- equatorial mean 324.9 W/m^2 against polar 5.7 |
| `03_night_refusal.png` | past the terminator solar falls to zero and digs the site cannot pay for are refused whole |
| `04_conservation_audit.png` | a kilogram that appears from nowhere produces `T201` and exit code 1 |

Regenerate with `python3 make_screenshots.py`; every image is a capture of this app's own console output.

## What is conserved, and how

| quantity | property key | units | minor unit | why it cannot drift |
|---|---|---|---|---|
| mass | `Mass` | `kg` | gram | transfers only; smelting splits product from slag at a declared yield |
| energy | `Energy` | `kg m^2/s^2` | milli-joule | conversions split useful from waste heat; sunlight is the sole external input, recorded as events |
| credits | `Credit` *(proposed upstream)* | dimensionless | cent | sales are double entry: goods cross one way, money the other |
| objects | `Count` | dimensionless | one | a machine appears only through a declared fabrication event |

Balances are Python integers. An integer sum cannot accumulate error, so conservation is **bit-exact** and
testable rather than tolerance-based -- which is also what makes it usable as server-side admission control
later: a client that cheats breaks an invariant, and the audit rejects the action.

## Modules

| module | responsibility | the invariant it proves |
|---|---|---|
| `xdb_units.py` | property keys, unit strings (bracket or bare), dimensional checks | `[m] == m`; a modified key never inherits its head's dimensions |
| `xdb_tally.py` | accounts, transfers, declared events, audit | totals equal opening supply plus every declared event, exactly |
| `xdb_world.py` | SDF assets authored and loaded as `.xcg` | round trip is byte-identical; distances match hand-computed values |
| `xdb_zone.py` | seeded runtime zone partitions | cells tile the domain exactly once; same seed -> same world across `PYTHONHASHSEED` |
| `xdb_mine.py` | depth-priced mining, equipment efficiency | cost never falls with depth and rises at each refinement level; refused digs move nothing |
| `xdb_craft.py` | queued fabrication with intermediates | committed material is always accounted for; brownouts stall rather than destroy |
| `xdb_thermal.py` | operating envelopes, diffusion, breakdown | diffusion conserves total energy exactly; machines stall before they break |
| `xdb_solar.py` | rotating planet, insolation field | night is exactly zero; rotation is periodic to the tick |
| `xdb_grid.py` | per-site solar, storage ceilings, Coupling transmission | delivered plus line losses equals what was sent |
| `xdb_compute.py` | FLOP/energy/time/credit conversions; priced surveying | constants are declared data; one debit per cell, ground untouched |
| `xdb_mint.py` | collateralized minting against locked refined mass | every mint backed by a prior lock; unlocks never strand mints |
| `xdb_haul.py` | Coupling hauling, support Rules, cave-ins | delivered + losses exact; collapse moves mass once per cell |
| `xdb_excavate.py` | SDF excavation: planet field minus union of drill-bit holes | net field is `max(planet, -hole_union)`; mass = displaced volume x density |
| `xdb_campaign.py` | opt-in campaign mode as Rules over existing ledgers | verdict replays from the exported `.xcs` alone |
| `web/` | WebGL2 ray-marched viewer over the same SDF field | Python/JS parity to 1e-9 on planet and net fields |
| `xdb_planet.py` | xc-world-style demo planet (18 leaves), strata, T/P vs depth, site terrain, water rule | deterministic; loads through `PlanetField`; pressure hand-checked |
| `xdb_camera.py` | first/third-person and global camera model over the site field | poses are pure functions of player + site |
| `previews/` | CPU sphere-traced renders of the net field (`make_excavation_previews.py`) | drawn from `net_field` itself, verified non-blank by the generator |
| `planet_previews/` | global planet, ground-level site, strata profile (`make_planet_previews.py`) | xc-world shading model: biome ramp, AO, water-sphere composite |
| `cpp/ledger_crosscheck.cpp` | reads a Python-written `.xcs` through libprotobuf | conservation rules match ledger sums in another language |

## Schema mapping

Everything here is XC-Messages; nothing invents a private format.

| game concept | schema carrier |
|---|---|
| geometric asset | `Topology.implicit_shape` (opcode = server element type code) + parameter channels in `Topology.data` |
| region / claim | seeded partition, minted as a declared discrete field; real `Zone` messages at coupling endpoints |
| world rule-set | `System` with `physical_constants: Record64`, `referenced_files`, `couplings`, `conditions` |
| conservation law | `Rule{pk, op, value}` on the Record64, violations in `failed_values` / `failed_nodes` |
| operating envelope | four `Rule`s -- a range is two comparisons |
| transmission link | `Coupling{source_region, target_region}`, losses landing in an account |
| field data | `Vector64` with declared units and `size_hint = [n, components]` |

See `PLAN.md` for the full design: world conventions, economy, gameplay loop, fairness forces, incentives,
and five schema-feedback items worth filing upstream.

## Status

Built and tested: conservation ledger, SDF assets, seeded zones, depth-priced mining, queued fabrication,
thermal envelopes with diffusion and breakdown, rotating-planet solar, per-site grid with transmission --
and the simulation now runs on it. Each tick harvests sunlight at two sites (equatorial pit and polar
outpost), credits it as declared supply events, mines from the site's own account, smelts in batches so a
backlog is visible, and trades double entry.

Progression is live: an ore backlog buys a machine through queued fabrication, and when it comes online the
same face gets cheaper to cut (18.205 J -> 11.703 J at 20 m with the hydraulic drill). The ladder now holds
two tiers -- hydraulic drill, then a depth-gated plasma extractor -- each validated on a test specimen
before installation and exportable as an invention `.xcs`.

Mining has an SDF field model (`xdb_excavate.py`): the planet is an implicit shape loaded from an
xc-world `.xcg` or a native asset, digs are drill-bit primitives (cylinder, capsule, sphere, round cone)
whose union is subtracted from the planet field, and extracted mass comes from displaced volume times a
declared density. Tunnels are overlapping placements; waste-built structures add solid back with `min()`.
The ledger sim still prices its face digs through `xdb_mine` -- promoting the sim loop onto the net field
is the M5 step, not yet done.

Realtime graphics, first steps: `live` runs one TUI frame per tick, and `web/index.html` ray-marches the
same SDF (planet minus holes) in WebGL2 from `render`-generated `world.json`, with Python/JS parity tests
guarding drift. Not yet built: a full interactive dashboard over live state, server hosting (M6), and
multi-agent play.

## Licence

The four `*.proto` files under `schema/` are links to the repository root and carry their own BSD-3-Clause
licence; that README must travel with them. App code here follows the repository's terms.