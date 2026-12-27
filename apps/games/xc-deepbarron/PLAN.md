# xc-deepbarron -- world, economy and gameplay design

Status: M0/M1 built and passing (`xdb_units.py`, `xdb_tally.py`, `xc-deepbarron.py`, C++ cross-check).
This document is the working plan for M2 onward. Decisions are recorded with the schema field that
carries them, so a later reader can check the claim against `spatial.proto` / `concept.proto` rather
than trusting prose.

---

## 1. World: every asset is its own XCG

One geometric asset per `.xcg`. A world is not one file; it is a set of assets plus the System that
binds them together:

| artifact | holds | why separate |
|---|---|---|
| `.xcg` (`Messages.Topology`) | one asset's geometry: `implicit_shape`, bounds, controls, per-asset fields in `data` | authored, hashed and versioned independently; importable by xc-viz / xc-meshqa / xcompute-server as-is |
| `.xcs` (`Messages.System`) | the world rule-set: scripts, models, couplings, `physical_constants`, `referenced_files` | brings the assets to life; JSON is permitted here and only here |
| `.xco` (`Messages.Vector64`) | fields over an asset's nodes/cells: grade, porosity, cost density | large numeric payloads stay out of the System |

Asset references go in **`System.referenced_files`** (repeated string) -- the slot that exists for
exactly this. Small supporting documents ride in `System.embedded_files`. Regions inside an asset are
**`Zone`** messages (`dimensionality = 3` is cell-volume, `bounds` is an `Extrema`), so "the ore body"
is a named sub-region of one XCG rather than a separate file.

### Why implicit/SDF is the right primitive here

1. **One field, two consumers.** An SDF answers "how deep am I from the surface" analytically, which
   is both the containment test physics needs and the distance field the WebGL ray marcher draws.
   xc-testbed's rule applies: a shape that exists only in render code drifts from what physics hits;
   a shape in an XCG is loaded by both and hashed for provenance.
2. **Cost falls out of geometry, not tables.** `TreeControl.max_depth` and `MeshControl.target_n`
   decide how many elements are needed to resolve a boundary. Deep or thin features need finer
   refinement, so mining cost rises with depth *because* h-refinement costs what it costs -- the
   scarcity curve is a convergence study rather than a hand-tuned difficulty table.
3. **Assets stay small and composable.** A shaft is a cylinder minus a box; an ore body is a smooth
   union of blobs. Authoring stays in primitives, and each asset file remains reviewable by eye.

### Encoding convention (inherited from xc-testbed, not invented here)

```
Topology.implicit_shape   Shape tree: group node opcode 0, one dependency per primitive
                          opcode = xcompute-server element type code (HEX8=45 box,
                          SPHERE2=60 sphere, CYLINDER3=80 cylinder along +Y)
Topology.data             Record64 channels carrying parameters in metres:
                          prim.<i>.kind [-], prim.<i>.center [m] (3), prim.<i>.size [m] (1-3)
```

`Shape.value` is a single double and cannot hold a centre plus extents, so parameters ride in `data`.
Per-primitive *names* are deliberately not encoded: `Vector64` holds doubles only and `Topology` has no
per-primitive string slot, so a label would be silently dropped. Select primitives structurally (kind
or order), never by name.

**Ambiguity to file upstream.** The schema gives `Shape.opcode` but defines no CSG composition
semantics -- nothing says whether siblings union, intersect or subtract. xc-testbed resolves this in
loader code (group node = container, primitives evaluated as a union). xc-deepbarron will do the same
*and state it in the file*, then propose explicit composition opcodes upstream the way `Rule.op`'s
dual meaning had to be settled by convention. Until then: **one asset per XCG keeps composition
trivial**, which is a second reason for the one-asset-per-file rule.

### Zones are minted at runtime, never stored in an asset

An `.xcg` stays purely geometric. What a region *means* -- where ore sits, which tailings dam drains to
-- is world state, derived from `(asset bytes, seed)`:

```
mint_zones(asset, seed) -> ZoneSet      grid chosen from the seed (2..4 per axis),
                                        every cell assigned one resource,
                                        records[i] describes cell i (grid order)
ZoneRecord.as_zone()  -> Messages.Zone   materialised only where the schema wants one
```

Two properties make this more than convenience:

* **Repeatability without storage.** A save needs `(asset digest, seed)` to reproduce a world exactly.
  The seed is hashed explicitly rather than handed to `random.Random` as a string, and the self-test runs
  the mint under two different `PYTHONHASHSEED` values -- "same seed" has to mean the same world on
  another machine, not merely in this process.
* **Coverage you can audit.** Cells tile the asset's bounding box exactly once, so every gram of ground
  belongs to precisely one region. A mined-out zone cannot be double-counted, which is what makes mass
  conservation meaningful *across regions* and not just within an account.

Zone ids are non-negative on purpose: xcompute-server reserves negative element ids for utility states
(`Invalid -1`, `Degenerate -2`, `PoorQuality -3` ...), so minting id `-7` would collide with the
platform's own vocabulary.

**Schema gap found while building this.** No message holds a *collection* of Zones -- they exist only as
`Coupling.source_region`/`target_region`, as `Meta.region`, and as ids on `Command.region_id`. A zone set
therefore cannot be stored as geometry at all. xc-deepbarron mints it as a declared discrete field
(`Zone|Id`, dimensionless, one component per grid cell, association stated in the channel comment) plus
metadata, and materialises a real `Zone` only at a coupling endpoint. Upstream proposal: add
`repeated Zone zones` to `Topology`.

---

## 2. Economy: compute is energy, time and credits -- not a fourth ledger

FLOPs are not conserved alongside mass/energy/money; they are a *rate*, and rates belong to whichever
ledger they draw on. Three declared conversions keep it honest:

| relation | meaning | where it is declared |
|---|---|---|
| `Work[J] = FLOPs x e_FLOP` | energy per floating-point operation, including overhead | `System.physical_constants` (Record64) as a named Vector64 |
| `Power[W] = Work[J] / Time[s]` | throughput bound: a machine cannot draw more than its rating | same record; `Time` is the ledger's tick unit |
| `Credits = Price[J] x Work[J]` | market price of work, set by clearing among agents | NPC Systems' accounts + `Coupling` routes |

So the conserved ledgers stay **Mass, Energy, Credit** (M1's three), and compute is derived accounting
over them: a mining operation debits Energy, spends Time to do it, and its cost in Credits is whatever
clearing says. `xdb_compute.py` will own these conversions with every constant declared in the System,
never baked into code -- which means a world can be re-tuned by editing data, and an economy that
assumes 1 pJ/FLOP on one planet and 10 pJ/FLOP on another is just two different `.xcs` files.

Consequences worth designing for:

* **Time is the scheduler.** A tick is simulated seconds; work done per tick is bounded by power draw,
  so "buy more CPUs" is really "draw more watts", and grid imbalance becomes a real constraint rather
  than a UI penalty.
* **Waste heat is inventory.** `convert()` already splits useful from waste exactly, so an inefficient
  machine visibly accumulates slag *and* heat. Nothing is destroyed by arithmetic.
* **Money cannot appear from production.** Sales move goods and credits in both directions (double
  entry); only declared mint/burn events change supply, and the audit names them.

### Depth prices the work; equipment sets how much of it lands

Built as `xdb_mine.py`. Cost is a *step function* of depth, not a tuned curve:

```
refinement_level(depth)   octree levels needed to resolve the face (spacing halves per level)
element_count(level)      8^level -- h-refinement in three dimensions
work_joules               declared energy per element
draw = work / efficiency  what leaves the grid; the remainder lands in heat as waste
```

The unification that matters: **equipment tier *is* the ledger's conversion efficiency.** A better drill
is a higher `efficiency_bps` in the same `convert()` call that already splits useful from waste, so
efficiency and waste-heat are one number that cannot drift apart. Measured in the live sim, cost steps
0.285 J → 2.276 J → 18.205 J as the face descends through refinement levels -- with no difficulty table
anywhere in the code.

Two rules keep it honest:

* An operation either happens completely or not at all. A dig the grid cannot pay for moves nothing and
  says why, so a failed excavation never leaves half its energy behind.
* Ore arrives in grams while `Mass` is declared in kilograms; the conversion goes through the scale the
  ledger declares rather than assuming one. (Getting this wrong silently misprices every dig by 1000x.)

### Crafting: machines are bought with the same three ledgers

Progression is "craft a better machine given energy, materials and credits", which needs no new physics:

| step | mechanism |
|---|---|
| cost | transfers of `Mass`, `Energy` and `Credit` from player accounts into fabrication -- conservation already forbids paying with nothing |
| output | the machine's efficiency is declared data, not code: a `Model` whose algorithm parameters ride in Record64 channels |
| objects | item counts live in a fourth ledger keyed on `Count` (dimensionless, already in the registry), so machines are conserved too -- none appear without materials spent |
| gating | deeper or higher-grade zones require equipment that satisfies a `Rule`; depth is `Length [m]`, so the gate is dimensionally real rather than a level number |

Server-pool contention (N players drawing one Energy account) stays deferred until hosting is real; the
ledger already expresses it, since a shared grid account *is* a contended resource.

---

## 3. Gameplay loop

```
prospect  -> query the asset's SDF and fields (.xco) for grade and depth-to-surface
allocate  -> commit an energy budget; power draw bounds how much work a tick can do
mine      -> mass leaves `ground`, work debits Energy, remainder lands in heat
deposit   -> refine deeper: TreeControl.max_depth rises, element count and cost rise with it
smelt     -> convert() splits product from slag at a declared yield
trade     -> goods cross to the market account, credits cross back; both ledgers stay closed
expand    -> acquire another asset XCG, or couple a new route (System.couplings)
```

Failure states reuse machinery that already exists: a grid imbalance fails a `Rule`, and the failure is
applied as a boundary-condition **`Command`** on the affected **`Zone`** -- xc-testbed's insight that an
in-game event *is* a constraint on a region. Blackouts, cave-ins and market crashes are all that one
mechanism wearing different clothes.

Multi-agent is not a rewrite: an NPC is another `System` with its own accounts, reached through
`Coupling{source_system, target_system, source_region, target_region, sampling_mode}` where the sampling
mode becomes transport cost. Solo-plus-NPC now, and adding agents means adding Systems.

---

## 4. Build order

| milestone | deliverable | acceptance |
|---|---|---|
| M2a | `xdb_world.py`: author/load SDF assets as `.xcg` (one per asset), numpy SDF evaluation | round-trip byte-identical; SDF matches hand-computed values; opcodes match renderer codes |
| M2b | cost model: depth -> refinement level -> element count -> work | cost strictly monotonic in depth and equal to the closed form from `TreeControl`/`MeshControl` |
| M3a | `xdb_compute.py`: FLOP/energy/time/credit conversions, constants declared in the System | changing a constant changes outcomes; no constant lives in code |
| M3b | NPC Systems + `Coupling` trade routes with transport cost | conservation holds across agents; route removal strands supply |
| M4 | TUI dashboard (stocks, flows, prices, event log) | exit codes 0/3/1; screenshots via `termshot.py` |
| M5 | WebGL ray-marched world reusing the same SDF field | Python/JS kernel parity test, as xc-testbed does |
| M6 | promotion: hand heavy mining to xcompute-server | a played session's System runs server-side and returns fields that load back as `.xco` |

---

## 5. Schema feedback: one patch, five items

Filed together rather than scattered, since each came out of building this app:

| item | proposal | why it matters |
|---|---|---|
| `Credit` property key | publish a dimensionless unit-of-account key in `property.cpp` | every economy has to name its money; today we can only report `D401 [info]` |
| `Rule.op` mapping | agree comparator values repo-wide (`1=!= 2=== 3=< 4=>`) | the field is a uint32 that means two different things; xc-ledger already had to interpret it, and we write the mapping into every file we emit |
| CSG composition | define what sibling `Shape` nodes mean (union / subtract / smooth-min) | today each app resolves it privately in loader code |
| `repeated Zone zones` on `Topology` | give zone sets a home | no message can currently hold one, so regions must be smuggled through fields or couplings |
| `size_hint` population | server writes `[n, components]` on every `Vector64` (HANDOFF Issue B) | it is the only reliable FP32/FP64 discriminator a consumer has |

Also worth stating in `apps/README.md`: **game-authored geometry is not "fabricated demo mesh".** That
rule guards engineering data; an authored asset is content, hashed and versioned like any other artifact.

---

## 6. Hosting: xcompute-server as the world's authority

The end state is several players in one world on one server, sharing a ledger and a compute pool. The
schema already carries most of what that needs; the design work is deciding who is authoritative.

| concern | mechanism |
|---|---|
| single source of truth | one `System` per world holds the conserved quantities in `physical_constants`; players are **child Systems** (`System.children`) with their own accounts |
| command log *is* state history | player actions append to `System.script` as `Command`s -- the schema's own instruction stream, so replay needs no bespoke format |
| deterministic concurrency | the server assigns a canonical per-tick order (arrival sequence number); any client can then replay byte-identically. Determinism is what makes multiplayer *auditable*, not merely reproducible |
| shared compute pool | mining kernels run on xcompute-server; work debits the shared Energy account, so contention shows up as queueing and a rising price of compute rather than an infrastructure detail |
| cheating | a client cannot mint mass or credits -- only declared transfers with a counterparty, or production that satisfies its `Rule`s. A conservation breach (`T201`) *is* the rejection criterion |
| per-player views | `.xcm` carries camera and representation; geometry and fields stay server-side |

Authority is server-side, prediction is client-side: clients may extrapolate for responsiveness but every
state change is confirmed against the ledger, and a rejected action reports which invariant it broke.
The audit that already gates single-player runs becomes the server's admission control -- which is the
reason conservation was made exact in M1 rather than approximate.

### What crosses the wire

Game state lives on the server; the browser receives XC-Messages and renders them locally. The split falls
out of what each artifact already is:

| direction | payload | note |
|---|---|---|
| server → client | `.xcg` assets, `.xco` fields, `.xcm` view state | binary protobuf; the repo's JS bindings are CommonJS, so a bundler or protobufjs-light is needed (known constraint) |
| client → server | intended actions as `Command`s | applied in the server's canonical tick order, then echoed back with the resulting balances |
| either | `.xcs` System | JSON permitted here and only here -- useful for diffing a world in review |

The ray marcher draws the same SDF field physics uses, so what a player sees is what the simulation
collides with; xc-testbed's Python/JS parity tests are the precedent for keeping those two honest.
Because assets are hashable files, a client can cache them by digest and fetch only fields that changed.

---

## 7. What keeps it fair as machines get better

Growth is not stopped by rules written to stop it; it is bounded by feedbacks the ledger already implies.
Ordered roughly by how much they matter:

| force | mechanism | why it restores balance |
|---|---|---|
| **Per-tick power ceiling** *(built)* | ambient inflow is fixed per tick; jobs draw from `grid` and stall when it cannot pay | buying machines does not create power, so over-expansion browns out automatically -- the strongest restoring force, and it needs no special rule |
| **Exponential depth cost** *(built)* | element count grows 8^level with refinement | marginal cost outruns marginal revenue; deep ore stops paying before it becomes free |
| **Bounded efficiency** *(built)* | `efficiency_bps` is capped at 10,000 by construction | no equipment can exceed 100%, so skill compounds but never runs away |
| **Finite ore body** *(built)* | mass conserved and `ground` is a fixed stock | high-grade zones exhaust, forcing expansion into new assets -- which costs credits and power |
| **Waste heat accumulation** *(to add)* | every conversion lands its remainder in `heat`; nothing removes it yet | propose a `Temperature` Rule whose failure applies a boundary-condition `Command` to a Zone (blackout or meltdown), making cooling a recurring investment |
| **Endogenous prices** *(to add)* | proceeds per kg currently fixed at 3.50; make price respond to market overhang | flooding the market depresses its own payout, so monoculture strategies self-punish and diversification pays |
| **Maintenance as a closed loop** *(to add)* | machines wear; scrap returns `Mass` and decrements `Count` through declared events | capital cannot accumulate forever without recurring material spend |
| **Monetary sinks** *(partly built)* | declared burn events retire supply; fees already exist in the ledger | counters any minting, and inflation stays observable because goods are conserved while money is not |

Fairness *between* players comes from authority rather than balance tuning: the server owns the ledger, so
no client can edit state; deterministic replay makes a dispute verifiable by a third party; and a
conservation breach is simply a rejected action. Skill lives in allocation decisions, not in tampering.

One asymmetry to watch: if mesh or CAE quality affects yield (see §8), real engineering skill wins.
The mitigation is advisory tiers plus assistive QA -- findings that teach rather than block, with only
dimensional conformance enforced as a hard gate.

---

## 8. Incentives beyond points, and ties into the rest of the deck

The durable reward is not a score; it is **artifacts that mean something outside the game**.

| incentive | how it works | which app carries it |
|---|---|---|
| provable reputation | a played session exports its System, and provenance (byte + semantic digest) becomes a dossier a player can show | `xc-ledger` |
| real engineering output | progression gated by running the exported world for real: units validated, study converged, mesh quality scored | `xc-modelqa`, `xc-converge`, `xc-meshqa` |
| assets that travel | an `.xcg` authored here loads as xc-testbed's map, renders in a viewer, and is exchanged between players as a file | `xc-testbed`, `xc-viz`, `xc-xfer` |
| markets beyond NPCs | grade and price fields (`.xco`) tradeable peer to peer through the exchange tooling | `xc-xfer` |
| physically honest scores | leaderboard dimensions like lowest waste heat per kg or highest mass yield per joule -- thermodynamically meaningful, not arbitrary | this app's audit |
| seed culture | `(asset digest, seed)` reproduces a world exactly, so famous worlds replay and save-digests circulate | `xdb_zone` |
| accessible design | describe a machine in words, get XC files that must pass QA before they are craftable | `xc-copilot`, `xc-forge` |

The loop worth protecting: **playing well makes you better at the real thing.** A player optimising a
production chain is doing dimensional analysis, refinement studies and convergence checks -- and the
game grades that work with the same tools an engineer would use, instead of inventing a score of its own.

---

## 9. One planet, sunlight for power, machines that can fail

### The world is a planet shared by everyone on the server

Assets are sites *on* a planet rather than isolated levels: each `.xcg` is a location (an ore body, a
ridge, a basin), zones partition it into claims (§1), and planet-scale fields -- insolation, ambient
temperature, resource grade -- ride as `.xco` over the same grid. Players share one ledger world (§6):
the server owns state, clients render what they are sent.

### Power comes from sunlight, and day/night is geometry rather than a schedule

Built as `xdb_solar.py`. The planet rotates at a declared rate, so each site has an hour angle advancing
with the tick, and what reaches the ground is `cos(zenith)` times the solar constant -- zero once the site
rotates past the terminator. **Nothing in the module decides when it is night; it computes where the sun
is.** Tick zero puts longitude 0 under the sun, so a site there sees noon immediately and antipodal
midnight half a rotation later.

```
insolation_w_m2(planet, site, tick)   clear-sky flux: 1361 W/m^2 x transmittance x cos(zenith)
insolation_field(...)                 Vector64 "Energy|Flux", units kg/s^3, one component per cell
Generation = flux x panel_area x efficiency x tick_seconds -> credited as declared supply events
```

The field is a real XC quantity, not a private array: irradiance in W/m^2 *is* `kg/s^3`, which is exactly
the registry's `Energy|Flux` dimension, so name, units and component count all validate against the schema.
That check immediately caught a genuine bug -- my parser resolved modified keys by their head alone, so
`Mass|Density` would have been treated as mass and every compound key mis-dimensioned. Whole phrases are
now authoritative before any head fallback.

Two payoffs over an inexhaustible reservoir: power becomes *geographic* (latitude and tilt change a site's
daily total, so where you build matters), and intermittency becomes one of §7's restoring forces --
over-expansion stalls at dusk whether or not anyone wrote a rule to stop it. Sunlight is an external flux,
so generation is recorded as **declared supply events** ("insolation at zone N") rather than depletion of
an ambient account; the audit can still explain every joule in the world.

### Per-site solar and storage, interconnected by Coupling

Built as `xdb_grid.py`. Each site owns its Energy account and its own storage ceiling; there is no
planet-wide grid to draw on for free. Interconnection goes through **`Coupling`**, which is already the
schema's idea of a link between two regions -- so transmission between sites is modelled as what it
physically is: a transfer with losses, where the losses land in `grid_losses` instead of evaporating.

| rule | why |
|---|---|
| storage is the site account under a ceiling, not a second pocket beside it | splitting one battery into two adds bookkeeping without adding physics; headroom is what players care about |
| surplus at full charge is **curtailed and reported**, never credited | energy that never entered the world cannot be invented as supply, and hiding curtailment would conceal how much array a site can actually use |
| draws are all-or-nothing | a half-funded operation leaves no way to say which part of it happened |
| line losses are inventory | long hauls become visibly expensive rather than free infrastructure, and total energy stays exact across an interconnected world |

Verified: noon generates and the declared event explains the growth; the night side generates exactly zero;
a polar site at zero obliquity under-generates an equatorial one (geography matters); a small battery
curts surplus instead of exceeding its ceiling; transmission conserves total energy to the milli-joule with
delivered + losses accounting for everything sent; sites are independent when drawing; and two identical
harvests produce identical ledger digests.

### Machines have operating envelopes, and they can fail

Built as `xdb_thermal.py`. An envelope is temperature and pressure bounds expressed as **`Rule` pairs** on
a Record64 -- a range is two comparisons, so four rules carry it, and violations land in `failed_values`
and `failed_nodes`, which is what those fields exist for. Bounds are inclusive: a machine sitting exactly
at its limit is compliant, because a boundary that fails at the boundary is unreachable.

Pressure is physical rather than arbitrary -- overburden is `rho * g * h` (lithostatic), dimensioned as
the registry's own `Pressure` key, so "this depth needs better equipment" follows from arithmetic instead
of a level table. I added `Pressure`, `ThermalConductivity` and `SpecificHeat` to the vendored registry;
all three are real server keys, so envelopes validate against reality rather than against us.

Heat dissipates by **diffusion across the zone grid**: explicit pairwise transfers between neighbouring
cells, equal and opposite, stored in integer milli-joules. Total energy is therefore exact after any number
of steps -- verified over 40 steps on a seeded field, with monotonic cooling of the hot cell and no negative
energy anywhere. Temperature is *derived* from stored energy and declared heat capacity rather than diffused
directly, because diffusing temperature would silently violate conservation wherever capacities differ.

Failure escalates deliberately: outside the envelope a machine **stalls immediately**, and after
`break_after` consecutive violations it **breaks**. A broken machine deposits no heat and draws no power;
repair costs materials and credits through declared events (`Count` decrement, mass back to scrap), which is
the maintenance sink §7 asks for.

### Repairs come in two kinds

Built alongside the envelope in `xdb_thermal.py`. What broke decides how it can be fixed:

| damage | repair | why |
|---|---|---|
| thermal excursion only | **in place** -- tune, cool, re-commission | a wrench and a heat sink reach it where it stands |
| pressure or structural | **haul out**, then rebuild | the frame has to come apart somewhere accessible; hauling is transport between zones, which `Coupling` already expresses |

An on-site repair refuses outright when the damage is structural rather than silently "succeeding" --
otherwise logistics would be optional and depth would carry no risk worth managing. Repairing into still
hostile heat returns the machine to *stalled*, not running, which is the honest outcome: the fix worked,
the environment has not changed.

**Where FEM fits.** xcompute-server has thermal and elasticity solvers. The game keeps a cheap nodal model
for the whole planet and can hand a Zone plus material properties to the server when fidelity matters --
near a breakdown, or for a player's showcase build. That is the same promotion path as §6: approximate where
scale demands it, exact where it counts, with the schema carrying both.