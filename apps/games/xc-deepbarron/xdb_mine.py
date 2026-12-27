"""Mining cost: depth sets the price of work, equipment sets how much of it lands.

Depth is expensive because resolving a boundary at depth needs finer elements, and element count grows
with refinement level -- so the scarcity curve comes from `TreeControl.max_depth` arithmetic rather than
from a difficulty table someone tuned by feel. Equipment then acts on the *conversion*: a better tool
draws less energy for the same ore, which in ledger terms is simply a higher efficiency in basis points.
That unification is deliberate -- it means "buy a better drill" and "waste less heat" are one number,
not two that can drift apart.

    refinement_level(depth)  octree levels needed to resolve the face at that depth
    element_count(level)     cells implied by h-refinement in three dimensions (8 per level)
    work_joules(...)         declared energy per element, so cost is linear in elements
    mine(...)                debits Energy from the grid, credits useful work and waste heat,
                             and moves ore mass out of the ground -- all through the Tally

Nothing here creates value: the ledger's totals are untouched apart from declared events, and a tool
cannot draw more than the grid holds.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MINOR_PER_JOULE = 1_000            # the Energy quantity counts milli-joules; CLI passes its own scale
REFERENCE_SPACING_M = 1.0          # depth at which refinement level 0 still resolves the face
WORK_JOULES_PER_ELEMENT = 2.5e-4   # declared: energy to resolve one element at that level
ELEMENTS_PER_LEVEL = 8             # h-refinement in three dimensions multiplies cells by 2^3


class MineError(Exception):
    """A mining operation the world cannot honour."""


@dataclass(frozen=True)
class Equipment:
    """A tool or machine: how much of the energy it draws becomes work.

    efficiency_bps is basis points, so the split stays in integers. Tier exists because progression has
    to be legible to a player; efficiency is what the arithmetic actually uses.
    """

    name: str
    tier: int
    efficiency_bps: int

    def __post_init__(self) -> None:
        if not 0 < self.efficiency_bps <= 10_000:
            raise MineError(f"{self.name}: efficiency must be in (0, 10000] bps")
        if self.tier < 0:
            raise MineError(f"{self.name}: tier cannot be negative")

    @property
    def fraction(self) -> float:
        return self.efficiency_bps / 10_000.0


STARTER_DRILL = Equipment("starter drill", tier=0, efficiency_bps=4_500)
HYDRAULIC_DRILL = Equipment("hydraulic drill", tier=1, efficiency_bps=7_000)
PLASMA_EXTRACTOR = Equipment("plasma extractor", tier=2, efficiency_bps=9_200)


@dataclass(frozen=True)
class MiningCost:
    """What one operation will cost before any of it is spent."""

    depth_m: float
    level: int
    elements: int
    work_joules: float
    draw_minor: int                 # energy taken from the grid, in minor units
    delivered_minor: int            # what actually becomes work
    waste_minor: int                # what becomes heat -- exactly the difference


def refinement_level(depth_m: float, reference_spacing_m: float = REFERENCE_SPACING_M) -> int:
    """Octree levels needed to resolve a face at this depth.

    Each level halves the spacing, so depth and level are related logarithmically -- which is why cost
    climbs steeply with depth without any hand-tuned curve.
    """
    if depth_m < 0:
        raise MineError(f"depth cannot be negative: {depth_m}")
    ratio = max(depth_m, reference_spacing_m) / reference_spacing_m
    return int(math.ceil(math.log2(ratio)))


def element_count(level: int) -> int:
    """Cells implied by refining `level` times in three dimensions."""
    if level < 0:
        raise MineError(f"refinement level cannot be negative: {level}")
    return ELEMENTS_PER_LEVEL ** level


def mining_cost(depth_m: float, equipment: Equipment,
                work_joules_per_element: float = WORK_JOULES_PER_ELEMENT) -> MiningCost:
    """Price one operation at a depth with a given tool, before spending anything."""
    level = refinement_level(depth_m)
    elements = element_count(level)
    work = elements * work_joules_per_element
    draw_minor = _ceil_div(work * MINOR_PER_JOULE, equipment.efficiency_bps / 10_000.0)
    delivered = draw_minor * equipment.efficiency_bps // 10_000
    return MiningCost(depth_m=float(depth_m), level=level, elements=elements,
                      work_joules=work, draw_minor=draw_minor,
                      delivered_minor=delivered, waste_minor=draw_minor - delivered)


def _ceil_div(numerator: float, denominator: float) -> int:
    """Integer division rounding up: a partial unit of energy still has to be paid for."""
    if denominator <= 0:
        raise MineError("division by a non-positive efficiency")
    return int(math.ceil(numerator / denominator))


def mine(ledger, depth_m: float, ore_grams: int, equipment: Equipment,
         power_account: str = "grid", work_account: str = "plant",
         heat_account: str = "heat", ground_account: str = "ground",
         store_account: str = "store") -> MiningCost:
    """Perform one operation against the ledger and report what it cost.

    Energy leaves a site's power account through convert(), so the useful share lands in `work` and the
    remainder in `heat`; ore mass moves out of `ground`. If the site cannot pay, nothing moves -- an
    operation either happens completely or not at all, which keeps a failed dig from leaving half its
    energy behind.

    Accounts are parameters rather than constants because power is per-site: one planet has many grids,
    and a drill must draw from the one it stands on. The defaults preserve single-grid behaviour.
    """
    if ore_grams <= 0:
        raise MineError("mining a non-positive quantity of ore is not mining")
    # the ledger's Energy scale must be the one this module prices in; a mismatch would silently
    # misprice every dig by orders of magnitude rather than fail loudly
    scale = ledger.quantities["Energy"].minor_per_major
    if scale != MINOR_PER_JOULE:
        raise MineError(f"ledger counts Energy in 1/{scale} J but mining prices in 1/{MINOR_PER_JOULE} J")
    cost = mining_cost(depth_m, equipment)
    available = ledger.balance("Energy", power_account)
    if cost.draw_minor > available:
        raise MineError(
            f"{equipment.name} needs {cost.draw_minor / MINOR_PER_JOULE:.3f} J at {depth_m:g} m; "
            f"{power_account} holds {available / MINOR_PER_JOULE:.3f} J")

    ledger.convert("Energy", power_account, work_account, heat_account,
                   equipment.efficiency_bps, minor_amount=cost.draw_minor)

    # ore arrives in grams while the Mass quantity is declared in kilograms, so the conversion goes
    # through the scale the ledger itself declares (1000 g per kg) rather than assuming one
    mass_scale = ledger.quantities["Mass"].minor_per_major
    wanted = int(round(ore_grams / 1000.0 * mass_scale))
    moved = min(wanted, ledger.balance("Mass", ground_account))
    if moved:
        ledger.transfer("Mass", ground_account, store_account, moved)
    return cost


def _self_test() -> int:
    # Cost is a step function of depth: it never falls as you go down, and it rises exactly when the
    # face needs another refinement level. Asserting strict increase everywhere would be asserting that
    # quantisation does not exist.
    previous_level, previous_cost = -1, -1
    for depth in (0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 64.0):
        cost = mining_cost(depth, STARTER_DRILL)
        if cost.draw_minor < previous_cost:
            print(f"FAIL cost fell with depth at {depth} m")
            return 1
        if cost.level > previous_level and cost.draw_minor <= previous_cost:
            print(f"FAIL reaching level {cost.level} at {depth} m did not raise the cost")
            return 1
        previous_level, previous_cost = cost.level, cost.draw_minor
    if refinement_level(0.5) != 0 or refinement_level(8.0) != 3:
        print("FAIL refinement level does not follow halving spacing")
        return 1
    if element_count(3) != ELEMENTS_PER_LEVEL ** 3:
        print("FAIL element count is not 8^level")
        return 1

    # a better tool must draw less for the same face, and never more than it delivers
    cheap = mining_cost(16.0, STARTER_DRILL)
    dear = mining_cost(16.0, PLASMA_EXTRACTOR)
    if not dear.draw_minor < cheap.draw_minor:
        print(f"FAIL better equipment did not reduce the draw: {dear.draw_minor} vs {cheap.draw_minor}")
        return 1
    for cost in (cheap, dear):
        if cost.delivered_minor + cost.waste_minor != cost.draw_minor:
            print("FAIL useful and waste shares do not add back to the draw")
            return 1
        if cost.delivered_minor > _ceil_div(cost.work_joules * MINOR_PER_JOULE, 1.0):
            print(f"FAIL delivered more work than was asked for: {cost}")
            return 1

    # against a real ledger: conservation holds, heat is exactly the shortfall, ore really moved
    from xdb_tally import Quantity, Tally

    ledger = Tally()
    ledger.declare(Quantity("Mass", "kg", 1_000), accounts=("ground", "store"))
    ledger.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE),
                   accounts=("grid", "plant", "heat"))
    ledger.fund("Mass", "ground", 10.0)
    ledger.fund("Energy", "grid", 50.0)
    mass_before, energy_before = ledger.total("Mass"), ledger.total("Energy")

    cost = mine(ledger, depth_m=8.0, ore_grams=500, equipment=STARTER_DRILL)
    if ledger.total("Mass") != mass_before or ledger.total("Energy") != energy_before:
        print("FAIL mining changed a conserved total")
        return 1
    if ledger.balance("Energy", "heat") != cost.waste_minor:
        print(f"FAIL heat is {ledger.balance('Energy', 'heat')}, want {cost.waste_minor}")
        return 1
    # the Mass minor unit is the gram, so 500 g of ore must arrive as 500 minor units
    if ledger.balance("Mass", "store") != 500:
        print(f"FAIL ore did not move in full: {ledger.balance('Mass', 'store')}")
        return 1
    if ledger.balance("Energy", "grid") + cost.draw_minor > energy_before:
        print("FAIL the grid was overdrawn")
        return 1

    # an operation the grid cannot pay for must leave everything untouched, not half-done
    before = (ledger.total("Mass"), ledger.total("Energy"), ledger.balance("Mass", "store"))
    try:
        mine(ledger, depth_m=256.0, ore_grams=1_000, equipment=STARTER_DRILL)
        print("FAIL an unaffordable dig was allowed")
        return 1
    except MineError:
        pass
    after = (ledger.total("Mass"), ledger.total("Energy"), ledger.balance("Mass", "store"))
    if before != after:
        print(f"FAIL a refused dig still moved value: {before} -> {after}")
        return 1

    # equipment efficiency is the conversion efficiency, so a better tool also makes less heat
    hot = mining_cost(8.0, STARTER_DRILL)
    cool = mining_cost(8.0, PLASMA_EXTRACTOR)
    if not (cool.waste_minor < hot.waste_minor and cool.draw_minor < hot.draw_minor):
        print("FAIL better equipment did not reduce both draw and waste")
        return 1

    for name, tier, bps in (("broken", 0, 0), ("overpriced", 1, 12_000)):
        try:
            Equipment(name, tier=tier, efficiency_bps=bps)   # construction validates
            print(f"FAIL {name} with an impossible efficiency was accepted")
            return 1
        except MineError:
            pass
    try:
        refinement_level(-5.0)
        print("FAIL a negative depth was accepted")
        return 1
    except MineError:
        pass

    print("xdb_mine: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())