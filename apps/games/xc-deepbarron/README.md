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
same face gets cheaper to cut (18.205 J -> 11.703 J at 20 m with the hydraulic drill). The ladder currently
holds one recipe; more tiers are the obvious next step.

Not yet built: the TUI dashboard (M4), the WebGL ray-marched world (M5), promotion to xcompute-server for
heavy work (M6), and hauling between zones.

## Licence

The four `*.proto` files under `schema/` are links to the repository root and carry their own BSD-3-Clause
licence; that README must travel with them. App code here follows the repository's terms.