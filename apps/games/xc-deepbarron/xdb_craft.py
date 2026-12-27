"""Queued fabrication: materials committed up front, work drawn per tick, intermediates on the path.

A job is not a purchase. Submitting one moves material and credits out of the player's accounts into
accounts that belong to the work in progress, then draws energy from the grid tick by tick until the
recipe finishes. Three consequences fall out of doing it that way:

  * **Nothing is in flight unaccounted for.** Committed mass sits in a fabrication account, so a job
    that stalls halfway still balances: the material is somewhere, owned by nobody useful.
  * **Progress costs power, continuously.** A stalled fab draws nothing and finishes nothing; when the
    grid recovers it resumes. Over-expansion therefore limits itself through brownouts rather than
    through a rule someone wrote to stop it.
  * **Intermediates are real goods.** A recipe is a chain of stages moving mass between accounts --
    ore to alloy, alloy to frame, frame plus power to machine -- so "on the path to the completed asset"
    is literally visible in the ledger instead of hidden inside a progress bar.

Cancellation returns committed material exactly; it is a transfer back, not a refund from nowhere. The
finished machine increments a `Count` ledger and holds its own mass in an equipment account, so objects
are conserved alongside matter.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from xdb_mine import MINOR_PER_JOULE, MineError            # noqa: E402  energy scale is shared on purpose
from xdb_tally import Quantity, TallyError                 # noqa: E402

COUNT_KEY = "Count"                                        # dimensionless object ledger, already in the registry
MASS_ACCOUNTS = ("ground", "store", "product", "slag", "market", "player",
                 "fab_escrow", "fab_alloy", "fab_frame", "equipment")
CREDIT_ACCOUNTS = ("bank", "player", "market", "escrow")
ENERGY_ACCOUNTS = ("ambient", "grid", "plant", "heat")


class CraftError(Exception):
    """A job the world cannot honour."""


@dataclass(frozen=True)
class Stage:
    """One step of a recipe: mass out of escrow, useful mass into an intermediate account, power running.

    Stages draw from fabrication escrow in order rather than naming their own source, so a job's material
    is committed once and cannot be double-counted between stages. yield_bps is the same basis-point
    efficiency mining uses: a forge losing 15% of its charge to slag does arithmetic identical to a drill
    losing energy to heat, and both land the remainder in an account instead of deleting it.
    """

    name: str
    target: str                       # Mass account receiving this stage's useful share
    input_kg: float                   # mass consumed per job, kilograms
    yield_bps: int
    energy_j_per_tick: float          # grid draw while this stage runs
    ticks: int                        # how many ticks the stage takes

    def __post_init__(self) -> None:
        if not 0 < self.yield_bps <= 10_000:
            raise CraftError(f"{self.name}: yield must be in (0, 10000] bps")
        if self.ticks <= 0 or self.input_kg <= 0:
            raise CraftError(f"{self.name}: ticks and input must be positive")


@dataclass(frozen=True)
class Recipe:
    """A finished machine: an ordered chain of stages plus the service fee paid up front."""

    name: str
    efficiency_bps: int               # what the machine is worth once built
    credits: float                    # paid to the market at submission, in whole credits
    stages: tuple[Stage, ...]

    @property
    def total_ticks(self) -> int:
        return sum(stage.ticks for stage in self.stages)


DRILL_T1 = Recipe(
    name="hydraulic drill",
    efficiency_bps=7_000,
    credits=40.0,
    stages=(
        Stage("smelt alloy", target="fab_alloy", input_kg=1.2, yield_bps=8_500,
              energy_j_per_tick=6.0, ticks=3),
        Stage("mill frame", target="fab_frame", input_kg=0.9, yield_bps=9_000,
              energy_j_per_tick=9.0, ticks=4),
    ),
)


# Progression ladder: each recipe yields a machine whose efficiency the mine then uses. A tuple rather
# than a dict keeps "what can I afford next" an ordered lookup instead of a search over every recipe.
PROGRESSION = (DRILL_T1,)


@dataclass
class Job:
    """One fabrication in flight: what it is, how far along, and who paid."""

    sequence: int
    recipe: Recipe
    owner: str = "player"
    stage_index: int = 0
    tick_in_stage: int = 0
    committed_kg: float = 0.0         # mass moved out of the player's accounts, for cancellation
    done: bool = False
    completed_at_tick: int | None = None   # when it finished, so a caller can notice the transition


def ensure_accounts(ledger) -> None:
    """Declare the quantities and accounts fabrication needs; idempotent."""
    ledger.declare(Quantity("Mass", "kg", 1_000), accounts=MASS_ACCOUNTS)
    ledger.declare(Quantity("Credit", "[ ]", 100), accounts=CREDIT_ACCOUNTS)
    ledger.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE), accounts=ENERGY_ACCOUNTS)
    ledger.declare(Quantity(COUNT_KEY, "[ ]", 1), accounts=("equipment",))


def submit(ledger, recipe: Recipe, owner: str = "player",
           material_source: str = "store") -> Job:
    """Commit a job's material and fee. Returns the queued job; raises if the player cannot pay.

    Every stage's input goes into fabrication escrow at once, so the whole recipe is paid for up front and
    cancellation can return whatever has not been consumed yet. The fee goes to the market as a service
    payment rather than vanishing; neither transfer changes the world's totals.
    """
    ensure_accounts(ledger)
    needed_kg = sum(stage.input_kg for stage in recipe.stages)
    mass_minor = ledger.quantities["Mass"].to_minor(needed_kg)
    credit_minor = ledger.quantities["Credit"].to_minor(recipe.credits)

    if ledger.balance("Mass", material_source) < mass_minor:
        raise CraftError(f"{recipe.name} needs {needed_kg:g} kg; "
                         f"{material_source} holds "
                         f"{ledger.quantities['Mass'].major(ledger.balance('Mass', material_source)):g} kg")
    if ledger.balance("Credit", owner) < credit_minor:
        raise CraftError(f"{recipe.name} costs {recipe.credits:g} credits; "
                         f"{owner} holds "
                         f"{ledger.quantities['Credit'].major(ledger.balance('Credit', owner)):g}")

    ledger.transfer("Mass", material_source, "fab_escrow", mass_minor)
    ledger.transfer("Credit", owner, "market", credit_minor)

    job = Job(sequence=ledger.tick * 1_000 + len(ledger.events) + _queue_offset(ledger),
              recipe=recipe, owner=owner, committed_kg=needed_kg)
    _QUEUE.append(job)
    return job


_QUEUE: list[Job] = []


def _queue_offset(ledger) -> int:
    """Keep submission order canonical without a global counter that could drift between runs."""
    return sum(1 for job in _QUEUE if not job.done)


def pending() -> list[Job]:
    """Jobs still in flight, in submission order."""
    return [job for job in _QUEUE if not job.done]


def all_jobs() -> list[Job]:
    """Every job ever submitted in this process.

    The queue is module-level rather than hanging off a Tally: one world per process is the normal case,
    and a caller that runs several worlds must clear between them or jobs will be attributed to the wrong
    ledger. Documented here because "shared mutable state" is exactly the kind of thing that bites later.
    """
    return list(_QUEUE)


def completed_on(ledger, tick: int) -> list[Job]:
    """Jobs that finished on a given tick -- how a caller notices an upgrade happened."""
    return [job for job in _QUEUE if job.done and job.completed_at_tick == tick]


def step(ledger, advance_clock: bool = True, power_account: str = "grid",
         work_account: str = "plant", heat_account: str = "heat") -> str:
    """Advance every queued job by one tick, in submission order. Returns what happened.

    A job whose stage cannot pay for its power stalls where it is: material stays committed, progress is
    kept, and the next tick tries again. Nothing is lost to a brownout.

    advance_clock=False leaves ledger.tick alone, for callers that own the world's clock -- two modules
    incrementing the same counter would make every job run at double speed without any of them noticing.

    Power accounts are parameters because a planet has many grids: with the defaults pointing at an account
    that does not exist in a per-site world, every stage would stall forever and look merely slow.
    """
    ensure_accounts(ledger)
    notes: list[str] = []
    for job in pending():
        stage = job.recipe.stages[job.stage_index]
        draw_minor = ledger.quantities["Energy"].to_minor(stage.energy_j_per_tick)
        if ledger.balance("Energy", power_account) < draw_minor:
            notes.append(f"job {job.sequence} stalled at {stage.name}: {power_account} cannot pay "
                         f"{ledger.quantities['Energy'].major(draw_minor):g} J")
            continue

        # power in, useful work and heat out -- the same split mining uses
        ledger.convert("Energy", power_account, work_account, heat_account, 10_000,
                       minor_amount=draw_minor)

        if job.tick_in_stage == 0:
            # charge the stage out of escrow: the useful share lands in this stage's intermediate
            # account and the remainder goes to slag rather than disappearing
            available = ledger.balance("Mass", "fab_escrow")
            wanted = ledger.quantities["Mass"].to_minor(stage.input_kg)
            if available < wanted:
                raise CraftError(f"job {job.sequence}: escrow holds less than the stage needs")
            delivered = wanted * stage.yield_bps // 10_000
            ledger.transfer("Mass", "fab_escrow", stage.target, delivered)
            if wanted - delivered:
                ledger.transfer("Mass", "fab_escrow", "slag", wanted - delivered)

        job.tick_in_stage += 1
        if job.tick_in_stage >= stage.ticks:
            job.stage_index += 1
            job.tick_in_stage = 0
            notes.append(f"job {job.sequence} finished stage {stage.name}")
            if job.stage_index >= len(job.recipe.stages):
                _complete(ledger, job)
    if advance_clock:
        ledger.tick += 1
    return "; ".join(notes) if notes else "idle"


def _complete(ledger, job: Job) -> None:
    """Hand the finished machine to its owner and close the job.

    The frame's mass does not vanish into an abstraction: it moves to an equipment account and a Count is
    incremented, so both matter and objects remain auditable after completion.
    """
    recipe = job.recipe
    last = recipe.stages[-1].target
    held = ledger.balance("Mass", last)
    if held:
        ledger.transfer("Mass", last, "equipment", held)
    # a machine is new matter-objects entering the world, so it is declared like any other supply event;
    # bumping the balance directly would leave the audit reporting mass from nowhere
    ledger.mint(COUNT_KEY, "equipment", 1.0,
                f"fabricated {recipe.name} (job {job.sequence})")
    job.done = True
    job.completed_at_tick = ledger.tick


def cancel(ledger, job: Job) -> None:
    """Abandon a job and return whatever material is still in escrow.

    Material already turned into an intermediate or slag stays where the process left it -- the work
    happened. Escrow goes back to the owner exactly, because a cancellation is a transfer, not a refund
    conjured from nowhere.
    """
    ensure_accounts(ledger)
    escrow = ledger.balance("Mass", "fab_escrow")
    if escrow:
        ledger.transfer("Mass", "fab_escrow", job.owner, escrow)
    job.done = True


def _load_entry_point():
    """Load the hyphenated entry point, which no import statement can name.

    Registered in sys.modules before execution: dataclasses resolve their module through it, so a loader
    that skips registration breaks any decorated class the target file happens to define.
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location("xdb_deepbarron", HERE / "xc-deepbarron.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["xdb_deepbarron"] = module
    spec.loader.exec_module(module)
    return module


def _self_test() -> int:
    new_tally = _load_entry_point().new_tally              # reuse the world's opening balances

    ledger = new_tally()
    ensure_accounts(ledger)
    # a fresh world has mined nothing and its grid is empty, so fund both declared supplies before
    # baselining the books; without power on the grid every stage would stall and prove nothing
    ledger.fund("Mass", "store", 5.0)
    ledger.fund("Energy", "grid", 200.0)
    totals_before = {key: ledger.total(key) for key in ("Mass", "Credit", "Energy")}

    job = submit(ledger, DRILL_T1)
    if ledger.total("Mass") != totals_before["Mass"]:
        print("FAIL submitting a job changed the world's mass")
        return 1
    if ledger.balance("Credit", "market") != ledger.quantities["Credit"].to_minor(5_000.0) + \
            ledger.quantities["Credit"].to_minor(DRILL_T1.credits):
        print("FAIL the service fee did not reach the market")
        return 1
    if ledger.balance(COUNT_KEY, "equipment") != 0:
        print("FAIL a machine existed before it was built")
        return 1

    # run to completion: intermediates must appear in their own accounts on the way
    seen_intermediate = False
    for _ in range(DRILL_T1.total_ticks + 2):
        step(ledger)
        if ledger.balance("Mass", "fab_alloy") > 0 or ledger.balance("Mass", "fab_frame") > 0:
            seen_intermediate = True
    if not seen_intermediate:
        print("FAIL no intermediate material was ever visible in the ledger")
        return 1
    if not job.done:
        print(f"FAIL the job never completed: stage {job.stage_index}")
        return 1
    if ledger.balance(COUNT_KEY, "equipment") != 1:
        print("FAIL completion did not produce exactly one machine")
        return 1
    if ledger.balance("Mass", "equipment") <= 0:
        print("FAIL the finished machine holds no mass")
        return 1

    for key in ("Mass", "Credit", "Energy"):
        if ledger.total(key) != totals_before[key]:
            print(f"FAIL {key} total drifted across fabrication: "
                  f"{ledger.total(key)} vs {totals_before[key]}")
            return 1
    findings = ledger.audit()
    if any(f.severity == "error" for f in findings):
        print(f"FAIL fabrication left the books unbalanced: {findings}")
        return 1

    # a brownout must stall, not destroy. The grid is drained by spending it, not by zeroing the field:
    # assigning a balance would delete energy from the books and the audit would rightly object.
    second = submit(ledger, DRILL_T1)
    held_on_grid = ledger.balance("Energy", "grid")
    if held_on_grid:
        ledger.convert("Energy", "grid", "plant", "heat", 10_000, minor_amount=held_on_grid)
    before_stall = {key: (ledger.total(key), ledger.balance("Mass", "store"))
                    for key in ("Mass", "Credit")}
    note = step(ledger)
    if "stalled" not in note:
        print(f"FAIL an unpowered job did not report a stall: {note!r}")
        return 1
    after_stall = {key: (ledger.total(key), ledger.balance("Mass", "store"))
                   for key in ("Mass", "Credit")}
    if before_stall != after_stall:
        print(f"FAIL a stalled job moved value: {before_stall} -> {after_stall}")
        return 1
    if second.done:
        print("FAIL a stalled job was marked complete")
        return 1

    # cancellation returns committed material exactly; slag already made stays slag
    ledger.fund("Energy", "grid", 50.0)
    player_before = ledger.balance("Mass", "player")
    cancel(ledger, second)
    if not second.done:
        print("FAIL cancellation did not close the job")
        return 1
    if ledger.total("Mass") != totals_before["Mass"]:
        print("FAIL cancellation changed total mass")
        return 1
    if ledger.balance("Mass", "player") <= player_before:
        print("FAIL cancellation returned nothing to the owner")
        return 1
    if any(f.severity == "error" for f in ledger.audit()):
        print(f"FAIL cancellation left the books unbalanced: {ledger.audit()}")
        return 1

    # an unaffordable job must be refused without touching anything
    broke = new_tally()
    ensure_accounts(broke)
    broke.balances[("Credit", "player")] = 0
    try:
        submit(broke, DRILL_T1)
        print("FAIL a job was accepted with no credits")
        return 1
    except CraftError:
        pass

    for name, target, input_kg, yield_bps in (("no yield", "fab_alloy", 1.0, 0),
                                              ("negative charge", "fab_alloy", -1.0, 9_000)):
        try:
            Stage(name, target=target, input_kg=input_kg, yield_bps=yield_bps,
                  energy_j_per_tick=5.0, ticks=2)          # construction validates
            print(f"FAIL stage {name} with impossible parameters was accepted")
            return 1
        except CraftError:
            pass

    _QUEUE.clear()
    print("xdb_craft: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())