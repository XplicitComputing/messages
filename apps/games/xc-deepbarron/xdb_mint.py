"""Collateralized minting: credits are minted only against locked refined mass (addendum P2).

Declared mints used to be able to inflate without backing. Here a mint requires refined `Mass`
locked in a dedicated escrow account first, at a declared rate -- 1 Credit per gram by default,
which is consistent with Mass's minor unit being the gram (HANDOFF trap 3). The rate lives in
`MintTerms`, data carried as a Vector64 channel, never baked into code.

Locking and unlocking are non-supply records on the ledger's single ordered event stream
(`Event.kind` "lock" / "unlock"), so `ledger_from_system()` replays them in true order and an
unlock can be checked against outstanding mints. A mint without prior lock raises `MintError`
(T301) and moves nothing -- atomicity, like a refused dig. Unlocking collateral that backs an
outstanding mint is refused (T302): the escrow must always cover what it minted.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

from xdb_tally import Event, Finding  # noqa: E402

ESCROW_ACCOUNT = "mint_escrow"
# T301 collateral shortfall / unbacked mint; T302 unlock would strand an outstanding mint;
# T303 escrow balance disagrees with the lock/unlock record.
CODE_SEVERITY = {"T301": "error", "T302": "error", "T303": "error"}


class MintError(Exception):
    """A mint or collateral move the world cannot honour. Carries a named T-code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class MintTerms:
    """Declared collateral rate, in minor units so the arithmetic stays integer-exact."""

    rate_cents_per_gram: int = 100          # 1 Credit (100 cents) per gram of refined product

    def __post_init__(self) -> None:
        if self.rate_cents_per_gram <= 0:
            raise MintError("T301", "collateral rate must be positive")

    def grams_for(self, credits_major: float) -> int:
        """Whole grams that must be locked to back `credits_major` (rounded up)."""
        cents = math.ceil(credits_major * 100)
        return math.ceil(cents / self.rate_cents_per_gram)

    def credits_for(self, grams_minor: int) -> float:
        """Credits [major] that `grams_minor` grams back (rounded down to whole cents)."""
        return (grams_minor * self.rate_cents_per_gram // 100) / 100.0


DEFAULT_TERMS = MintTerms()


def terms_vector(terms: MintTerms = DEFAULT_TERMS):
    """The declared rate as a Vector64 channel for System.physical_constants."""
    import vector_pb2
    vector = vector_pb2.Vector64()
    vector.name, vector.units, vector.components = "mint_rate_cents_per_gram", "[ ]", 1
    vector.comment = "collateral rate: cents of Credit minted per gram of refined Mass locked"
    vector.values.extend([float(terms.rate_cents_per_gram)])
    vector.size_hint.extend([1, 1])
    return vector


def _record(ledger, kind: str, quantity: str, account: str, amount_minor: int,
            reason: str, *, signed: bool = True, collateral_grams: int = 0) -> None:
    ledger.events.append(Event(ledger.tick, quantity, account, amount_minor, reason,
                               signed=signed, kind=kind, collateral_grams=collateral_grams))


def lock_collateral(ledger, grams_minor: int, source: str = "product",
                    terms: MintTerms = DEFAULT_TERMS) -> None:
    """Lock refined mass in escrow. A transfer -- no total changes; the record is what backs mints."""
    if grams_minor <= 0:
        raise MintError("T301", f"locking a non-positive amount: {grams_minor} g")
    available = ledger.balance("Mass", source)
    if grams_minor > available:
        raise MintError("T301", f"{source!r} holds {available} g, asked to lock {grams_minor} g")
    ledger.transfer("Mass", source, ESCROW_ACCOUNT, grams_minor)
    _record(ledger, "lock", "Mass", ESCROW_ACCOUNT, grams_minor,
            f"collateral locked from {source} at {terms.rate_cents_per_gram} cents/g")


def outstanding_minted_grams(ledger) -> int:
    """Grams of escrow still backing minted credits (mints minus nothing -- unlocks are gated)."""
    return sum(event.collateral_grams for event in ledger.events if event.kind == "mint")


def available_collateral_grams(ledger) -> int:
    """Escrow grams not yet backing a mint: what a new mint may draw on."""
    return max(0, ledger.balance("Mass", ESCROW_ACCOUNT) - outstanding_minted_grams(ledger))


def mint_collateralized(ledger, account: str, credits_major: float,
                        terms: MintTerms = DEFAULT_TERMS) -> None:
    """Mint credits against locked escrow. Refuses (T301, moving nothing) without prior lock."""
    if credits_major <= 0:
        raise MintError("T301", f"minting a non-positive amount: {credits_major}")
    required = terms.grams_for(credits_major)
    available = available_collateral_grams(ledger)
    if required > available:
        raise MintError("T301", f"minting {credits_major:g} credits needs {required} g locked; "
                                f"{available} g of escrow is uncommitted")
    cents = ledger.quantities["Credit"].to_minor(credits_major)
    ledger.balances[("Credit", account)] = ledger.balance("Credit", account) + cents
    _record(ledger, "mint", "Credit", account, cents,
            f"collateral-mint: {required} g escrow at {terms.rate_cents_per_gram} cents/g",
            collateral_grams=required)


def unlock_collateral(ledger, grams_minor: int, destination: str = "product") -> None:
    """Return locked mass to its owner. Refused (T302) if it would strand an outstanding mint."""
    if grams_minor <= 0:
        raise MintError("T302", f"unlocking a non-positive amount: {grams_minor} g")
    escrow = ledger.balance("Mass", ESCROW_ACCOUNT)
    if grams_minor > escrow:
        raise MintError("T302", f"escrow holds {escrow} g, asked to unlock {grams_minor} g")
    if escrow - grams_minor < outstanding_minted_grams(ledger):
        raise MintError("T302", f"unlocking {grams_minor} g would leave "
                                f"{escrow - grams_minor} g against "
                                f"{outstanding_minted_grams(ledger)} g of minted credits")
    ledger.transfer("Mass", ESCROW_ACCOUNT, destination, grams_minor)
    _record(ledger, "unlock", "Mass", destination, grams_minor,
            f"collateral unlocked to {destination}")


def audit_collateral(ledger, terms: MintTerms = DEFAULT_TERMS) -> list[Finding]:
    """Replay the ordered event stream and check every mint was backed when it happened.

    A forged mint -- a Credit supply event that is not a collateral mint, or one whose grams
    exceed what was locked at that point -- fails here even if the plain conservation audit
    passes, because the books balance while the backing does not exist.
    """
    findings: list[Finding] = []
    locked = unlocked = minted_grams = 0
    for event in ledger.events:
        if event.kind == "lock":
            locked += event.amount_minor
        elif event.kind == "unlock":
            unlocked += event.amount_minor
            if locked - unlocked < minted_grams:
                findings.append(Finding("T302", f"tick {event.tick}: unlock leaves "
                                                f"{locked - unlocked} g against {minted_grams} g minted"))
        elif event.kind == "mint":
            if not event.reason.startswith("collateral-mint:"):
                findings.append(Finding("T301", f"tick {event.tick}: mint to {event.account!r} "
                                                f"is not a collateral mint: {event.reason!r}"))
            minted_grams += event.collateral_grams
            if minted_grams > locked - unlocked:
                findings.append(Finding("T301", f"tick {event.tick}: minted against "
                                                f"{minted_grams} g but only {locked - unlocked} g "
                                                f"was locked at that point"))
        elif event.kind == "supply" and event.quantity == "Credit" and event.signed:
            findings.append(Finding("T301", f"tick {event.tick}: unbacked Credit mint to "
                                            f"{event.account!r} ({event.reason!r})") )
    escrow = ledger.balance("Mass", ESCROW_ACCOUNT)
    if escrow != locked - unlocked:
        findings.append(Finding("T303", f"escrow holds {escrow} g but lock/unlock records "
                                        f"account for {locked - unlocked} g"))
    if minted_grams and escrow * terms.rate_cents_per_gram < sum(
            e.amount_minor for e in ledger.events if e.kind == "mint"):
        findings.append(Finding("T301", "outstanding collateral mints exceed escrow x rate"))
    return findings


def _self_test() -> int:
    from xdb_tally import Quantity, Tally

    def fresh():
        ledger = Tally()
        ledger.declare(Quantity("Mass", "kg", 1_000), accounts=("product", ESCROW_ACCOUNT))
        ledger.declare(Quantity("Credit", "[ ]", 100), accounts=("bank", "player"))
        ledger.fund("Mass", "product", 10.0)          # 10,000 g of refined product
        return ledger

    terms = MintTerms()
    if terms.grams_for(1.0) != 1 or terms.credits_for(250) != 2.50:
        print("FAIL collateral rate arithmetic: 1 Credit per gram")
        return 1
    # a mint without prior lock raises T301 and moves nothing
    ledger = fresh()
    snapshot = dict(ledger.balances)
    try:
        mint_collateralized(ledger, "bank", 5.0, terms)
        print("FAIL an unbacked mint was allowed")
        return 1
    except MintError as error:
        if error.code != "T301":
            print(f"FAIL unbacked mint raised {error.code}, want T301")
            return 1
    if ledger.balances != snapshot or ledger.events:
        print("FAIL a refused mint still moved value or recorded an event")
        return 1
    # lock, then mint within the backing; totals move only through declared events
    lock_collateral(ledger, 1_000, terms=terms)       # 1 kg -> backs 1000 credits
    if ledger.total("Mass") != 10_000:
        print("FAIL locking changed total mass")
        return 1
    mint_collateralized(ledger, "bank", 250.0, terms)
    if ledger.balance("Credit", "bank") != 25_000 or ledger.expected_total("Credit") != 25_000:
        print("FAIL collateral mint did not land in supply accounting")
        return 1
    if audit_collateral(ledger, terms):
        print(f"FAIL a properly backed mint failed its audit: {audit_collateral(ledger, terms)}")
        return 1
    # unlocking backing for outstanding mints is refused; unlocking the excess works
    try:
        unlock_collateral(ledger, 900)                # would leave 100 g against 250 g minted
        print("FAIL an unlock stranded outstanding mints")
        return 1
    except MintError as error:
        if error.code != "T302":
            print(f"FAIL stranding unlock raised {error.code}, want T302")
            return 1
    unlock_collateral(ledger, 750)                    # leaves exactly the 250 g backing
    if ledger.balance("Mass", ESCROW_ACCOUNT) != 250:
        print("FAIL escrow does not hold exactly the minted backing")
        return 1
    # a forged mint event (plain supply, no lock note) fails the collateral audit
    forged = fresh()
    forged.mint("Credit", "bank", 10.0, "admin declaration")
    findings = audit_collateral(forged, terms)
    if not any(f.code == "T301" for f in findings):
        print(f"FAIL a forged mint passed the collateral audit: {findings}")
        return 1
    # and so does a mint whose grams exceed what was locked at that point
    overdrawn = fresh()
    lock_collateral(overdrawn, 100, terms=terms)
    overdrawn.balances[("Credit", "bank")] += 10_000
    overdrawn.events.append(Event(0, "Credit", "bank", 10_000,
                                  "collateral-mint: 500 g escrow", kind="mint",
                                  collateral_grams=500))
    if not any(f.code == "T301" for f in audit_collateral(overdrawn, terms)):
        print("FAIL a mint exceeding its lock passed the collateral audit")
        return 1
    vector = terms_vector()
    if list(vector.size_hint) != [1, 1] or not vector.units:
        print("FAIL mint rate channel is undeclared")
        return 1
    print("xdb_mint: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
