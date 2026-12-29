"""Opt-in campaign mode (addendum P5): a win condition as Rules over existing ledgers.

The sandbox stays the default. `--campaign` adds targets expressed purely in terms of what
the ledger already counts -- refined mass sold, cumulative insolation harvested, tick horizon,
clean audit -- with no new physics and no new ledger. Completion and failure are both recorded
as a declared `terminal` event on the ordered stream, so an exported `.xcs` explains its own
outcome: replaying it alone re-evaluates to the same verdict.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

from xdb_tally import Event  # noqa: E402

# C401 target met; C402 horizon or budget exhausted with the target unmet.
CODE_SEVERITY = {"C401": "info", "C402": "warn"}


@dataclass(frozen=True)
class Campaign:
    refined_target_kg: float = 5.0        # product + market mass [kg] -- goods that left the pit
    horizon_ticks: int = 24               # declared tick budget; reaching it unmet is a loss
    energy_budget_j: float = 4_000.0      # cumulative insolation [J]; exceeding it unmet is a loss
    require_clean_audit: bool = True

    def __post_init__(self) -> None:
        if self.refined_target_kg <= 0 or self.horizon_ticks <= 0 or self.energy_budget_j <= 0:
            raise ValueError("campaign targets must be positive")


@dataclass(frozen=True)
class CampaignResult:
    status: str                           # "won" | "lost" | "ongoing"
    refined_kg: float                     # [kg] measured at evaluation
    harvested_j: float                    # [J] cumulative insolation from declared events
    reasons: tuple[str, ...] = ()


def refined_kg(ledger) -> float:
    """Refined output: product still held plus goods already sold to the market."""
    scale = ledger.quantities["Mass"].minor_per_major
    return (ledger.balance("Mass", "product") + ledger.balance("Mass", "market")) / scale


def harvested_joules(ledger) -> float:
    """Cumulative insolation, read back from declared supply events -- not a private counter."""
    scale = ledger.quantities["Energy"].minor_per_major
    return sum(event.amount_minor for event in ledger.events
               if event.kind == "supply" and event.quantity == "Energy"
               and event.reason.startswith("insolation")) / scale


def evaluate(ledger, campaign: Campaign = Campaign()) -> CampaignResult:
    """Check the Rules. Won as soon as the target is met with a clean audit; lost when the
horizon or energy budget runs out first. Otherwise ongoing."""
    refined = refined_kg(ledger)
    harvested = harvested_joules(ledger)
    reasons: list[str] = []
    if campaign.require_clean_audit:
        errors = [f for f in ledger.audit() if f.severity == "error"]
        if errors:
            return CampaignResult("lost", refined, harvested,
                                  tuple(f"audit error: {e}" for e in errors))
    if refined >= campaign.refined_target_kg:
        reasons.append(f"refined {refined:.3f} kg >= target {campaign.refined_target_kg:g} kg")
        return CampaignResult("won", refined, harvested, tuple(reasons))
    if ledger.tick >= campaign.horizon_ticks:
        reasons.append(f"horizon {campaign.horizon_ticks} ticks reached at "
                       f"{refined:.3f} kg of {campaign.refined_target_kg:g} kg")
        return CampaignResult("lost", refined, harvested, tuple(reasons))
    if harvested > campaign.energy_budget_j:
        reasons.append(f"energy budget {campaign.energy_budget_j:g} J exceeded "
                       f"({harvested:.1f} J harvested) at {refined:.3f} kg")
        return CampaignResult("lost", refined, harvested, tuple(reasons))
    return CampaignResult("ongoing", refined, harvested,
                          (f"{refined:.3f}/{campaign.refined_target_kg:g} kg by tick "
                           f"{ledger.tick}/{campaign.horizon_ticks}",))


def record_terminal(ledger, result: CampaignResult) -> None:
    """Record a terminal verdict as a declared event. Ongoing results are not recorded."""
    if result.status == "ongoing":
        return
    ledger.events.append(Event(ledger.tick, "Campaign", "world",
                               1 if result.status == "won" else 0,
                               f"{result.status}: {'; '.join(result.reasons)}",
                               signed=result.status == "won", kind="terminal"))


def evaluate_from_system(system, campaign: Campaign = Campaign()) -> CampaignResult:
    """Re-evaluate a verdict from an exported System alone -- the file explains its outcome."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("xdb_deepbarron", HERE / "xc-deepbarron.py")
    entry = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["xdb_deepbarron"] = entry
    spec.loader.exec_module(entry)
    return evaluate(entry.ledger_from_system(system), campaign)


def _self_test() -> int:
    import importlib.util
    spec = importlib.util.spec_from_file_location("xdb_entry", HERE / "xc-deepbarron.py")
    entry = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["xdb_entry"] = entry
    spec.loader.exec_module(entry)

    # a short run meets a modest target and wins; the verdict replays from the .xcs alone
    ledger = entry.new_tally()
    entry.simulate(ledger, 24, seed=7)
    campaign = Campaign(refined_target_kg=5.0, horizon_ticks=24, energy_budget_j=4_000.0)
    result = evaluate(ledger, campaign)
    if result.status != "won":
        print(f"FAIL expected a win at 24 ticks: {result}")
        return 1
    record_terminal(ledger, result)
    system = entry.build_system(ledger)
    replayed = evaluate_from_system(system, campaign)
    if replayed.status != "won":
        print(f"FAIL the exported System did not explain its own win: {replayed}")
        return 1
    # an unreachable target loses at the horizon, and that loss also replays
    ledger2 = entry.new_tally()
    entry.simulate(ledger2, 8, seed=7)
    hard = Campaign(refined_target_kg=999.0, horizon_ticks=8, energy_budget_j=4_000.0)
    lost = evaluate(ledger2, hard)
    if lost.status != "lost":
        print(f"FAIL an unreachable target did not lose at the horizon: {lost}")
        return 1
    record_terminal(ledger2, lost)
    if evaluate_from_system(entry.build_system(ledger2), hard).status != "lost":
        print("FAIL a recorded loss did not replay from its System")
        return 1
    # an energy budget blown before the target is also a loss, with no new physics involved
    ledger3 = entry.new_tally()
    entry.simulate(ledger3, 4, seed=7)
    tight = Campaign(refined_target_kg=999.0, horizon_ticks=24, energy_budget_j=100.0)
    if evaluate(ledger3, tight).status != "lost":
        print("FAIL exceeding the energy budget did not lose the campaign")
        return 1
    # mid-run is ongoing and records nothing
    ledger4 = entry.new_tally()
    entry.simulate(ledger4, 2, seed=7)
    if evaluate(ledger4).status != "ongoing":
        print("FAIL a two-tick run was not ongoing")
        return 1
    before = len(ledger4.events)
    record_terminal(ledger4, evaluate(ledger4))
    if len(ledger4.events) != before:
        print("FAIL an ongoing campaign recorded a terminal event")
        return 1
    # a tampered ledger cannot win on a dirty audit
    ledger5 = entry.new_tally()
    entry.simulate(ledger5, 24, seed=7)
    ledger5.balances[("Mass", "ground")] += 1_000
    if evaluate(ledger5).status != "lost":
        print("FAIL a conservation breach was allowed to win")
        return 1
    print("xdb_campaign: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
