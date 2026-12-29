"""Hauling and structural support (addendum P4): transport between zones, then cave-ins.

Structural repairs need hauling -- a frame has to come apart somewhere accessible -- so mass
transport is modelled the way xdb_grid models energy: a Coupling-style transfer with losses
that land in an account (`haul_losses`), plus a declared energy debit. Both checks happen
before anything moves, so an unaffordable haul moves nothing on either ledger.

Support is a Rule over grid adjacency (z increases downward, as world_view draws it): a
remaining cell is unsupported when the cell below it has been mined or collapsed and it is not
on the bottom layer. Collapse applies as a zone event: mass moves exactly once per cell from
`ground` to `talus`, with an energy debit to heat. A second collapse pass over the same cells
is a no-op, so mined and collapsed mass can never be double-counted.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

from xdb_mine import MINOR_PER_JOULE  # noqa: E402

LOSS_ACCOUNT = "haul_losses"
TALUS_ACCOUNT = "talus"
FILL_ACCOUNT = "fill"
DEFAULT_LINE_EFFICIENCY_BPS = 9_700     # 3% spillage over a short haul, like grid lines
HAUL_JOULES_PER_KG = 2.0                # [J/kg] declared energy cost of moving mass between zones
COLLAPSE_JOULES_PER_CELL = 1.0          # [J/cell] energy debit when a cell caves in
MASS_PER_CELL_GRAMS = 100               # ground mass one zone cell accounts for, grams (minor units)


class HaulError(Exception):
    """A haul, collapse or structural repair the world cannot honour. Nothing has moved."""


@dataclass(frozen=True)
class HaulReceipt:
    requested_minor: int                # grams asked for
    delivered_minor: int                # grams that arrived (requested minus spillage)
    loss_minor: int                     # grams in haul_losses -- exactly the difference
    energy_draw_minor: int              # milli-joules debited from the power account


def _energy_draw(ledger, power_account: str, joules: float) -> None:
    """Debit Energy to heat, all-or-nothing. Caller has already checked affordability."""
    ledger.transfer("Energy", power_account, "heat", math.ceil(joules * MINOR_PER_JOULE))


def haul(ledger, source: str, destination: str, grams_minor: int,
         *, power_account: str = "grid", line_efficiency_bps: int = DEFAULT_LINE_EFFICIENCY_BPS,
         joules_per_kg: float = HAUL_JOULES_PER_KG) -> HaulReceipt:
    """Move mass between zones over a Coupling. Losses are inventory, not absence.

    Both the mass and the energy are checked before either moves: a haul the source cannot
    supply or the grid cannot pay for leaves both ledgers untouched.
    """
    if grams_minor <= 0:
        raise HaulError(f"hauling a non-positive amount: {grams_minor} g")
    if not 0 < line_efficiency_bps <= 10_000:
        raise HaulError(f"line efficiency must be in (0, 10000] bps: {line_efficiency_bps}")
    available = ledger.balance("Mass", source)
    if grams_minor > available:
        raise HaulError(f"{source!r} holds {available} g, asked to haul {grams_minor} g")
    energy_draw = math.ceil(grams_minor / 1000.0 * joules_per_kg * MINOR_PER_JOULE)
    if energy_draw > ledger.balance("Energy", power_account):
        raise HaulError(f"haul needs {energy_draw / MINOR_PER_JOULE:.3f} J; "
                        f"{power_account} holds {ledger.balance('Energy', power_account) / MINOR_PER_JOULE:.3f} J")
    delivered = grams_minor * line_efficiency_bps // 10_000
    loss = grams_minor - delivered
    ledger.transfer("Mass", source, destination, delivered)
    if loss:
        ledger.transfer("Mass", source, LOSS_ACCOUNT, loss)
    _energy_draw(ledger, power_account, energy_draw / MINOR_PER_JOULE)
    return HaulReceipt(requested_minor=grams_minor, delivered_minor=delivered,
                       loss_minor=loss, energy_draw_minor=energy_draw)


def neighbours(index: tuple[int, int, int], counts: tuple[int, int, int]):
    """Six-face adjacency on a zone grid -- the same connectivity ThermalField diffuses over."""
    for axis in range(3):
        for step in (-1, 1):
            neighbour = list(index)
            neighbour[axis] += step
            if 0 <= neighbour[axis] < counts[axis]:
                yield tuple(neighbour)


def flat_index(index: tuple[int, int, int], counts: tuple[int, int, int]) -> int:
    return (index[0] * counts[1] + index[1]) * counts[2] + index[2]


def unsupported_cells(counts: tuple[int, int, int], removed: set[int]) -> list[int]:
    """Cells still standing whose support below is gone. z increases downward.

    A cell is supported by the cell directly beneath it (iz+1); bottom-layer cells rest on
    bedrock and are always supported. `removed` holds flat indices already mined or collapsed.
    Returns flat indices in grid order -- deterministic, so collapse accounting is replayable.
    """
    unsupported = []
    for ix in range(counts[0]):
        for iy in range(counts[1]):
            for iz in range(counts[2] - 1):          # bottom layer rests on bedrock
                flat = flat_index((ix, iy, iz), counts)
                if flat not in removed and flat_index((ix, iy, iz + 1), counts) in removed:
                    unsupported.append(flat)
    return unsupported


@dataclass(frozen=True)
class CollapseReceipt:
    collapsed: tuple[int, ...]          # flat indices that caved in this pass
    mass_minor: int                     # grams moved ground -> talus (exactly once per cell)
    energy_draw_minor: int              # milli-joules debited to heat


def collapse(ledger, counts: tuple[int, int, int], removed: set[int],
             *, power_account: str = "grid", ground_account: str = "ground",
             talus_account: str = TALUS_ACCOUNT,
             mass_per_cell_grams: int = MASS_PER_CELL_GRAMS,
             joules_per_cell: float = COLLAPSE_JOULES_PER_CELL) -> CollapseReceipt:
    """Apply a cave-in as a zone event. `removed` is updated in place with collapsed cells.

    Pre-checks the whole pass before moving anything: if ground or power cannot cover every
    unsupported cell, nothing collapses and `removed` is unchanged (atomic refusal).
    """
    targets = unsupported_cells(counts, removed)
    if not targets:
        return CollapseReceipt(collapsed=(), mass_minor=0, energy_draw_minor=0)
    needed_mass = len(targets) * mass_per_cell_grams
    if needed_mass > ledger.balance("Mass", ground_account):
        raise HaulError(f"collapse needs {needed_mass} g from {ground_account!r}; "
                        f"it holds {ledger.balance('Mass', ground_account)} g")
    energy_draw = math.ceil(len(targets) * joules_per_cell * MINOR_PER_JOULE)
    if energy_draw > ledger.balance("Energy", power_account):
        raise HaulError(f"collapse needs {energy_draw / MINOR_PER_JOULE:.3f} J; "
                        f"{power_account} holds {ledger.balance('Energy', power_account) / MINOR_PER_JOULE:.3f} J")
    ledger.transfer("Mass", ground_account, talus_account, needed_mass)
    _energy_draw(ledger, power_account, energy_draw / MINOR_PER_JOULE)
    removed.update(targets)
    return CollapseReceipt(collapsed=tuple(targets), mass_minor=needed_mass,
                           energy_draw_minor=energy_draw)


def repair_structural(ledger, *, source: str = "store", destination: str = FILL_ACCOUNT,
                      grams_minor: int, power_account: str = "grid",
                      line_efficiency_bps: int = DEFAULT_LINE_EFFICIENCY_BPS) -> HaulReceipt:
    """Structural repair is hauling first: replacement mass must arrive at the site before
    any rebuild can be claimed. Returns the haul receipt; callers rebuild only on success."""
    return haul(ledger, source, destination, grams_minor,
                power_account=power_account, line_efficiency_bps=line_efficiency_bps)


def _self_test() -> int:
    from xdb_tally import Quantity, Tally

    def fresh():
        ledger = Tally()
        ledger.declare(Quantity("Mass", "kg", 1_000),
                       accounts=("store", FILL_ACCOUNT, LOSS_ACCOUNT, "ground", TALUS_ACCOUNT))
        ledger.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE),
                       accounts=("grid", "heat"))
        ledger.fund("Mass", "store", 10.0)
        ledger.fund("Mass", "ground", 5.0)
        ledger.fund("Energy", "grid", 100.0)
        return ledger

    # haul: delivered + losses account for everything sent, energy debited exactly once
    ledger = fresh()
    receipt = haul(ledger, "store", FILL_ACCOUNT, 10_000)
    if receipt.delivered_minor + receipt.loss_minor != 10_000:
        print(f"FAIL haul split does not add back: {receipt}")
        return 1
    if ledger.balance("Mass", LOSS_ACCOUNT) != receipt.loss_minor or \
            ledger.total("Mass") != 15_000 or ledger.total("Energy") != 100_000:
        print("FAIL hauling changed a conserved total")
        return 1
    # unaffordable haul (mass or energy) moves nothing on either ledger
    snapshot = dict(ledger.balances)
    for kwargs in (dict(source="store", destination=FILL_ACCOUNT, grams_minor=10**9),
                   dict(source="store", destination=FILL_ACCOUNT, grams_minor=1_000,
                        power_account="empty")):
        try:
            haul(ledger, **kwargs)
            print(f"FAIL an unaffordable haul was allowed: {kwargs}")
            return 1
        except HaulError:
            pass
    if ledger.balances != snapshot:
        print("FAIL a refused haul still moved value")
        return 1
    # support rule, hand-computed on a 2x2x3 grid: mining the middle layer under one column
    counts = (2, 2, 3)
    removed = {flat_index((0, 0, 1), counts)}          # cell below (0,0,0) is gone
    if unsupported_cells(counts, removed) != [flat_index((0, 0, 0), counts)]:
        print(f"FAIL support rule misjudged: {unsupported_cells(counts, removed)}")
        return 1
    if unsupported_cells(counts, set()):
        print("FAIL an intact grid reported unsupported cells")
        return 1
    # collapse moves mass exactly once per cell; a second pass is a no-op
    ledger = fresh()
    removed = {flat_index((0, 0, 1), counts)}
    first = collapse(ledger, counts, removed)
    if first.collapsed != (flat_index((0, 0, 0), counts),) or \
            ledger.balance("Mass", TALUS_ACCOUNT) != MASS_PER_CELL_GRAMS:
        print(f"FAIL collapse accounting wrong: {first}")
        return 1
    second = collapse(ledger, counts, removed)
    if second.collapsed or ledger.balance("Mass", TALUS_ACCOUNT) != MASS_PER_CELL_GRAMS:
        print("FAIL a second collapse pass double-counted a cell")
        return 1
    if ledger.total("Mass") != 15_000:
        print("FAIL collapse changed total mass -- talus must reconcile with ground debits")
        return 1
    # refused collapse (ground cannot cover the pass) moves nothing and marks nothing
    poor = fresh()
    poor.burn("Mass", "ground", 5.0, "test: ground exhausted")   # drain by spending, not assignment
    removed2 = {flat_index((0, 0, 1), counts)}
    try:
        collapse(poor, counts, removed2)
        print("FAIL a collapse the ground cannot pay for was allowed")
        return 1
    except HaulError:
        pass
    if flat_index((0, 0, 0), counts) in removed2 or poor.balance("Mass", TALUS_ACCOUNT):
        print("FAIL a refused collapse still marked or moved cells")
        return 1
    # structural repair is hauling: no fill arrives without a successful haul
    ledger = fresh()
    receipt = repair_structural(ledger, grams_minor=2_000)
    if ledger.balance("Mass", FILL_ACCOUNT) != receipt.delivered_minor:
        print("FAIL structural repair did not deliver hauled fill")
        return 1
    print("xdb_haul: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
