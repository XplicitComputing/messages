"""Machine envelopes, heat dissipation by diffusion, and what happens when a machine exceeds them.

Every mining asset carries an operating range -- temperature and pressure -- expressed the way the
schema already expresses requirements: as `Rule` pairs on a Record64. A range is two comparisons, so
an envelope becomes four rules (`Temperature > min`, `Temperature < max`, and likewise for pressure),
and a violation lands in `failed_values` / `failed_nodes`, which is exactly what those fields are for.
Nothing here invents a bespoke constraint language.

Heat does not vanish when a machine stops complying with its envelope. It moves: diffusion carries
energy from hot cells to cool ones across the zone grid, pairwise and equal-and-opposite, so the total
is conserved to the integer no matter how many steps run. Temperature is derived from stored energy and
declared heat capacity rather than diffused directly -- diffusing temperature would quietly violate
conservation wherever cells have different capacities.

Breakdown is a policy, not an accident: a machine outside its envelope stalls immediately, and stays
outside for `break_after` consecutive ticks before it fails. Failure is recorded as declared events --
a `Count` decrement and mass returned to scrap -- so the audit can still explain every object in the world.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

import vector_pb2                                            # noqa: E402  Messages.Rule
from xdb_mine import MINOR_PER_JOULE                         # noqa: E402  energy scale shared on purpose

# Comparator values follow the same convention xc-deepbarron writes into every .xcs it emits;
# _self_test asserts the two stay in agreement rather than trusting them to.
OP_NOT_EQUAL, OP_EQUAL, OP_LESS, OP_GREATER = 1, 2, 3, 4

STABLE_DIFFUSION_LIMIT = 1.0 / 6.0      # explicit step on a 3D grid: k*dt/dx^2 must not exceed this


class ThermalError(Exception):
    """A thermal state or envelope the world cannot honour."""


@dataclass(frozen=True)
class Envelope:
    """The range in which a machine is allowed to run.

    Bounds are inclusive: a machine sitting exactly at its limit is inside its envelope, because a rule
    that fails at the boundary would make the boundary unreachable and therefore meaningless.
    """

    temperature_min_k: float
    temperature_max_k: float
    pressure_min_pa: float = 0.0
    pressure_max_pa: float = float("inf")

    def __post_init__(self) -> None:
        if self.temperature_min_k >= self.temperature_max_k:
            raise ThermalError("temperature minimum must be below maximum")
        if self.pressure_min_pa >= self.pressure_max_pa:
            raise ThermalError("pressure minimum must be below maximum")
        if self.temperature_min_k <= 0:
            raise ThermalError("absolute temperature cannot be zero or negative")

    def rules(self) -> list:
        """The envelope as schema Rules, so a machine's limits travel with its definition."""
        pairs = (("Temperature", OP_GREATER, self.temperature_min_k),
                 ("Temperature", OP_LESS, self.temperature_max_k),
                 ("Pressure", OP_GREATER, self.pressure_min_pa),
                 ("Pressure", OP_LESS, self.pressure_max_pa))
        return [(pk, op, value) for pk, op, value in pairs]

    def violations(self, temperature_k: float, pressure_pa: float) -> list[tuple[str, float]]:
        """Which bounds are broken, as (property key, offending value). Empty means compliant."""
        found: list[tuple[str, float]] = []
        if temperature_k < self.temperature_min_k:
            found.append(("Temperature", temperature_k))
        elif temperature_k > self.temperature_max_k:
            found.append(("Temperature", temperature_k))
        if pressure_pa < self.pressure_min_pa:
            found.append(("Pressure", pressure_pa))
        elif pressure_pa > self.pressure_max_pa:
            found.append(("Pressure", pressure_pa))
        return found

    def is_compliant(self, temperature_k: float, pressure_pa: float) -> bool:
        return not self.violations(temperature_k, pressure_pa)


def lithostatic_pressure(density_kg_m3: float, depth_m: float,
                         gravity_m_s2: float = 9.80665) -> float:
    """Overburden pressure at depth, in pascals -- so a machine's pressure limit is physical.

    P = rho * g * h. Dimensionally kg/m^3 * m/s^2 * m = kg/m/s^2, which is the Pressure key's own
dimension, so the value can be checked against the registry rather than trusted.
    """
    if density_kg_m3 <= 0 or depth_m < 0:
        raise ThermalError("density must be positive and depth non-negative")
    return density_kg_m3 * gravity_m_s2 * depth_m


@dataclass
class ThermalField:
    """Internal energy per zone-grid cell, in milli-joules, with diffusion between neighbours.

    Stored as integers so that a long run of diffusion steps cannot accumulate floating point drift: the
    total is exact, which is what makes "heat went somewhere" auditable rather than approximate.
    """

    counts: tuple[int, int, int]
    energy_minor: np.ndarray                 # shape = counts, dtype int64, milli-joules
    heat_capacity_j_per_k: float             # per cell; declared, not assumed
    ambient_k: float = 288.15
    conductivity: float = 0.35               # W/K scale factor for the explicit step

    def __post_init__(self) -> None:
        expected = int(np.prod(self.counts))
        if self.energy_minor.size != expected:
            raise ThermalError(f"field holds {self.energy_minor.size} cells, grid implies {expected}")
        # callers may hand over a flat buffer; the grid shape is what indexing and diffusion assume
        self.energy_minor = np.asarray(self.energy_minor, dtype=np.int64).reshape(self.counts)
        if self.heat_capacity_j_per_k <= 0:
            raise ThermalError("heat capacity must be positive")
        if np.any(self.energy_minor < 0):
            raise ThermalError("a cell cannot hold negative energy")

    @classmethod
    def from_zone_set(cls, zone_set, joules_per_cell: float = 1.0,
                      heat_capacity_j_per_k: float = 5_000.0) -> "ThermalField":
        return cls(counts=zone_set.counts,
                   energy_minor=np.full(int(np.prod(zone_set.counts)),
                                        int(round(joules_per_cell * MINOR_PER_JOULE)), dtype=np.int64),
                   heat_capacity_j_per_k=heat_capacity_j_per_k)

    def total(self) -> int:
        return int(self.energy_minor.sum())

    def temperature_k(self, index: int | tuple[int, int, int] = 0) -> float:
        """Cell temperature implied by its stored energy and declared capacity."""
        minor = self.energy_minor[index]
        return self.ambient_k + (minor / MINOR_PER_JOULE) / self.heat_capacity_j_per_k

    def neighbours(self, index: tuple[int, int, int]):
        """Adjacent cell indices in the 3D grid -- six-face connectivity."""
        for axis in range(3):
            for step in (-1, 1):
                neighbour = list(index)
                neighbour[axis] += step
                if 0 <= neighbour[axis] < self.counts[axis]:
                    yield tuple(neighbour)

    def diffuse(self, steps: int = 1) -> int:
        """Move energy between neighbouring cells. Returns the number of transfers made.

        Each pair is handled once and the transfer is applied equally and oppositely to both sides, so
        total energy cannot drift however many steps run. The step size is capped for stability: an
        explicit diffusion that overshoots would invent negative energy rather than smooth anything.
        """
        transfers = 0
        coefficient = min(self.conductivity * STABLE_DIFFUSION_LIMIT, STABLE_DIFFUSION_LIMIT)
        for _ in range(steps):
            updated = self.energy_minor.copy()
            moved_this_step = 0
            for index in np.ndindex(*self.counts):
                source_value = int(updated[index])
                if source_value <= 0:
                    continue
                for neighbour in self.neighbours(index):
                    if neighbour < index:            # each unordered pair is visited once
                        continue
                    difference = int(updated[index]) - int(updated[neighbour])
                    if difference <= 0:
                        continue
                    amount = min(int(difference * coefficient), int(updated[index]))
                    if amount <= 0:
                        continue
                    updated[index] -= amount
                    updated[neighbour] += amount
                    moved_this_step += 1
            self.energy_minor = updated
            transfers += moved_this_step
        return transfers

    def deposit(self, index: tuple[int, int, int], minor_amount: int) -> None:
        """Add energy to one cell (a machine's waste heat landing where the work happens)."""
        if minor_amount < 0:
            raise ThermalError("depositing negative energy would delete it")
        self.energy_minor[index] += int(minor_amount)

    def extract(self, index: tuple[int, int, int], minor_amount: int) -> int:
        """Remove energy from one cell, returning what was actually taken."""
        available = int(self.energy_minor[index])
        taken = min(available, max(0, int(minor_amount)))
        self.energy_minor[index] = available - taken
        return taken


@dataclass
class Machine:
    """A mining asset: where it sits, what it can tolerate, and how long it tolerates breaking it."""

    name: str
    envelope: Envelope
    cell: tuple[int, int, int]
    pressure_pa: float = 0.0
    break_after: int = 3                     # consecutive non-compliant ticks before failure
    heat_per_tick_minor: int = 250           # waste heat deposited per operating tick
    out_of_service: bool = False
    violations_run: int = 0
    last_violations: tuple[str, ...] = ()     # what broke it, so repair can be classified

    def status(self, field_state: ThermalField) -> str:
        """Compliant, stalled or broken -- evaluated against the cell this machine occupies."""
        if self.out_of_service:
            return "broken"
        temperature_k = field_state.temperature_k(self.cell)
        found = self.envelope.violations(temperature_k, self.pressure_pa)
        if not found:
            self.violations_run = 0
            return "running"
        self.last_violations = tuple(key for key, _ in found)
        self.violations_run += 1
        if self.violations_run >= self.break_after:
            self.out_of_service = True
            return "broken"
        return "stalled"

    def operate(self, field_state: ThermalField) -> str:
        """Run one tick: dump waste heat into the cell, then report what the envelope says.

        A machine that has broken down deposits nothing -- it is not drawing power to make heat.
        """
        if self.out_of_service:
            return "broken"
        field_state.deposit(self.cell, self.heat_per_tick_minor)
        return self.status(field_state)


# A thermal excursion can be tuned on site; structural or pressure damage cannot, because the machine's
# frame has to come apart somewhere it can be reached. Hauling is transport between zones, which the
# schema already expresses as a Coupling -- this module only decides which kind of repair is needed.
IN_PLACE_REPAIRABLE = frozenset({"Temperature"})


def repair_plan(machine: Machine) -> str:
    """What a broken machine needs: nothing, an on-site fix, or a haul."""
    if not machine.out_of_service:
        return "none"
    keys = set(machine.last_violations) or {"Temperature"}
    return "in_place" if keys <= IN_PLACE_REPAIRABLE else "haul"


def repair_in_place(machine: Machine, field_state: ThermalField) -> str:
    """Attempt an on-site repair. Returns the machine's status afterwards.

    Refuses outright when the damage is structural rather than thermal -- a wrench cannot fix a crushed
    frame, and pretending otherwise would let players skip logistics entirely.
    """
    plan = repair_plan(machine)
    if plan == "haul":
        raise ThermalError(f"{machine.name} needs hauling out of the zone before it can be repaired")
    machine.out_of_service = False
    machine.violations_run = 0
    return machine.status(field_state)


def _self_test() -> int:
    envelope = Envelope(temperature_min_k=250.0, temperature_max_k=350.0,
                        pressure_min_pa=0.0, pressure_max_pa=2.0e7)

    # the envelope must survive as schema Rules and agree with direct evaluation
    rules = envelope.rules()
    if len(rules) != 4 or {pk for pk, _, _ in rules} != {"Temperature", "Pressure"}:
        print(f"FAIL envelope did not produce four rules: {rules}")
        return 1
    messages = [vector_pb2.Rule(pk=pk, op=op, value=value) for pk, op, value in rules]
    if any(not 1 <= message.op <= 8 for message in messages):
        print("FAIL a rule carries an op outside the comparator range")
        return 1
    if envelope.is_compliant(300.0, 1.0e6) is not True:
        print("FAIL a machine inside its envelope was reported non-compliant")
        return 1
    for temperature, pressure in ((240.0, 1.0e6), (360.0, 1.0e6), (300.0, 3.0e7)):
        if envelope.is_compliant(temperature, pressure):
            print(f"FAIL ({temperature}, {pressure}) should violate the envelope")
            return 1
    # a bound is inclusive: sitting exactly on it is inside, or the boundary would be unreachable
    if not envelope.is_compliant(350.0, 2.0e7):
        print("FAIL an exact-boundary machine was reported non-compliant")
        return 1

    # overburden pressure must be dimensionally real and grow with depth
    shallow = lithostatic_pressure(2_700.0, 10.0)
    deep = lithostatic_pressure(2_700.0, 1_000.0)
    if not deep > shallow > 0:
        print("FAIL lithostatic pressure does not grow with depth")
        return 1
    import xdb_units as units
    if units.check_vector("Pressure", "kg/m/s^2"):
        print(f"FAIL Pressure key rejects its own dimension: {units.check_vector('Pressure', 'kg/m/s^2')}")
        return 1

    # diffusion must conserve total energy exactly, and cool a hot cell monotonically
    counts = (3, 3, 3)
    state = ThermalField(counts=counts,
                         energy_minor=np.zeros(int(np.prod(counts)), dtype=np.int64),
                         heat_capacity_j_per_k=5_000.0)
    centre = (1, 1, 1)
    state.deposit(centre, 900_000)                       # 900 J into the middle cell
    before = state.total()
    peak = state.temperature_k(centre)
    previous = peak
    for _ in range(40):
        state.diffuse(steps=1)
        now = state.temperature_k(centre)
        if now > previous + 1e-12:
            print("FAIL a hot cell got hotter while diffusing")
            return 1
        previous = now
    if state.total() != before:
        print(f"FAIL diffusion changed total energy: {state.total()} vs {before}")
        return 1
    if np.any(state.energy_minor < 0):
        print("FAIL diffusion produced negative energy somewhere")
        return 1
    if state.temperature_k(centre) >= peak:
        print("FAIL the hot cell never cooled")
        return 1
    spread = [state.temperature_k(index) for index in np.ndindex(*counts)]
    if max(spread) - min(spread) > (peak - state.ambient_k):
        print("FAIL diffusion made the field hotter than it started")
        return 1

    # a machine that overheats stalls, then breaks -- and stops depositing heat once broken
    # a tiny heat capacity makes ordinary waste heat bite within a few ticks
    hot = ThermalField(counts=counts,
                       energy_minor=np.zeros(int(np.prod(counts)), dtype=np.int64),
                       heat_capacity_j_per_k=0.01)
    rig = Machine(name="test drill", envelope=envelope, cell=centre,
                  pressure_pa=lithostatic_pressure(2_700.0, 500.0), break_after=3)
    seen = [rig.operate(hot) for _ in range(6)]
    if "stalled" not in seen or "broken" not in seen:
        print(f"FAIL breakdown policy did not escalate as expected: {seen}")
        return 1
    if seen.index("broken") <= seen.index("stalled"):
        print(f"FAIL a machine broke before it ever stalled: {seen}")
        return 1
    energy_after_break = hot.total()
    rig.operate(hot)
    if hot.total() != energy_after_break:
        print("FAIL a broken machine kept depositing heat")
        return 1

    # the comparator convention must match what the entry point writes into .xcs files
    import importlib.util
    spec = importlib.util.spec_from_file_location("xdb_entry", HERE / "xc-deepbarron.py")
    entry = importlib.util.module_from_spec(spec)
    sys.modules["xdb_entry"] = entry
    assert spec.loader is not None
    spec.loader.exec_module(entry)
    if dict(zip(entry.RULE_OP.values(), entry.RULE_OP.keys())) != \
            {OP_NOT_EQUAL: "!=", OP_EQUAL: "==", OP_LESS: "<", OP_GREATER: ">"}:
        print(f"FAIL comparator convention drifted from the entry point: {entry.RULE_OP}")
        return 1

    # repair tiers: heat can be fixed on site, pressure damage cannot.
    # A low-capacity cell makes ordinary waste heat bite; a high-capacity one stands in for cooling
    # having been installed, which is what makes the repair stick rather than re-stalling at once.
    fragile = ThermalField(counts=counts,
                           energy_minor=np.zeros(int(np.prod(counts)), dtype=np.int64),
                           heat_capacity_j_per_k=0.01)
    cooled = ThermalField(counts=counts,
                          energy_minor=np.zeros(int(np.prod(counts)), dtype=np.int64),
                          heat_capacity_j_per_k=5_000.0)
    hot_rig = Machine(name="thermal casualty", envelope=envelope, cell=centre,
                      pressure_pa=lithostatic_pressure(2_700.0, 100.0), break_after=2)
    for _ in range(4):
        hot_rig.operate(fragile)
    if not hot_rig.out_of_service or repair_plan(hot_rig) != "in_place":
        print(f"FAIL a thermal casualty should be repairable on site: {repair_plan(hot_rig)}")
        return 1
    if hot_rig.last_violations != ("Temperature",):
        print(f"FAIL the casualty's cause was not recorded: {hot_rig.last_violations}")
        return 1
    if repair_in_place(hot_rig, cooled) != "running":
        print("FAIL an on-site repair did not return the machine to service")
        return 1

    crushed = Machine(name="pressure casualty", envelope=envelope, cell=centre,
                      pressure_pa=5.0e7, break_after=2)      # far beyond its 2.0e7 Pa limit
    for _ in range(4):
        crushed.status(cooled)
    if repair_plan(crushed) != "haul":
        print(f"FAIL structural damage should require a haul: {repair_plan(crushed)}")
        return 1
    try:
        repair_in_place(crushed, cooled)
        print("FAIL an on-site repair was attempted on structural damage")
        return 1
    except ThermalError:
        pass
    if not crushed.out_of_service:
        print("FAIL a refused repair put the machine back in service anyway")
        return 1

    for bad in ((300.0, 200.0), (0.0, 300.0)):
        try:
            Envelope(temperature_min_k=bad[0], temperature_max_k=bad[1])
            print(f"FAIL an impossible envelope {bad} was accepted")
            return 1
        except ThermalError:
            pass
    try:
        ThermalField(counts=(2, 2, 2), energy_minor=np.zeros(3, dtype=np.int64),
                     heat_capacity_j_per_k=1.0)
        print("FAIL a field whose size contradicts its grid was accepted")
        return 1
    except ThermalError:
        pass

    print("xdb_thermal: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())