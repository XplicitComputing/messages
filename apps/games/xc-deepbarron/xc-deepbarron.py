#!/usr/bin/env python3
"""xc-deepbarron -- a closed-economy sandbox where compute is the scarce input.

The world's state *is* an XC System. Mass, energy and credits live in accounts held by a Tally;
every operation moves value between them or splits it, and nothing is ever created except through
declared mint/burn events. Mining costs energy because work is drawn from the grid account and the
remainder lands in waste heat -- losses are inventory, not arithmetic dust.

    python3 xc-deepbarron.py sim --ticks 24 --seed 7 --out deepbarron.xcs
    python3 xc-deepbarron.py report deepbarron.xcs
    python3 xc-deepbarron.py --self-test

Exit codes follow the house semantics: 0 Complete, 3 Warning, anything else Error.
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

import xdb_campaign                                            # noqa: E402
import xdb_camera                                              # noqa: E402
import xdb_chains                                              # noqa: E402
import xdb_compute                                             # noqa: E402
import xdb_craft                                               # noqa: E402
import xdb_excavate                                            # noqa: E402
import xdb_grid                                                # noqa: E402
import xdb_mint                                                # noqa: E402
import xdb_mine                                                # noqa: E402
import xdb_solar                                               # noqa: E402
import xdb_tally as tally_mod                                    # noqa: E402
from xdb_tally import Quantity, Tally, TallyError                 # noqa: E402

# The three ledgers. Units are declared in major units; balances count minor units so that every sum
# is an integer sum. Energy is written the way Units::getString() writes it -- slash form.
QUANTITIES = (
    Quantity("Credit", "[ ]", 100),                    # cents; dimensionless by construction
    Quantity("Mass", "kg", 1_000),                     # gram resolution: balances count grams
    Quantity("Energy", "kg m^2/s^2", 1_000),           # milli-joule resolution
    Quantity(xdb_craft.COUNT_KEY, "[ ]", 1),           # machines and other objects; conserved too
)

# Two sites on one rotating planet: an equatorial pit and a high-latitude outpost. Their daily totals
# differ by more than an order of magnitude, which is the point -- where you build decides your power.
# Panel areas are deliberately small: a tick is one minute and the sun delivers kilojoules per square
# metre per second, so realistic hardware would out-generate the entire economy by five orders of magnitude
# and every joule would be curtailed. These figures put generation on the same scale as a dig, which is
# what makes day, night and storage matter instead of being decorative.
PLANET = xdb_solar.Planet(tilt_deg=0.0)
SITE_ALPHA = xdb_grid.SitePower(name="alpha", site=xdb_solar.Site("equatorial pit", 0.0, 0.0),
                                panel_area_m2=0.01, efficiency=0.20, capacity_j=5_000.0)
SITE_BETA = xdb_grid.SitePower(name="beta", site=xdb_solar.Site("polar outpost", 78.0, 150.0),
                               panel_area_m2=0.01, efficiency=0.20, capacity_j=2_000.0)
SITES = (SITE_ALPHA, SITE_BETA)
PIT_SITE = SITE_ALPHA                              # the settlement's pit draws from its own site

# Accounts are declared per quantity. Sunlight is the only external input, so it enters as declared
# supply events at each site rather than draining a reservoir that never refills.
# Account names are written out rather than indexed out of another module's tuple: a positional reference
# here would silently pick the wrong account the day that tuple is edited. _self_test asserts these cover
# everything fabrication uses, so the two cannot drift apart unnoticed.
ACCOUNTS = {
    "Credit": ("bank", "player", "market", "escrow"),
    # goods leave the settlement through "market", so a sale moves mass and credits together; fab_escrow
    # is where committed material waits, which is what makes a stalled job auditable rather than missing
    "Mass": ("ground", "store", "product", "slag", "market", "player", "fab_escrow",
             "fab_alloy", "fab_frame", "equipment", xdb_mint.ESCROW_ACCOUNT,
             "talus", "haul_losses", "fill", "structures"),
    xdb_craft.COUNT_KEY: ("equipment",),
    # power is per-site: each site owns its account, and line losses land in their own rather than vanishing
    "Energy": (SITE_ALPHA.name + ".grid", SITE_BETA.name + ".grid", "plant", "heat",
               xdb_grid.LOSS_ACCOUNT),
}

BY_KEY = {quantity.key: quantity for quantity in QUANTITIES}

OPENING = {                                        # major units, fixed so runs are reproducible
    "Credit": {"bank": 10_000.0, "player": 250.0, "market": 5_000.0, "escrow": 0.0},
    "Mass": {"ground": 500.0, "store": 0.0, "product": 0.0, "slag": 0.0, "market": 0.0,
             "player": 0.0, "fab_escrow": 0.0, "fab_alloy": 0.0, "fab_frame": 0.0,
             "equipment": 0.0},
    # a small starting charge at each site; everything after this comes from sunlight
    "Energy": {SITE_ALPHA.name + ".grid": 20.0, SITE_BETA.name + ".grid": 5.0,
               "plant": 0.0, "heat": 0.0, xdb_grid.LOSS_ACCOUNT: 0.0},
}

# Smelt yield is no longer a constant: it follows the strata grade sampled this tick (xdb_chains).
# The vein body the pit works toward, as an SDF primitive; signed distance to it picks which
# transition matrix applies. It spans depths 9..19 m, so shallow digging is barren and rich rock
# only appears once the face has earned its way down.
VEIN_PRIMITIVE = ("sphere", (0.0, -14.0, 0.0), (5.0,))
PIT_START_DEPTH_M = 4.0                          # where the first cut begins
PIT_DEEPENS_M_PER_TICK = 1.5                     # each tick the working face sits lower than it was
# The ore body is finite, so the face is too: past its extent there is nothing to dig and cost would grow
# without bound (8^level), which turns late game into arithmetic noise rather than a decision.
MAX_FACE_DEPTH_M = 20.0
SMELT_BATCH_G = 600                              # charge per tick; below intake, so a backlog is visible

ORE_PRICE_CREDITS = 3.50                         # market buys product at this price per kg

# Rule.op is a uint32 whose own comment allows either a comparator or a queue priority; xc-ledger
# reads 1..8 as comparators and anything above that as priority. The proto lists the four
# comparators in this order, so this app uses that order -- and writes the mapping into the file,
# because a rule nobody can read is worse than a rule nobody wrote.
RULE_OP = {"!=": 1, "==": 2, "<": 3, ">": 4}


def new_tally() -> Tally:
    """A world with its opening balances funded and nothing else assumed.

    Fabrication jobs belong to a world, so a fresh tally starts with an empty queue;
    otherwise a previous world's in-flight job would be stepped against this ledger."""
    xdb_craft.clear_queue()
    ledger = Tally()
    for quantity in QUANTITIES:
        ledger.declare(quantity, accounts=ACCOUNTS[quantity.key])
    for key, accounts in OPENING.items():
        for account, major in accounts.items():
            ledger.fund(key, account, major)
    return ledger


def simulate(ledger: Tally, ticks: int, seed: int, *, on_tick=None) -> list[str]:
    """Advance the world deterministically. Same seed and tick count give the same digest.

    Each tick is one unit of simulated time; no wall clock is read anywhere in this module, which is
    what makes a played session reproducible enough to promote into a real study later.
    """
    # One salted rng stream per stochastic process: adding a chain never reshuffles another's draws,
    # and every draw is recorded as an event, so replay reads the record rather than the PRNG.
    strata_rng = random.Random(seed ^ 0x5A17A)
    weather_rngs = {power.name: random.Random(seed ^ (0xBEEF1 if power.name == "alpha" else 0xBEEF2))
                    for power in SITES}
    strata_state = xdb_chains.STRATA_STATES[0]   # the face starts in barren rock
    weather_state = {power.name: "clear" for power in SITES}
    ledger.chains = xdb_chains.chain_registry()  # definitions travel with the world, not just draws
    log: list[str] = []
    tool = xdb_mine.STARTER_DRILL
    tier = 0                                     # how far up the progression ladder we have climbed
    face_depth = PIT_START_DEPTH_M               # advances with successful digs, not with the clock
    for _ in range(ticks):
        ledger.tick += 1

        # sunlight first: each site harvests what its own panels see and stores it under its own ceiling.
        # Surplus at full charge is curtailed and reported rather than quietly invented as supply.
        # Cloud cover is a persistent Markov process per site, not independent weather noise.
        harvested, curtailed = {}, 0
        for power in SITES:
            chain = xdb_chains.weather_chain(power.name)
            next_state = chain.sample(weather_rngs[power.name], weather_state[power.name])
            xdb_chains.record_draw(ledger, chain.name, weather_state[power.name], next_state)
            weather_state[power.name] = next_state
            credited, spilled = xdb_grid.harvest(
                ledger, power, PLANET, ledger.tick,
                transmittance=xdb_chains.transmittance(next_state))
            harvested[power.name] = credited / xdb_mine.MINOR_PER_JOULE
            curtailed += spilled / xdb_mine.MINOR_PER_JOULE

        # progression: with nothing in flight and the means to pay, queue the next machine. Material comes
        # out of the store, so a backlog of ore is what buys better equipment -- which then digs cheaper.
        queued = None
        if not xdb_craft.pending() and tier < len(xdb_craft.PROGRESSION):
            recipe = xdb_craft.PROGRESSION[tier]
            if not xdb_craft.is_validated(recipe):
                # an invention is validated on a test specimen before it may be installed
                xdb_craft.research_recipe(recipe)
            try:
                xdb_craft.install_recipe(recipe)
                xdb_craft.submit(ledger, recipe, current_depth_m=face_depth)
                queued = recipe.name
            except (xdb_craft.CraftError, TallyError):
                queued = None                    # cannot afford it yet; try again next tick
        xdb_craft.step(ledger, advance_clock=False,
                       power_account=xdb_grid.grid_account(PIT_SITE.name))   # this world owns the clock

        upgraded = None
        for job in xdb_craft.completed_on(ledger, ledger.tick):
            tier += 1
            tool = xdb_mine.Equipment(name=job.recipe.name, tier=tier,
                                      efficiency_bps=job.recipe.efficiency_bps)
            upgraded = f"{tool.name} online ({tool.efficiency_bps / 100:.0f}% efficient)"

        # mining: the face deepens only when a dig succeeds, so cost tracks real progress rather than the
        # clock. A better tool draws less for the same rock; a dig the site cannot pay for is refused whole.
        # What the rock turns out to be is sampled from a Markov chain whose matrix is selected by the
        # face's signed distance to the vein body -- geometry says where we are, the chain says what
        # we find. Faulted rock costs the dig but does not advance the face.
        depth_m = min(face_depth + PIT_DEEPENS_M_PER_TICK, MAX_FACE_DEPTH_M)
        exhausted = ledger.balance("Mass", "ground") == 0
        import xdb_world as world_mod
        vein_prim = world_mod.Primitive(*VEIN_PRIMITIVE)
        distance_m = float(world_mod.primitive_sdf([[0.0, -depth_m, 0.0]], vein_prim)[0])
        next_state = xdb_chains.strata_chain(distance_m).sample(strata_rng, strata_state)
        xdb_chains.record_draw(ledger, "strata", strata_state, next_state)
        strata_state = next_state
        low_g, high_g = xdb_chains.mass_range_g(strata_state)
        try:
            cost = xdb_mine.mine(ledger, depth_m=depth_m,
                                 ore_grams=strata_rng.randint(low_g, high_g),
                                 equipment=tool,
                                 power_account=xdb_grid.grid_account(PIT_SITE.name))
            refused = None
            if strata_state != "faulted":
                face_depth = depth_m              # the pit only gets deeper by actually cutting rock
        except (xdb_mine.MineError, TallyError) as error:
            cost, refused = None, str(error)

        # smelting splits mass rather than destroying it: product out, slag accounted for exactly.
        # Yield follows the grade sampled this tick; a fixed charge per tick keeps a visible store
        # instead of draining it to zero every time.
        store = ledger.balance("Mass", "store")
        if store:
            batch = min(store, SMELT_BATCH_G)
            ledger.convert("Mass", "store", "product", "slag",
                           xdb_chains.grade_bps(strata_state), minor_amount=batch)

        # trade is double entry: goods cross to the market and credits cross back. Neither ledger
        # gains anything, which is why a sale can never be a source of new money.
        product = ledger.balance("Mass", "product")
        if product:
            sold_grams = min(product, 4_000)
            proceeds_minor = sold_grams * int(ORE_PRICE_CREDITS * 100) // 1_000
            payable = min(proceeds_minor, ledger.balance("Credit", "market"))
            if payable:
                ledger.transfer("Mass", "product", "market", sold_grams)
                ledger.transfer("Credit", "market", "player", payable)
        dig = (f"{cost.draw_minor / xdb_mine.MINOR_PER_JOULE:7.3f} J @ {depth_m:5.1f} m"
               if cost is not None else f"refused ({refused})")
        spill = f"spill {curtailed:6.1f} J" if curtailed else "           "
        note = " (ground exhausted)" if exhausted and cost is not None else ""
        event = f"  [{upgraded}]" if upgraded else (f"  [queued {queued}]" if queued else "")
        log.append(f"tick {ledger.tick:4d}  solar={harvested[PIT_SITE.name]:7.2f} J  "
                   f"wx={weather_state[PIT_SITE.name]:<8} strata={strata_state:<9} {spill}  "
                   f"dig={dig}{note}  store={major_of(ledger, 'Mass', 'store'):7.3f} kg  "
                   f"heat={major_of(ledger, 'Energy', 'heat') * 1000:9.1f} mJ{event}")
        if on_tick is not None:
            on_tick(ledger, log[-1])
    return log


def major_of(ledger: Tally, key: str, account: str) -> float:
    """One balance in the units its quantity declares."""
    return BY_KEY[key].major(ledger.balance(key, account))


def build_system(ledger: Tally) -> object:
    """Serialise the ledger as an XC System: one Vector64 per quantity, accounts as components.

    physical_constants is where a System declares what its physics insists upon, so each quantity's
    conservation law goes there as a Rule -- op '=' against the total that declared supply allows.
    A breach therefore shows up in failed_values, the field meant for it, instead of a private log.
    """
    import concept_pb2
    import vector_pb2

    system = concept_pb2.System()
    record = system.physical_constants
    record.name = "xc-deepbarron ledger"
    record.owner = "xc-deepbarron"
    record.length_units = 0                                     # metres, per spatial.proto enum

    for quantity in QUANTITIES:
        accounts = ACCOUNTS[quantity.key]
        vector = record.data.add()
        vector.name = quantity.key
        vector.units = quantity.units_string
        vector.components = len(accounts)
        vector.interleaved = False
        vector.comment = f"balances per account, minor units {quantity.minor_per_major}/major"
        vector.values.extend(quantity.major(ledger.balance(quantity.key, account))
                             for account in accounts)
        # size_hint is the only reliable FP64 discriminator when a consumer reads this back
        vector.size_hint.extend([1, len(accounts)])

        expected = ledger.expected_total(quantity.key)
        rule = record.requirements.add()
        rule.pk = quantity.key
        rule.op = RULE_OP["=="]
        rule.value = float(quantity.major(expected))
        observed = quantity.major(ledger.total(quantity.key))
        if abs(observed - rule.value) > 1e-9:
            rule.failed_values.extend([observed])

    system.notes.append(f"tick {ledger.tick}")
    system.notes.append(f"digest {ledger.digest()}")
    # Declared constants ride in physical_constants too: compute conversions and the collateral
    # rate are data a world can be re-tuned by editing, not code (PLAN §2, addendum P1/P2).
    for vector in xdb_compute.constants_record() + [xdb_mint.terms_vector()]:
        record.data.append(vector)

    system.notes.append("Rule.op mapping: " + ", ".join(f"{v}={k}" for k, v in sorted(
        RULE_OP.items(), key=lambda item: item[1])) + " (proposed; comparators are 1..8)")

    # Stochastic processes travel as Models too: each chain's transition matrix rides in
    # markov_matrix with state names in dofs, so a re-read restores the definitions rather than
    # only the draws they produced. The encoding convention is stated here, not assumed.
    if ledger.chains:
        system.notes.append("markov_matrix encoding: size_hint=[n,n], indices are row*n+col, "
                            "values are basis-point weights summing to 10000 per row")
        for name in sorted(ledger.chains):
            chain = ledger.chains[name]
            model = system.models.add()
            model.name = chain.name
            model.dofs.extend(chain.states)
            model.algorithms.append("xdb_chains.sample")
            model.markov_matrix.CopyFrom(xdb_chains.to_markov_matrix(chain))

    # Supply has to travel with the balances. A re-read ledger that cannot explain why its totals exceed
    # opening supply would fail its own audit -- correctly, since the explanation was thrown away.
    # Lock/unlock/terminal records use their own note prefixes but keep event field order, so a
    # re-read replays the single ordered stream exactly as it happened.
    for key in sorted(ledger.opening):
        if ledger.opening[key]:
            system.notes.append(f"opening|{key}|{ledger.opening[key]}")
    for event in ledger.events:
        prefix = {"supply": "event", "mint": "event",
                  "lock": "lock", "unlock": "unlock", "terminal": "terminal",
                  "draw": "draw"}.get(event.kind, "event")
        note = (f"{prefix}|{event.tick}|{'+' if event.signed else '-'}|{event.quantity}"
                f"|{event.account}|{event.amount_minor}|{event.reason}")
        if event.collateral_grams:
            note += f"|{event.collateral_grams}"
        system.notes.append(note)
    return system


def ledger_from_system(system) -> Tally:
    """Rebuild a working ledger from an exported System: balances, opening supply and every event.

    Balances come from the vectors; the audit's expectation comes from replaying declared supply. Reading
    one without the other would compare a world against an empty history and call it a breach.
    """
    from xdb_tally import Event

    ledger = Tally()
    for quantity in QUANTITIES:
        ledger.declare(quantity, accounts=ACCOUNTS[quantity.key])

    for note in system.notes:
        parts = note.split("|")
        if note.startswith("tick "):
            ledger.tick = int(note.split()[1])
        elif parts[0] == "opening" and len(parts) == 3:
            ledger.opening[parts[1]] = int(parts[2])
        elif parts[0] in ("event", "lock", "unlock", "terminal") and len(parts) in (7, 8):
            _, tick, sign, key, account, amount, reason = parts[:7]
            kind = {"event": None, "lock": "lock", "unlock": "unlock",
                    "terminal": "terminal"}[parts[0]]
            grams = int(parts[7]) if len(parts) == 8 else 0
            # a plain event is a supply record unless it carries collateral grams (a mint)
            ledger.events.append(Event(int(tick), key, account, int(amount), reason,
                                       signed=sign == "+", kind=kind or ("mint" if grams else "supply"),
                                       collateral_grams=grams))
        elif parts[0] == "draw" and len(parts) == 7:
            # draw|tick|+|chain|from_state|0|to_state -- a sampled transition, no totals involved
            _, tick, _sign, chain_name, from_state, _amount, to_state = parts
            ledger.events.append(Event(int(tick), chain_name, from_state, 0, to_state,
                                       signed=True, kind="draw"))

    for model in system.models:
        if model.HasField("markov_matrix") and list(model.dofs):
            ledger.chains[model.name] = xdb_chains.from_markov_matrix(
                model.markov_matrix, states=tuple(model.dofs))

    for vector in system.physical_constants.data:
        if vector.name not in BY_KEY:      # declared constants, not balances
            continue
        scale = BY_KEY[vector.name].minor_per_major
        for account, major in zip(ACCOUNTS[vector.name], vector.values):
            ledger.balances[(vector.name, account)] = int(round(major * scale))
    return ledger


def quantity_major(event) -> str:
    return f"{event.amount_minor / BY_KEY[event.quantity].minor_per_major:g}"


def write_system(system, path: Path) -> None:
    """Write a .xcs. JSON is permitted alongside it for System files; binary is the default here."""
    path.write_bytes(system.SerializeToString())


def read_system(path: Path):
    import concept_pb2
    system = concept_pb2.System()
    system.ParseFromString(path.read_bytes())
    return system


def report(ledger: Tally) -> str:
    lines = [f"xc-deepbarron ledger after tick {ledger.tick}", ""]
    for quantity in QUANTITIES:
        accounts = ACCOUNTS[quantity.key]
        cells = ", ".join(f"{a}={quantity.major(ledger.balance(quantity.key, a)):g}"
                          for a in accounts)
        lines.append(f"  {quantity.key:<7} total={quantity.major(ledger.total(quantity.key)):>12g} "
                     f"[{quantity.units_string}]  {cells}")
    findings = ledger.audit()
    lines.append("")
    if findings:
        lines.extend(f"  {finding}" for finding in findings)
    else:
        lines.append("  audit clean: every total equals its declared supply")
    lines.append(f"  digest {ledger.digest()}")
    return "\n".join(lines)


RESOURCE_GLYPH = {"ore": "O", "waste": ".", "water": "~"}


def world_view(seed: int = 7) -> str:
    """Author an asset, mint its zones and draw the middle slice of the partition.

    Rendered from the same modules the simulation uses, so what is drawn here is what would be mined.
    """
    import xdb_world as world
    import xdb_zone as zone

    prims = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,)),          # ore body below surface
             world.Primitive("cylinder", (3.0, -6.0, 0.0), (1.5, 4.0))]     # shaft standing in it
    asset = world.author_asset("ore_body_a", prims)
    partition = zone.mint_zones(asset, seed=seed)
    low, high = partition.bounds

    lines = [f"asset ore_body_a: {len(prims)} primitives, bounds "
             f"[{low[0]:.1f}, {low[1]:.1f}, {low[2]:.1f}] .. [{high[0]:.1f}, {high[1]:.1f}, {high[2]:.1f}] m",
             f"zones minted from seed {seed}: grid {'x'.join(map(str, partition.counts))}, "
             f"{len(partition.zone_ids())} regions"]
    for zone_id in partition.zone_ids():
        cells = partition.cells_of(zone_id)
        resource = partition.records[int(cells[0])].resource
        lines.append(f"  region {zone_id}: {resource:<6} {cells.size:3d} cells")

    # a horizontal slice through the middle of the grid, one character per cell
    ix = partition.counts[0] // 2
    iy = partition.counts[1] // 2
    lines.append(f"\nslice at x-index {ix}, y-index {iy} (z increases downward):")
    for iz in range(partition.counts[2]):
        row = "".join(RESOURCE_GLYPH.get(
            partition.records[((i * partition.counts[1]) + iy) * partition.counts[2] + iz].resource, "?")
            for i in range(partition.counts[0]))
        lines.append(f"  {row}")

    # a plain nested list is enough: primitive_sdf converts to an array itself
    probe = [[0.0, -12.0, 0.0]]
    depth_m = -float(world.primitive_sdf(probe, prims[0])[0])
    lines.append(f"\nSDF probe at the ore body centre: {depth_m:.1f} m below its surface "
                 f"(refinement level {xdb_mine.refinement_level(depth_m)}, "
                 f"{xdb_mine.element_count(xdb_mine.refinement_level(depth_m))} elements)")
    return "\n".join(lines)


def sun_view() -> str:
    """Insolation across one full rotation for an equatorial and a polar site.

    Day and night are computed, not scheduled: the bars fall where cos(zenith) does.
    """
    import xdb_solar as solar

    planet = solar.Planet(tilt_deg=0.0)
    sites = (("equator ", solar.Site("equatorial mine", 0.0, 0.0)),
             ("polar   ", solar.Site("polar mine", 89.0)))
    peak = solar.SOLAR_CONSTANT_W_M2 * solar.ATMOSPHERE_TRANSMITTANCE
    width = 60
    lines = [f"insolation over one rotation ({planet.rotation_ticks} ticks), "
             f"clear-sky maximum {peak:.0f} W/m^2", ""]
    for label, site in sites:
        bars = []
        for tick in range(0, planet.rotation_ticks, planet.rotation_ticks // width):
            flux = solar.insolation_w_m2(planet, site, tick)
            filled = int(round(flux / peak * width)) if peak else 0
            bars.append("#" if filled > 0 else ".")
        daily = solar.daily_total_w_m2(planet, site)
        lines.append(f"  {label} |{''.join(bars)}| mean {daily:6.1f} W/m^2")
    noon = solar.insolation_w_m2(planet, sites[0][1], 0)
    midnight = solar.insolation_w_m2(planet, sites[0][1], planet.rotation_ticks // 2)
    lines.append(f"\n  equatorial site at tick 0: {noon:.0f} W/m^2; "
                 f"half a rotation later: {midnight:.0f} W/m^2 (night is exactly zero)")
    return "\n".join(lines)


def _self_test() -> int:
    first = new_tally()
    simulate(first, 24, seed=7)
    second = new_tally()
    simulate(second, 24, seed=7)
    if first.digest() != second.digest():
        print("FAIL two runs from one seed disagree")
        return 1

    other = new_tally()
    simulate(other, 24, seed=8)
    if other.digest() == first.digest():
        print("FAIL a different seed produced the same world")
        return 1

    for ledger in (first, second):
        findings = ledger.audit()
        errors = [f for f in findings if f.severity == "error"]
        if errors:
            print(f"FAIL conservation breached: {errors}")
            return 1

    # the exported System must read back with the same numbers it was written with
    system = build_system(first)
    path = HERE / "_selftest.xcs"
    try:
        write_system(system, path)
        loaded = read_system(path)
        # quantity vectors come first; declared-constant channels follow them
        if [v.name for v in loaded.physical_constants.data[:len(QUANTITIES)]] != \
                [q.key for q in QUANTITIES]:
            print("FAIL exported ledger lost a quantity")
            return 1
        if not any(v.name == "e_FLOP" for v in loaded.physical_constants.data):
            print("FAIL declared compute constants did not survive the round trip")
            return 1
        for original, restored in zip(system.physical_constants.data,
                                      loaded.physical_constants.data):
            if list(original.values) != list(restored.values):
                print(f"FAIL {original.name} did not survive the round trip")
                return 1
            want_hint = [1, len(ACCOUNTS[restored.name])] if restored.name in BY_KEY else [1, 1]
            if list(restored.size_hint) != want_hint:
                print(f"FAIL {restored.name} lost its size_hint discriminator")
                return 1
        rules = {r.pk: r for r in loaded.physical_constants.requirements}
        if set(rules) != {q.key for q in QUANTITIES}:
            print("FAIL conservation rules did not survive the round trip")
            return 1
        # a rule must stay readable by another app: comparator ops live in 1..8, per xc-ledger's reading
        if any(not 1 <= rule.op <= 8 for rule in rules.values()):
            print(f"FAIL a rule carries an op outside the comparator range: "
                  f"{ {k: r.op for k, r in rules.items()} }")
            return 1
    finally:
        path.unlink(missing_ok=True)

    # accounts this world exports must cover everything fabrication uses, or balances would be dropped
    for quantity_key, needed in (("Mass", xdb_craft.MASS_ACCOUNTS),
                                 ("Credit", xdb_craft.CREDIT_ACCOUNTS)):
        missing = [account for account in needed if account not in ACCOUNTS[quantity_key]]
        if missing:
            print(f"FAIL {quantity_key} accounts do not cover fabrication: missing {missing}")
            return 1
    if xdb_craft.COUNT_KEY not in ACCOUNTS:
        print("FAIL the object ledger is not declared, so machines would not be exported")
        return 1

    # a tampered ledger must be reported, and must change the exit code with it
    tampered = new_tally()
    simulate(tampered, 5, seed=3)
    tampered.balances[("Mass", "ground")] += 1_000
    if tampered.exit_code() != 1:
        print("FAIL a fabricated kilogram did not exit 1")
        return 1

    print("xc-deepbarron: all checks passed")
    return 0


def render_world(seed: int = 7, out: Path | None = None) -> dict:
    """Export the planet as web/world.json: prims, zones and demo dig holes.

    The viewer ray-marches max(planet, -hole_union); holes here are geometry-only demo
    placements (a starter shaft and a plasma cone), so what renders is exactly what
    xdb_excavate.net_field evaluates. Ledger-backed digging goes through excavate().
    """
    import json
    import xdb_world as world
    import xdb_zone as zone_mod
    prims = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,)),
             world.Primitive("cylinder", (3.0, -6.0, 0.0), (1.5, 4.0))]
    asset = world.author_asset("ore_body_a", prims)
    partition = zone_mod.mint_zones(asset, seed=seed)
    holes = [
        {"origin": [0.0, -4.0, 0.0], "axis": [0.0, -1.0, 0.0],
         "bit": {"kind": "cylinder", "radius_m": 0.5, "length_m": 2.0, "tip_radius_m": 0.0}},
        {"origin": [3.0, -6.0, 0.0], "axis": [0.0, -1.0, 0.0],
         "bit": {"kind": "cone", "radius_m": 1.5, "length_m": 6.0, "tip_radius_m": 0.2}},
    ]
    payload = {
        "asset": "ore_body_a", "seed": seed,
        "prims": [{"kind": p.kind, "center": list(p.center), "size": list(p.size)} for p in prims],
        "zones": {"counts": list(partition.counts), "digest": partition.digest()},
        "holes": holes,
    }
    if out is not None:
        out.write_text(json.dumps(payload, indent=2))
    return payload


def prospect(seed: int = 7) -> int:
    """Survey a minted world once per cell and report what the information cost."""
    import hashlib
    import xdb_world as world
    import xdb_zone as zone_mod
    prims = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,)),
             world.Primitive("cylinder", (3.0, -6.0, 0.0), (1.5, 4.0))]
    asset = world.author_asset("ore_body_a", prims)
    zoneset = zone_mod.mint_zones(asset, seed=seed)
    ledger = new_tally()
    ledger.fund("Energy", xdb_grid.grid_account(PIT_SITE.name), 500.0)   # declared opening supply
    state = xdb_compute.SurveyState(
        asset_digest=hashlib.sha256(asset.SerializeToString()).hexdigest(),
        seed=seed, counts=zoneset.counts)
    receipts = xdb_compute.survey_sweep(ledger, state, zoneset, prims,
                                        power_account=xdb_grid.grid_account(PIT_SITE.name))
    grades = [r.grade for r in receipts]
    print(f"surveyed {len(receipts)} cells (seed {seed}): "
          f"mean grade {sum(grades) / len(grades):.3f}, "
          f"energy spent {sum(r.draw_minor for r in receipts) / xdb_mine.MINOR_PER_JOULE:.3f} J")
    print(f"audit: {'clean' if not any(f.severity == 'error' for f in ledger.audit()) else 'ERROR'}")
    return ledger.exit_code()


def live_frame(ledger: Tally, line: str) -> str:
    """One realtime frame: the tick line plus site storage and heat as bars."""
    grid = major_of(ledger, "Energy", xdb_grid.grid_account(PIT_SITE.name))
    heat = major_of(ledger, "Energy", "heat")
    bar = lambda value, cap: "#" * max(0, min(40, int(value / cap * 40)))     # noqa: E731
    return (f"\033[Hxc-deepbarron live -- tick {ledger.tick} (q to quit)\n"
            f"{line}\n"
            f"alpha.grid [{bar(grid, SITE_ALPHA.capacity_j)}] {grid:8.1f} / "
            f"{SITE_ALPHA.capacity_j:g} J\n"
            f"heat      [{bar(heat, 200.0)}] {heat * 1000:9.1f} mJ\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-test", action="store_true", help="run exact-invariant checks")
    sub = parser.add_subparsers(dest="command")

    sim = sub.add_parser("sim", help="advance the world and audit it")
    sim.add_argument("--ticks", type=int, default=24)
    sim.add_argument("--seed", type=int, default=7)
    sim.add_argument("--out", type=Path, default=None, help="write the ledger as a .xcs System")
    sim.add_argument("--campaign", action="store_true",
                     help="opt-in campaign mode: record a terminal verdict in the System")

    live = sub.add_parser("live", help="realtime TUI prototype: one frame per tick")
    live.add_argument("--ticks", type=int, default=24)
    live.add_argument("--seed", type=int, default=7)
    live.add_argument("--interval", type=float, default=0.25, help="seconds between frames")

    render = sub.add_parser("render", help="export web/world.json for the ray-marched viewer")
    render.add_argument("--seed", type=int, default=7)
    render.add_argument("--out", type=Path, default=HERE / "web" / "world.json")

    prospectcmd = sub.add_parser("prospect", help="survey a minted world once per cell")
    prospectcmd.add_argument("--seed", type=int, default=7)

    sub.add_parser("dig", help="run the SDF excavation demo: shaft, tunnel, cone, structure")

    planetcmd = sub.add_parser("planet", help="generate the xc-world-style demo planet package")
    planetcmd.add_argument("--seed", default="deepbarron-demo")
    planetcmd.add_argument("--out", type=Path, default=None)

    planetdata = sub.add_parser("planet-data",
                                help="export the demo planet tree as web/xdb_planet_data.js")
    planetdata.add_argument("--seed", default="deepbarron-demo")
    planetdata.add_argument("--out", type=Path, default=None)

    invention = sub.add_parser("invention", help="export or import a validated recipe as .xcs")
    invention.add_argument("action", choices=("export", "import"))
    invention.add_argument("target", type=Path, help="recipe name (export) or file (import)")
    invention.add_argument("--out", type=Path, default=None)

    show = sub.add_parser("report", help="re-read a saved .xcs and report it")
    show.add_argument("path", type=Path)

    inspectcmd = sub.add_parser("inspect", help="validate a foreign .xcg against what this app can use")
    inspectcmd.add_argument("paths", nargs="+", type=Path)

    worldcmd = sub.add_parser("world", help="author an asset, mint its zones, draw the partition")
    worldcmd.add_argument("--seed", type=int, default=7)
    worldcmd.add_argument("--out", type=Path, default=None, help="also write the asset as .xcg")

    sub.add_parser("sun", help="insolation across one rotation for two sites")

    args = parser.parse_args(argv)
    if args.self_test:
        return _self_test()

    try:
        if args.command == "report":
            print(report(ledger_from_system(read_system(args.path))))
            return 0

        if args.command == "world":
            print(world_view(seed=args.seed))
            if args.out is not None:
                import xdb_world as world
                prims = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,)),
                         world.Primitive("cylinder", (3.0, -6.0, 0.0), (1.5, 4.0))]
                args.out.write_bytes(world.author_asset("ore_body_a", prims).SerializeToString())
                print(f"\nwrote {args.out}")
            return 0

        if args.command == "inspect":
            import xdb_world as world
            worst = 0
            for path in args.paths:
                findings = world.validate_asset(path.read_bytes(), str(path))
                print(f"{path}: {'clean' if not findings else str(len(findings)) + ' finding(s)'}")
                for finding in findings:
                    severity = world.severity_of(finding)
                    print(f"  {finding.split(' ', 1)[0]} [{severity}] "
                          f"{finding.split(': ', 1)[-1]}")
                    worst = max(worst, {"error": 1, "warn": 3}.get(severity, 0))
            return worst

        if args.command == "sun":
            print(sun_view())
            return 0

        if args.command == "sim":
            ledger = new_tally()
            for line in simulate(ledger, args.ticks, args.seed):
                print(line)
            print()
            print(report(ledger))
            verdict = None
            if args.campaign:
                verdict = xdb_campaign.evaluate(ledger)
                xdb_campaign.record_terminal(ledger, verdict)   # before writing: file explains itself
                print(f"\ncampaign: {verdict.status} -- {'; '.join(verdict.reasons)}")
            if args.out is not None:
                write_system(build_system(ledger), args.out)
                print(f"\nwrote {args.out}")
            if verdict is not None and verdict.status == "lost":
                return 3
            return ledger.exit_code()

        if args.command == "live":
            import time
            ledger = new_tally()
            def frame(led, line):
                print(live_frame(led, line), end="", flush=True)
                if sys.stdin.isatty():
                    import select
                    if select.select([sys.stdin], [], [], 0)[0] and sys.stdin.readline().strip() == "q":
                        raise KeyboardInterrupt
            try:
                simulate(ledger, args.ticks, args.seed,
                         on_tick=lambda led, line: (frame(led, line), time.sleep(args.interval)))
            except KeyboardInterrupt:
                print("\nlive: stopped by operator")
            print(report(ledger))
            return ledger.exit_code()

        if args.command == "render":
            render_world(seed=args.seed, out=args.out)
            print(f"wrote {args.out}")
            return 0

        if args.command == "prospect":
            return prospect(seed=args.seed)

        if args.command == "planet-data":
            import xdb_planet
            path = xdb_planet.export_planet_js(args.seed, out_path=args.out)
            print(f"wrote {path}")
            return 0

        if args.command == "planet":
            import xdb_planet
            path, meta = xdb_planet.write_planet_package(
                args.seed, out_dir=args.out or HERE / "planets" / args.seed)
            print(f"wrote {path} ({meta['leaf_count']} leaves, diameter {meta['diameter_m']:g} m)")
            profile = xdb_planet.PlanetProfile()
            for depth in (3.0, 20.0, 60.0, 200.0):
                temp, press, layer = profile.conditions_at(depth)
                print(f"  {depth:6.1f} m: {layer.name:<15} T={temp:7.2f} K  "
                      f"P={press / 1e6:8.3f} MPa  rho={layer.density_kg_m3:.0f} kg/m^3")
            site = xdb_planet.SiteField()
            print(f"  site anchor elevation {float(site.height(0.0, 0.0)):.1f} m above sea level")
            print("  water rule: " + site.can_dig((0.0, -10.0, 0.0))[1])
            return 0

        if args.command == "dig":
            ledger, state, receipts = xdb_excavate.run_demo_digs()
            for receipt in receipts:
                print(f"{receipt.dig.tool:<18} depth {receipt.depth_m:5.1f} m  "
                      f"volume {receipt.volume_m3:7.3f} m^3  mass {receipt.mass_grams / 1000:9.1f} kg  "
                      f"draw {receipt.draw_minor / xdb_mine.MINOR_PER_JOULE:7.3f} J")
            print(f"\nholes in net field: {len(state.holes)}, structures: {len(state.structures)}")
            print(f"shaft mouth (0,-5,0) void? {state.is_void((0.0, -5.0, 0.0))} "
                  f"(structure re-solidified it)")
            print(f"tunnel axis (2,-12,0) void? {state.is_void((2.0, -12.0, 0.0))}")
            findings = ledger.audit()
            print("audit: " + ("clean" if not any(f.severity == "error" for f in findings)
                                  else str(findings)))
            return ledger.exit_code()

        if args.command == "invention":
            by_name = {recipe.name: recipe for recipe in xdb_craft.PROGRESSION}
            if args.action == "export":
                recipe = by_name.get(args.target.as_posix())
                if recipe is None:
                    print(f"error: unknown recipe {args.target}", file=sys.stderr)
                    return 1
                xdb_craft.research_recipe(recipe)
                out = args.out or Path(f"{recipe.name.replace(' ', '_')}.xcs")
                out.write_bytes(xdb_craft.export_invention(recipe))
                print(f"wrote {out}")
                return 0
            recipe, findings = xdb_craft.import_invention(args.target.read_bytes())
            if findings:
                for finding in findings:
                    print(f"  {finding}")
                return 3
            print(f"invention clean: {recipe.name} ({recipe.efficiency_bps / 100:.0f}% efficient)")
            return 0

        parser.print_help()
        return 0
    except TallyError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())