"""Per-site power: sunlight harvested where it lands, stored locally, traded over Couplings.

Each site owns its own Energy account and its own storage ceiling. There is no planet-wide grid to draw
on for free -- interconnection happens through `Coupling`, which is the schema's own idea of a link
between two regions of two systems, so transmission between sites is modelled as what it physically is:
a transfer with losses, where the losses land in an account rather than evaporating.

Sunlight is the only external input to the world, so generation is credited as **declared supply events**
("insolation at site X on tick N") and the audit can always explain why total energy grew. Energy that
arrives when the batteries are full is curtailed: it never enters the ledger, so nothing has to be
un-accounted for, and the amount is reported rather than hidden.

Storage is not a second account beside the grid -- it is the same account under a ceiling. Splitting one
battery into two pockets would add bookkeeping without adding physics, and the headroom is what players
actually care about.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

from xdb_mine import MINOR_PER_JOULE                          # noqa: E402  one energy scale app-wide
from xdb_solar import (Planet, Site, generation_joules,        # noqa: E402
                       insolation_field)
from xdb_tally import Quantity                                # noqa: E402

LOSS_ACCOUNT = "grid_losses"                            # where transmission heat goes; conserved, not lost
DEFAULT_LINE_EFFICIENCY_BPS = 9_700                     # 3% line loss over a short haul


class GridError(Exception):
    """A power operation the world cannot honour."""


def grid_account(site: str) -> str:
    return f"{site}.grid"


@dataclass(frozen=True)
class SitePower:
    """One site's generating capacity, storage ceiling and place on the planet.

    Capacity is declared in joules rather than assumed from panel count: a player upgrades storage or
    arrays independently, and both numbers belong to the equipment, not to this module.
    """

    name: str
    site: Site
    panel_area_m2: float
    efficiency: float
    capacity_j: float

    def __post_init__(self) -> None:
        if self.panel_area_m2 <= 0 or not 0.0 < self.efficiency <= 1.0:
            raise GridError(f"{self.name}: panel area must be positive and efficiency in (0, 1]")
        if self.capacity_j <= 0:
            raise GridError(f"{self.name}: storage capacity must be positive")

    @property
    def capacity_minor(self) -> int:
        return int(round(self.capacity_j * MINOR_PER_JOULE))


def declare_site(ledger, power: SitePower) -> None:
    """Register a site's account and the shared losses account; idempotent."""
    ledger.declare(Quantity("Energy", "kg m^2/s^2", MINOR_PER_JOULE),
                   accounts=(grid_account(power.name), LOSS_ACCOUNT))


def harvest(ledger, power: SitePower, planet: Planet, tick: int,
            transmittance: float | None = None) -> tuple[int, int]:
    """Credit this site's panels for one tick. Returns (credited, curtailed) in minor units.

    Curtailed energy is reported rather than silently dropped into the books: it never entered the world,
    so crediting it would invent supply and discarding it quietly would hide a real constraint on how
    much array a site can usefully carry. `transmittance` defaults to clear sky; weather chains pass
    cloud cover through here.
    """
    declare_site(ledger, power)
    account = grid_account(power.name)
    field = insolation_field(planet, power.site, tick, cells=1, transmittance=transmittance)
    generated = generation_joules(field, power.panel_area_m2, power.efficiency)

    headroom = max(0, power.capacity_minor - ledger.balance("Energy", account))
    credited = min(generated, headroom)
    if credited:
        # an external flux entering the world is a declared supply event, like any other
        ledger.mint("Energy", account, credited / MINOR_PER_JOULE,
                    f"insolation at {power.name} on tick {tick}")
    return credited, generated - credited


def draw(ledger, power: SitePower, minor_amount: int) -> int:
    """Take energy from a site's own account for work; raises if it cannot pay.

    All-or-nothing, matching mining and fabrication: a partial draw would leave an operation half-funded
    with no way to say which part of it actually happened.
    """
    declare_site(ledger, power)
    available = ledger.balance("Energy", grid_account(power.name))
    if minor_amount > available:
        raise GridError(f"{power.name} cannot supply {minor_amount / MINOR_PER_JOULE:g} J; "
                        f"it holds {available / MINOR_PER_JOULE:g} J")
    return ledger.transfer("Energy", grid_account(power.name), "plant", minor_amount)


def transmit(ledger, source: SitePower, destination: SitePower,
             minor_amount: int, line_efficiency_bps: int = DEFAULT_LINE_EFFICIENCY_BPS) -> int:
    """Move energy between sites over a Coupling. Returns what arrived.

    Line losses are real and land in `grid_losses`: resistive heating in the conductors. Routing them to
    an account instead of dropping them is what keeps total energy exact across an interconnected world,
    and it makes long hauls visibly expensive rather than free infrastructure.
    """
    declare_site(ledger, source)
    declare_site(ledger, destination)
    if not 0 < line_efficiency_bps <= 10_000:
        raise GridError(f"line efficiency must be in (0, 10000] bps: {line_efficiency_bps}")

    source_account = grid_account(source.name)
    available = ledger.balance("Energy", source_account)
    if minor_amount > available:
        raise GridError(f"{source.name} cannot send {minor_amount / MINOR_PER_JOULE:g} J; "
                        f"it holds {available / MINOR_PER_JOULE:g} J")

    delivered = minor_amount * line_efficiency_bps // 10_000
    loss = minor_amount - delivered
    # both shares leave the sending site: what arrives lands in the destination's own account, and the
    # rest is resistive heating in the conductors rather than energy that quietly ceased to exist
    ledger.transfer("Energy", source_account, grid_account(destination.name), delivered)
    if loss:
        ledger.transfer("Energy", source_account, LOSS_ACCOUNT, loss)
    return delivered


def headroom(ledger, power: SitePower) -> int:
    """How much more this site could store right now."""
    declare_site(ledger, power)
    return max(0, power.capacity_minor - ledger.balance("Energy", grid_account(power.name)))


def _self_test() -> int:
    from xdb_tally import Quantity, Tally

    planet = Planet(tilt_deg=0.0)
    noon_site = SitePower(name="alpha", site=Site("equatorial mine", 0.0, 0.0),
                          panel_area_m2=50.0, efficiency=0.2, capacity_j=1_000.0)
    far_site = SitePower(name="beta", site=Site("polar mine", 89.0, 180.0),
                         panel_area_m2=50.0, efficiency=0.2, capacity_j=1_000.0)

    ledger = Tally()
    for power in (noon_site, far_site):
        declare_site(ledger, power)
    before = ledger.total("Energy")

    # noon generates and the event explains it; midnight generates nothing at all
    credited, curtailed = harvest(ledger, noon_site, planet, tick=0)
    if credited <= 0:
        print(f"FAIL panels generated nothing at noon: {credited}")
        return 1
    if ledger.total("Energy") != before + credited:
        print("FAIL generation did not land in the books exactly")
        return 1
    findings = ledger.audit()
    if any(f.severity == "error" for f in findings):
        print(f"FAIL declared insolation left the audit unhappy: {findings}")
        return 1

    night_credit, _ = harvest(ledger, noon_site, planet, tick=planet.rotation_ticks // 2)
    if night_credit != 0:
        print(f"FAIL power was generated on the night side: {night_credit}")
        return 1

    # a polar site at zero obliquity sees grazing light only -- geography has to matter
    polar = harvest(ledger, far_site, planet, tick=0)[0]
    if polar >= credited:
        print(f"FAIL the polar site out-generated the equatorial one: {polar} vs {credited}")
        return 1

    # storage ceiling: surplus is curtailed and reported, never silently invented
    small = SitePower(name="gamma", site=Site("small mine", 0.0, 0.0), panel_area_m2=500.0,
                      efficiency=0.2, capacity_j=1.0)
    declare_site(ledger, small)
    credited_small, curtailed_small = harvest(ledger, small, planet, tick=0)
    if ledger.balance("Energy", grid_account("gamma")) > small.capacity_minor:
        print("FAIL storage exceeded its declared ceiling")
        return 1
    if not (curtailed_small > 0 and credited_small == small.capacity_minor):
        print(f"FAIL surplus was not curtailed as expected: {credited_small}, {curtailed_small}")
        return 1

    # transmission conserves exactly, and losses are visible inventory rather than arithmetic dust
    total_before = ledger.total("Energy")
    delivered = transmit(ledger, noon_site, far_site, 500_000)          # 500 J over the line
    if ledger.total("Energy") != total_before:
        print(f"FAIL transmission changed total energy: {ledger.total('Energy')} vs {total_before}")
        return 1
    if delivered + ledger.balance("Energy", LOSS_ACCOUNT) < 500_000:
        print("FAIL delivered plus losses do not account for what was sent")
        return 1
    if ledger.balance("Energy", grid_account("beta")) <= 0:
        print("FAIL the receiving site got nothing")
        return 1

    # sites are independent: drawing from one must not touch another
    beta_before = ledger.balance("Energy", grid_account("beta"))
    draw(ledger, noon_site, 1_000)
    if ledger.balance("Energy", grid_account("beta")) != beta_before:
        print("FAIL drawing from one site affected another")
        return 1
    try:
        draw(ledger, SitePower(name="empty", site=Site("x", 0.0), panel_area_m2=1.0,
                               efficiency=0.5, capacity_j=1.0), 1_000)
        print("FAIL a site drew power it does not have")
        return 1
    except GridError:
        pass

    for bad in ((noon_site, far_site, 1_000, 0), (noon_site, far_site, 1_000, 20_000)):
        try:
            transmit(ledger, *bad)
            print(f"FAIL an impossible line efficiency was accepted: {bad[3]}")
            return 1
        except GridError:
            pass
    try:
        SitePower(name="bad", site=Site("x", 0.0), panel_area_m2=-1.0, efficiency=0.5,
                  capacity_j=10.0)
        print("FAIL negative panel area was accepted")
        return 1
    except GridError:
        pass

    # determinism: the same planet and tick must produce the same numbers every time
    first = Tally()
    declare_site(first, noon_site)
    harvest(first, noon_site, planet, tick=123)
    second = Tally()
    declare_site(second, noon_site)
    harvest(second, noon_site, planet, tick=123)
    if first.digest() != second.digest():
        print("FAIL two identical harvests produced different ledgers")
        return 1

    print("xdb_grid: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())