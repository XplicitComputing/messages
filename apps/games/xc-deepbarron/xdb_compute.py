"""Compute is energy, time and credits -- not a fourth ledger (PLAN §2, addendum P1).

FLOPs are a rate, so they draw on the ledgers that already exist: work in joules is
`flops * e_FLOP`, power bounds how much of it one tick can do, and its credit price is a
declared market constant. Every constant lives in `ComputeConstants` -- data carried in a
System's `physical_constants` as named Vector64 channels -- never baked into code, so two
worlds with different hardware are two `.xcs` files rather than two builds.

Surveying is priced information on top of the same arithmetic: an unsurveyed cell's grade is
*unknown*, not zero. A survey debits Energy exactly like a mini-dig -- cost scales with
`refinement_level(depth)` / `element_count(level)` from xdb_mine, so prospecting deep ground
costs what resolving it costs -- and writes the measured grade into declared field channels.
State is two discrete Vector64 channels following the Zone|Id convention: `Survey|Done`
(0/1 per cell) plus a `Grade` fraction. Unsurveyed grades are stored as 0.0 *with* Done=0;
no NaN sentinel, so consumers never special-case one.
"""
from __future__ import annotations

import hashlib
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

from xdb_mine import MINOR_PER_JOULE, STARTER_DRILL, element_count, refinement_level  # noqa: E402

SURVEY_DONE_KEY = "Survey|Done"
GRADE_KEY = "Grade"


class ComputeError(Exception):
    """A computation or survey the world cannot honour. Nothing has moved when this raises."""


@dataclass(frozen=True)
class ComputeConstants:
    """Declared conversions, in SI. All values are data; see constants_record()."""

    e_flop_j: float = 1.0e-9                 # [J/FLOP] energy per floating-point operation
    tick_seconds: float = 60.0               # [s] simulated seconds per ledger tick
    price_credit_per_joule: float = 0.01     # [Credit/J] market price of work
    survey_joules_per_element: float = 2.5e-5  # [J/element] a survey resolves like a mini-dig
    flops_per_element: int = 1024            # [FLOP/element] reported equivalent work per element

    def __post_init__(self) -> None:
        if self.e_flop_j <= 0 or self.tick_seconds <= 0 or self.price_credit_per_joule < 0:
            raise ComputeError("compute constants must be positive (price may be zero)")
        if self.survey_joules_per_element <= 0 or self.flops_per_element <= 0:
            raise ComputeError("survey constants must be positive")


DEFAULT_CONSTANTS = ComputeConstants()


def work_joules(flops: int, constants: ComputeConstants = DEFAULT_CONSTANTS) -> float:
    """Energy a computation needs, in joules [J]: Work = FLOPs x e_FLOP."""
    if flops < 0:
        raise ComputeError(f"flop count cannot be negative: {flops}")
    return flops * constants.e_flop_j


def power_watts(work_j: float, duration_s: float) -> float:
    """Throughput bound [W]: Power = Work / Time. A machine cannot draw more than its rating."""
    if duration_s <= 0 or work_j < 0:
        raise ComputeError(f"power needs non-negative work and positive time: {work_j} J, {duration_s} s")
    return work_j / duration_s


def flops_per_tick(power_w: float, constants: ComputeConstants = DEFAULT_CONSTANTS) -> int:
    """Whole FLOPs one tick at a given power rating can perform."""
    if power_w < 0:
        raise ComputeError(f"power cannot be negative: {power_w} W")
    return int(power_w * constants.tick_seconds / constants.e_flop_j)


def credit_cost(work_j: float, constants: ComputeConstants = DEFAULT_CONSTANTS) -> float:
    """Market price of work in credits [Credit]: Price x Work."""
    if work_j < 0:
        raise ComputeError(f"work cannot be negative: {work_j} J")
    return work_j * constants.price_credit_per_joule


def credit_minor(work_j: float, constants: ComputeConstants = DEFAULT_CONSTANTS) -> int:
    """Credit cost in integer minor units (cents), rounded up: a partial cent is still owed."""
    return math.ceil(credit_cost(work_j, constants) * 100)


@dataclass(frozen=True)
class ComputeReceipt:
    flops: int
    work_joules: float          # [J] useful work requested
    draw_minor: int             # milli-joules taken from the power account
    delivered_minor: int        # milli-joules that became work
    waste_minor: int            # milli-joules that became heat -- exactly the difference
    duration_s: float           # [s] time the work occupies
    charged: bool = True


def run_work(ledger, *, flops: int, power_account: str = "grid",
             work_account: str = "plant", heat_account: str = "heat",
             efficiency_bps: int = 10_000, max_power_w: float | None = None,
             duration_s: float | None = None,
             constants: ComputeConstants = DEFAULT_CONSTANTS) -> ComputeReceipt:
    """Perform FLOPs against the ledger. Atomic: an unaffordable or over-rated job moves nothing.

    Energy leaves `power_account` through convert(), so useful work and waste heat are one split
    -- the same unification mining uses between equipment efficiency and heat.
    """
    if not 0 < efficiency_bps <= 10_000:
        raise ComputeError(f"efficiency must be in (0, 10000] bps: {efficiency_bps}")
    duration = constants.tick_seconds if duration_s is None else duration_s
    work = work_joules(flops, constants)
    if max_power_w is not None and power_watts(work, duration) > max_power_w:
        raise ComputeError(f"{flops} FLOPs in {duration:g} s needs "
                           f"{power_watts(work, duration):.3f} W; rating is {max_power_w:g} W")
    draw_minor = math.ceil(work * MINOR_PER_JOULE / (efficiency_bps / 10_000.0))
    available = ledger.balance("Energy", power_account)
    if draw_minor > available:
        raise ComputeError(f"compute needs {draw_minor / MINOR_PER_JOULE:.3f} J; "
                           f"{power_account} holds {available / MINOR_PER_JOULE:.3f} J")
    ledger.convert("Energy", power_account, work_account, heat_account,
                   efficiency_bps, minor_amount=draw_minor)
    delivered = draw_minor * efficiency_bps // 10_000
    return ComputeReceipt(flops=flops, work_joules=work, draw_minor=draw_minor,
                          delivered_minor=delivered, waste_minor=draw_minor - delivered,
                          duration_s=duration)


def constants_record(constants: ComputeConstants = DEFAULT_CONSTANTS):
    """The declared constants as Vector64 channels for System.physical_constants.

    Each channel is a scalar (components=1, size_hint [1, 1]) with units declared; the entry
    point appends these after the quantity vectors. Changing a constant here changes outcomes
    everywhere -- that is the test this module's self-check proves.
    """
    import vector_pb2

    channels = (
        ("e_FLOP", constants.e_flop_j, "kg m^2/s^2", "energy per floating-point operation [J/FLOP]"),
        ("tick_seconds", constants.tick_seconds, "s", "simulated seconds per ledger tick"),
        ("price_credit_per_joule", constants.price_credit_per_joule, "kg^-1 m^-2 s^2",
         "market price of work [Credit/J], inverse-energy dimension"),
        ("survey_joules_per_element", constants.survey_joules_per_element, "kg m^2/s^2",
         "energy to resolve one element during a survey [J/element]"),
    )
    vectors = []
    for name, value, units, comment in channels:
        vector = vector_pb2.Vector64()
        vector.name, vector.units, vector.components = name, units, 1
        vector.comment = comment
        vector.values.extend([float(value)])
        vector.size_hint.extend([1, 1])
        vectors.append(vector)
    return vectors


# -- surveying: priced information over a minted zone partition --------------------------- #

def true_grade(asset_digest: str, seed: int, cell_index: int) -> float:
    """The grade a survey would measure, in [0.05, 0.95] as a dimensionless fraction.

    Hashed explicitly from (asset digest, seed, cell) -- never via hash() or set order -- so the
    same world measures the same grades under any PYTHONHASHSEED, like zone minting.
    """
    if cell_index < 0:
        raise ComputeError(f"cell index cannot be negative: {cell_index}")
    digest = hashlib.sha256(f"{asset_digest}|{seed}|{cell_index}".encode()).digest()
    return 0.05 + 0.90 * (int.from_bytes(digest[:8], "big") / float(1 << 64))


@dataclass
class SurveyState:
    """Survey knowledge for one (asset digest, seed) world. Grades are unknown until measured."""

    asset_digest: str
    seed: int
    counts: tuple[int, int, int]
    done: list[int] = field(default_factory=list)          # 1 surveyed, 0 unknown
    grades: list[float | None] = field(default_factory=list)

    def __post_init__(self) -> None:
        n = int(self.counts[0] * self.counts[1] * self.counts[2])
        if not self.done:
            self.done = [0] * n
        if not self.grades:
            self.grades = [None] * n
        if len(self.done) != n or len(self.grades) != n:
            raise ComputeError(f"survey state holds {len(self.done)} cells, grid implies {n}")

    def is_done(self, cell_index: int) -> bool:
        return bool(self.done[cell_index])

    def grade_of(self, cell_index: int) -> float | None:
        """Measured grade, or None when the cell has not been surveyed. Unknown is not zero."""
        return self.grades[cell_index] if self.is_done(cell_index) else None

    def fields(self):
        """The two declared field channels: Survey|Done (0/1) and Grade (0.0 while unsurveyed)."""
        import vector_pb2
        done = vector_pb2.Vector64()
        done.name, done.units, done.components = SURVEY_DONE_KEY, "[ ]", 1
        done.comment = (f"grid {'x'.join(map(str, self.counts))}, x-major, seed {self.seed}; "
                        f"1 surveyed, 0 unknown; indexed by grid cell")
        done.values.extend(float(v) for v in self.done)
        done.size_hint.extend([len(self.done), 1])
        grade = vector_pb2.Vector64()
        grade.name, grade.units, grade.components = GRADE_KEY, "[ ]", 1
        grade.comment = ("measured ore grade as a fraction; 0.0 means unsurveyed -- consult "
                         f"{SURVEY_DONE_KEY} before reading it")
        grade.values.extend(float(g) if g is not None else 0.0 for g in self.grades)
        grade.size_hint.extend([len(self.grades), 1])
        return done, grade

    def digest(self) -> str:
        parts = [f"{self.asset_digest}|{self.seed}"]
        parts += [f"{d}:{g}" for d, g in zip(self.done, self.grades)]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()


@dataclass(frozen=True)
class SurveyReceipt:
    cell_index: int
    depth_m: float              # [m] face depth the survey resolved
    level: int                  # refinement level from xdb_mine arithmetic
    elements: int               # 8^level cells implied by h-refinement
    draw_minor: int             # milli-joules debited (0 when already surveyed)
    grade: float                # measured fraction, in [0.05, 0.95]
    charged: bool = True        # False on a repeat survey of the same cell


def survey_cost(depth_m: float, equipment=STARTER_DRILL,
                constants: ComputeConstants = DEFAULT_CONSTANTS) -> tuple[int, int, int]:
    """(level, elements, draw_minor) for one survey at a depth -- mini-dig pricing."""
    level = refinement_level(depth_m)
    elements = element_count(level)
    draw = math.ceil(elements * constants.survey_joules_per_element * MINOR_PER_JOULE
                     / (equipment.efficiency_bps / 10_000.0))
    return level, elements, draw


def survey_cell(ledger, state: SurveyState, cell_index: int, depth_m: float,
                *, power_account: str = "grid", work_account: str = "plant",
                heat_account: str = "heat", equipment=STARTER_DRILL,
                constants: ComputeConstants = DEFAULT_CONSTANTS) -> SurveyReceipt:
    """Survey one cell once. A repeat survey is free and moves nothing -- the invariant is
    exactly one debit per (asset digest, seed, cell). Unaffordable surveys move nothing."""
    if state.is_done(cell_index):
        return SurveyReceipt(cell_index=cell_index, depth_m=float(depth_m),
                             level=refinement_level(depth_m), elements=element_count(refinement_level(depth_m)),
                             draw_minor=0, grade=float(state.grades[cell_index]), charged=False)
    level, elements, draw = survey_cost(depth_m, equipment, constants)
    available = ledger.balance("Energy", power_account)
    if draw > available:
        raise ComputeError(f"survey needs {draw / MINOR_PER_JOULE:.3f} J at {depth_m:g} m; "
                           f"{power_account} holds {available / MINOR_PER_JOULE:.3f} J")
    ledger.convert("Energy", power_account, work_account, heat_account,
                   equipment.efficiency_bps, minor_amount=draw)
    grade = true_grade(state.asset_digest, state.seed, cell_index)
    state.done[cell_index] = 1
    state.grades[cell_index] = grade
    return SurveyReceipt(cell_index=cell_index, depth_m=float(depth_m), level=level,
                         elements=elements, draw_minor=draw, grade=grade)


def cell_depth_m(zone_set, prims, cell_index: int) -> float:
    """Depth below the SDF surface at a zone cell's centre [m]; 0.0 outside the asset."""
    import numpy as np
    import xdb_world as world
    record = zone_set.records[cell_index]
    centre = np.array([(lo + hi) / 2.0 for lo, hi in zip(record.cell_min, record.cell_max)])
    return max(0.0, -float(world.asset_sdf(centre.reshape(1, 3), prims)[0]))


def survey_sweep(ledger, state: SurveyState, zone_set, prims, **kwargs) -> list[SurveyReceipt]:
    """Survey every unsurveyed cell in grid order. Ground mass is untouched by surveying."""
    receipts = []
    for index in range(len(state.done)):
        if not state.is_done(index):
            receipts.append(survey_cell(ledger, state, index,
                                        cell_depth_m(zone_set, prims, index), **kwargs))
    return receipts


def _self_test() -> int:
    from xdb_tally import Quantity, Tally

    # closed forms: Work = FLOPs x e_FLOP, Power = Work / Time, price is declared data
    if work_joules(1_000_000) != 1_000_000 * DEFAULT_CONSTANTS.e_flop_j:
        print("FAIL work_joules does not follow flops x e_FLOP")
        return 1
    if power_watts(120.0, 60.0) != 2.0 or flops_per_tick(2.0) != int(2.0 * 60.0 / DEFAULT_CONSTANTS.e_flop_j):
        print("FAIL power/flops-per-tick do not follow Work/Time")
        return 1
    if credit_cost(100.0) != 100.0 * DEFAULT_CONSTANTS.price_credit_per_joule:
        print("FAIL credit price is not the declared constant")
        return 1
    # changing a declared constant changes outcomes -- no constant lives in code
    hotter = ComputeConstants(e_flop_j=2.0e-9)
    if work_joules(10, hotter) != 2 * work_joules(10):
        print("FAIL doubling e_FLOP did not double the work")
        return 1
    vectors = constants_record()
    if [v.name for v in vectors] != ["e_FLOP", "tick_seconds", "price_credit_per_joule",
                                     "survey_joules_per_element"]:
        print(f"FAIL constants record channels drifted: {[v.name for v in vectors]}")
        return 1
    if any(list(v.size_hint) != [1, 1] or not v.units for v in vectors):
        print("FAIL a constant channel is undeclared")
        return 1

    ledger = Tally()
    ledger.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE),
                   accounts=("grid", "plant", "heat"))
    ledger.declare(Quantity("Mass", "kg", 1_000), accounts=("ground", "store"))
    ledger.fund("Energy", "grid", 50.0)
    ledger.fund("Mass", "ground", 10.0)
    before = (ledger.total("Energy"), ledger.total("Mass"))
    receipt = run_work(ledger, flops=1_000_000, efficiency_bps=5_000)
    if receipt.delivered_minor + receipt.waste_minor != receipt.draw_minor:
        print("FAIL compute split does not add back to the draw")
        return 1
    if (ledger.total("Energy"), ledger.total("Mass")) != before:
        print("FAIL compute changed a conserved total")
        return 1
    # unaffordable and over-rated work move nothing
    snapshot = dict(ledger.balances)
    for kwargs in (dict(flops=10**12), dict(flops=1_000_000, max_power_w=1e-9)):
        try:
            run_work(ledger, **kwargs)
            print(f"FAIL an impossible job was accepted: {kwargs}")
            return 1
        except ComputeError:
            pass
    if ledger.balances != snapshot:
        print("FAIL a refused computation still moved value")
        return 1

    # survey: cost rises with refinement level, exactly one debit per cell, ground untouched
    state = SurveyState(asset_digest="abc123", seed=7, counts=(2, 2, 2))
    if state.grade_of(0) is not None:
        print("FAIL an unsurveyed grade read as a number instead of unknown")
        return 1
    shallow = survey_cell(ledger, state, 0, depth_m=1.0)
    deep = survey_cell(ledger, state, 1, depth_m=16.0)
    if not (deep.draw_minor > shallow.draw_minor and deep.level > shallow.level):
        print(f"FAIL survey cost does not follow refinement: {shallow} vs {deep}")
        return 1
    energy_after = ledger.balance("Energy", "grid")
    repeat = survey_cell(ledger, state, 0, depth_m=1.0)
    if repeat.charged or repeat.draw_minor != 0 or ledger.balance("Energy", "grid") != energy_after:
        print("FAIL a repeat survey was charged again")
        return 1
    if ledger.total("Mass") != before[1]:
        print("FAIL surveying moved ground mass")
        return 1
    done_vec, grade_vec = state.fields()
    if list(done_vec.values)[:2] != [1.0, 1.0] or len(grade_vec.values) != 8:
        print("FAIL survey field channels do not describe the grid")
        return 1
    import xdb_units as units
    for vector in (done_vec, grade_vec):
        bad = [f for f in units.check_vector(vector.name, vector.units)
               if not f.startswith("D401")]
        if bad:
            print(f"FAIL survey channel {vector.name} does not conform: {bad}")
            return 1
    # a full sweep charges each remaining cell once and the audit stays clean
    import xdb_world as world
    import xdb_zone as zone_mod
    prims = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,))]
    asset = world.author_asset("probe", prims)
    zoneset = zone_mod.mint_zones(asset, seed=7)
    fresh = SurveyState(asset_digest="deadbeef", seed=7, counts=zoneset.counts)
    ledger.fund("Energy", "grid", 500.0)
    mass_before = ledger.total("Mass")
    swept = survey_sweep(ledger, fresh, zoneset, prims, power_account="grid")
    if len(swept) != int(zoneset.assignment.size) or not all(fresh.is_done(i) for i in range(len(fresh.done))):
        print("FAIL sweep did not survey every cell exactly once")
        return 1
    if ledger.total("Mass") != mass_before:
        print("FAIL a survey sweep moved ground mass")
        return 1
    if any(f.severity == "error" for f in ledger.audit()):
        print(f"FAIL audit unhappy after a full survey sweep: {ledger.audit()}")
        return 1
    # grades are hash-derived, so they must not depend on PYTHONHASHSEED
    import os, subprocess
    probe = ("import sys; sys.path.insert(0, '.'); import xdb_compute as c;"
             "print(c.true_grade('deadbeef', 7, 3))")
    grades = set()
    for hash_seed in ("0", "12345"):
        result = subprocess.run([sys.executable, "-c", probe], cwd=str(HERE),
                                capture_output=True, text=True,
                                env=dict(os.environ, PYTHONHASHSEED=hash_seed))
        if result.returncode != 0:
            print(f"FAIL grade hash-seed probe: {result.stderr.strip()}")
            return 1
        grades.add(result.stdout.strip())
    if len(grades) != 1:
        print(f"FAIL grades depend on PYTHONHASHSEED: {grades}")
        return 1
    print("xdb_compute: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
