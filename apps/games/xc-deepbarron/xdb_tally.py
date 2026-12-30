"""The conservation core: declared quantities, accounts that hold them, and an exact audit.

Every conserved thing in xc-deepbarron -- mass in the ground, energy on the grid, credits in a
pocket -- is a Quantity here. Balances are Python ints counted in minor units (cents, milligrams,
milli-joules), which is why conservation is *exact* rather than approximately true: an integer sum
cannot drift, and any double that ever reaches a Vector64 came from dividing an exact int by an
exact scale. Floating point accumulates error; this module refuses to let it.

Three rules make the economy honest:

  * A transfer moves a quantity between accounts and changes no total. There is no operation that
    creates matter, energy or money except mint/burn, and those are recorded as declared events
    with a reason, so the audit can always explain any change in supply.
  * Conversion splits, it does not destroy: convert() delivers efficiency_bps to the useful account
    and the remainder to waste. Losses are visible inventory, not arithmetic dust.
  * An account cannot overdraw. Insufficient balance raises rather than going negative, because a
    negative stock is creation wearing a minus sign.

Findings carry codes in the house style; severity comes from xdb_units.CODE_SEVERITY so one table
decides both what is wrong and whether the process exits 0, 3 or 1.
"""
from __future__ import annotations

import random
import sys
from dataclasses import dataclass, field

import xdb_units as units

# Codes beginning D come from xdb_units; T codes are this module's own.
CODE_SEVERITY = {
    "D101": "error",   # unknown property key
    "D102": "error",   # unparseable unit string
    "D103": "error",   # units contradict the registry dimension
    "D104": "warn",    # mixed slash/inline unit forms
    "D105": "warn",    # no units declared
    "D401": "info",    # key is proposed here, not yet published by xcompute-server
    "T201": "error",   # conservation breach
    "T202": "error",   # negative balance reached an account
    "T301": "error",   # unbacked / over-collateralised credit mint (xdb_mint)
    "T302": "error",   # unlock would strand outstanding minted credits (xdb_mint)
    "T303": "error",   # escrow balance disagrees with lock/unlock record (xdb_mint)
}


def severity_of(code: str) -> str:
    return CODE_SEVERITY.get(code[:4], "warn")


class TallyError(ValueError):
    """An operation that would have broken conservation."""


@dataclass(frozen=True)
class Quantity:
    """One conserved thing: a property key, the units it is declared in, and its scale.

    minor_per_major turns major units into the integer the ledger counts -- 100 for credits in
    cents, 1000 for mass in milligrams. It must be a positive int; a fractional scale would put
    binary rounding back inside a sum that is supposed to be exact.
    """

    key: str
    units_string: str
    minor_per_major: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.minor_per_major, int) or self.minor_per_major <= 0:
            raise TallyError(f"minor_per_major must be a positive int for {self.key!r}")
        findings = units.check_vector(self.key, self.units_string)
        errors = [f for f in findings if severity_of(code_of(f)) == "error"]
        if errors:
            raise TallyError(f"{self.key!r} is not a conformant XC quantity: {'; '.join(errors)}")

    def major(self, minor: int) -> float:
        return minor / self.minor_per_major

    def to_minor(self, major: float) -> int:
        """Major units to integer minor units. Rounding is explicit because it loses value."""
        scaled = major * self.minor_per_major
        rounded = round(scaled)
        if abs(scaled - rounded) > 1e-9:
            raise TallyError(f"{major!r} {self.key} does not land on a whole minor unit")
        return int(rounded)

    def findings(self) -> list[str]:
        return units.check_vector(self.key, self.units_string)


def code_of(finding: str) -> str:
    """Leading code of a finding string, e.g. 'D103 ...' -> 'D103'."""
    head = finding.split(" ", 1)[0]
    return head if head[:1].isalpha() else "?"


@dataclass(frozen=True)
class Event:
    """A declared change in supply. Anything that is not a transfer must say why it happened.

    `kind` distinguishes the one ordered stream of declarations from each other: "supply"
    (mint/burn, counted by expected_total), "mint" (a collateral-backed credit mint, also
    counted), and non-supply records -- "lock" / "unlock" (collateral moved into or out of
    escrow), "terminal" (a campaign outcome) and "draw" (one sampled Markov transition:
    quantity is the chain name, account the state left, reason the state entered). Non-supply
    kinds move no total, so they must never be counted by expected_total; keeping them in this
    single ordered list is what lets a re-read replay lock-before-mint ordering instead of
    guessing it from separate note lists.
    """

    tick: int
    quantity: str
    account: str
    amount_minor: int
    reason: str
    signed: bool = True          # True mint, False burn
    kind: str = "supply"
    collateral_grams: int = 0    # grams of escrow backing a collateral mint; 0 otherwise


@dataclass
class Finding:
    code: str
    message: str

    @property
    def severity(self) -> str:
        return severity_of(self.code)

    def __str__(self) -> str:
        return f"{self.code} [{self.severity}] {self.message}"


@dataclass
class Tally:
    """Accounts, balances and the declared events that explain every change in them."""

    quantities: dict[str, Quantity] = field(default_factory=dict)
    balances: dict[tuple[str, str], int] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    opening: dict[str, int] = field(default_factory=dict)     # quantity -> total at declaration
    tick: int = 0
    chains: dict = field(default_factory=dict)                # name -> xdb_chains.Chain definitions

    # -- declaration ------------------------------------------------------- #

    def declare(self, quantity: Quantity, *, accounts: tuple[str, ...] = ()) -> None:
        """Register a quantity and the accounts that may hold it; totals start at zero."""
        if quantity.key in self.quantities:
            existing = self.quantities[quantity.key]
            if (existing.units_string, existing.minor_per_major) != \
                    (quantity.units_string, quantity.minor_per_major):
                raise TallyError(f"{quantity.key!r} declared twice with different units or scale")
            return
        self.quantities[quantity.key] = quantity
        self.opening[quantity.key] = 0
        for account in accounts:
            self.balances.setdefault((quantity.key, account), 0)

    def fund(self, key: str, account: str, major_amount: float) -> None:
        """Seed an account from the declared opening balance of its quantity."""
        quantity = self._quantity(key)
        amount = quantity.to_minor(major_amount)
        if amount < 0:
            raise TallyError(f"cannot fund {account!r} with negative {key}")
        self.opening[key] = self.opening.get(key, 0) + amount
        self.balances[(key, account)] = self.balance(key, account) + amount

    def _quantity(self, key: str) -> Quantity:
        try:
            return self.quantities[key]
        except KeyError:
            raise TallyError(f"undeclared quantity {key!r}") from None

    # -- reading ----------------------------------------------------------- #

    def balance(self, key: str, account: str) -> int:
        return self.balances.get((self._quantity(key).key, account), 0)

    def total(self, key: str) -> int:
        quantity = self._quantity(key)
        return sum(value for (qkey, _), value in self.balances.items() if qkey == quantity.key)

    def accounts(self, key: str | None = None) -> list[str]:
        return sorted({account for (qkey, account) in self.balances
                       if key is None or qkey == self._quantity(key).key})

    # -- moving ------------------------------------------------------------ #

    def transfer(self, key: str, source: str, destination: str, minor_amount: int,
                 *, reason: str = "") -> int:
        """Move integer minor units between accounts. The total cannot change."""
        quantity = self._quantity(key)
        if minor_amount < 0:
            raise TallyError(f"transfer amount must not be negative ({key})")
        if source == destination:
            return 0                                    # a transfer to oneself is a no-op, not a fault
        available = self.balance(key, source)
        if minor_amount > available:
            raise TallyError(
                f"{source!r} holds {quantity.major(available)} {key}, asked for "
                f"{quantity.major(minor_amount)}")
        self.balances[(key, source)] = available - minor_amount
        self.balances[(key, destination)] = self.balance(key, destination) + minor_amount
        return minor_amount

    def mint(self, key: str, account: str, major_amount: float, reason: str) -> None:
        """Declared creation of supply. Recorded, never silent."""
        quantity = self._quantity(key)
        amount = quantity.to_minor(major_amount)
        if amount < 0:
            raise TallyError("mint with a negative amount is a burn; say which you mean")
        self.balances[(key, account)] = self.balance(key, account) + amount
        self.events.append(Event(self.tick, key, account, amount, reason, True))

    def burn(self, key: str, account: str, major_amount: float, reason: str) -> None:
        """Declared destruction of supply; the mirror of mint and equally recorded."""
        quantity = self._quantity(key)
        amount = quantity.to_minor(major_amount)
        if amount > self.balance(key, account):
            raise TallyError(f"cannot burn more {key} than {account!r} holds")
        self.balances[(key, account)] = self.balance(key, account) - amount
        self.events.append(Event(self.tick, key, account, amount, reason, False))

    def convert(self, key: str, source: str, useful: str, waste: str, efficiency_bps: int,
                minor_amount: int | None = None, major_amount: float | None = None) -> int:
        """Turn some of a stock into a useful share plus an exactly equal remainder as waste.

        Efficiency is basis points so the split stays in integers. Nothing disappears: whatever
        the process does not deliver lands in `waste`, which is why a lossy machine still balances.
        """
        self._quantity(key)
        if not 0 < efficiency_bps <= 10_000:
            raise TallyError(f"efficiency must be in (0, 10000] bps, got {efficiency_bps}")
        if (minor_amount is None) == (major_amount is None):
            raise TallyError("convert takes exactly one of minor_amount / major_amount")
        amount = self._quantity(key).to_minor(major_amount) if minor_amount is None else minor_amount
        delivered = amount * efficiency_bps // 10_000
        leftover = amount - delivered
        # both shares leave the source directly: routing the remainder through `useful` would charge
        # it twice and quietly deliver less than the efficiency promised
        self.transfer(key, source, useful, delivered)
        if leftover:
            self.transfer(key, source, waste, leftover)
        return amount

    # -- auditing ---------------------------------------------------------- #

    def expected_total(self, key: str) -> int:
        """What the total must be now: opening supply plus every declared mint minus burn."""
        quantity = self._quantity(key)
        total = self.opening.get(quantity.key, 0)
        for event in self.events:
            if event.kind not in ("supply", "mint") or event.quantity != quantity.key:
                continue
            total += event.amount_minor if event.signed else -event.amount_minor
        return total

    def audit(self) -> list[Finding]:
        findings: list[Finding] = []
        for key, quantity in sorted(self.quantities.items()):
            observed, expected = self.total(key), self.expected_total(key)
            if observed != expected:
                findings.append(Finding(
                    "T201",
                    f"{key} total is {quantity.major(observed)} but declared supply accounts for "
                    f"{quantity.major(expected)} -- a difference of "
                    f"{quantity.major(observed - expected)} appeared without an event"))
            for (qkey, account), value in sorted(self.balances.items()):
                if qkey == key and value < 0:
                    findings.append(Finding("T202", f"{account!r} holds negative {key}"))
            for text in quantity.findings():
                code = code_of(text)
                if severity_of(code) != "info":
                    findings.append(Finding(code, text))
        return findings

    def exit_code(self, findings: list[Finding] | None = None) -> int:
        """House semantics: 0 Complete, 3 Warning, anything else Error."""
        severities = {f.severity for f in (findings if findings is not None else self.audit())}
        if "error" in severities:
            return 1
        return 3 if "warn" in severities else 0

    # -- determinism ------------------------------------------------------- #

    def digest(self) -> str:
        """Content hash of the ledger, so two runs from one seed can be compared byte for byte."""
        import hashlib
        parts = [f"tick={self.tick}"]
        for key in sorted(self.quantities):
            parts.append(f"{key}:{self.total(key)}")
            for account in self.accounts(key):
                parts.append(f"  {account}={self.balance(key, account)}")
        for event in self.events:
            sign = "+" if event.signed else "-"
            parts.append(f"{event.kind} t{event.tick} {sign}{event.quantity} {event.account} "
                         f"{event.amount_minor} {event.reason}"
                         + (f" grams={event.collateral_grams}" if event.collateral_grams else ""))
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _self_test() -> int:
    credits = Quantity("Credit", "[ ]", 100)
    mass = Quantity("Mass", "kg", 1_000)              # gram resolution: 1000 g to the kilogram
    energy = Quantity("Energy", "kg m^2/s^2", 1_000)  # milli-joule resolution

    tally = Tally()
    for quantity, accounts in ((credits, ("bank", "player", "market")),
                               (mass, ("ground", "store", "waste")),
                               (energy, ("grid", "plant", "heat"))):
        tally.declare(quantity, accounts=accounts)

    tally.fund("Credit", "bank", 1_000.00)
    tally.fund("Mass", "ground", 500.0)
    tally.fund("Energy", "grid", 10.0)
    opening = {key: tally.total(key) for key in tally.quantities}

    # transfers alone must not move a total, however many of them happen
    rng = random.Random(20261222)
    for _ in range(5_000):
        # amounts are clamped to what the source holds: refusing overdraft is a feature asserted
        # further down, so the shuffle here must stay inside it while still moving real value
        source, destination = rng.sample(["bank", "player", "market"], 2)
        tally.transfer("Credit", source, destination,
                       rng.randint(0, min(tally.balance("Credit", source), 5_000)))
        src_m, dst_m = rng.sample(["ground", "store", "waste"], 2)
        tally.transfer("Mass", src_m, dst_m,
                       rng.randint(0, min(tally.balance("Mass", src_m), 1_000)))

    for key, want in opening.items():
        if tally.total(key) != want:
            print(f"FAIL {key} total drifted after transfers: {tally.total(key)} != {want}")
            return 1

    # conversion keeps the books closed: losses are inventory, not absence
    before = tally.total("Energy")
    tally.convert("Energy", "grid", "plant", "heat", 6_000, major_amount=4.0)
    if tally.total("Energy") != before:
        print(f"FAIL conversion changed the Energy total: {tally.total('Energy')} != {before}")
        return 1
    delivered = 4_000 * 6_000 // 10_000
    if tally.balance("Energy", "plant") != delivered:
        print(f"FAIL useful share is {tally.balance('Energy', 'plant')}, want {delivered}")
        return 1
    if tally.balance("Energy", "heat") != 4_000 - delivered:
        print(f"FAIL waste share is wrong: {tally.balance('Energy', 'heat')}")
        return 1
    try:
        tally.convert("Energy", "grid", "plant", "heat", 0, major_amount=1.0)
        print("FAIL zero efficiency was accepted")
        return 1
    except TallyError:
        pass

    # supply changes only through declared events, and the audit knows about them
    tally.mint("Credit", "bank", 250.00, "central bank opening")
    tally.burn("Credit", "bank", 0.25, "transaction fee retired")
    if tally.total("Credit") != opening["Credit"] + 25_000 - 25:
        print(f"FAIL declared events did not land: {tally.total('Credit')}")
        return 1

    # an account cannot overdraw, and a fractional major unit is refused rather than rounded away
    try:
        tally.transfer("Mass", "store", "waste", 10**9)
        print("FAIL overdraft was allowed")
        return 1
    except TallyError:
        pass
    try:
        credits.to_minor(0.000_5)
        print("FAIL sub-minor amount was silently rounded")
        return 1
    except TallyError:
        pass

    # a quantity whose units contradict its key can never be declared
    try:
        Quantity("Mass", "kg m^2/s^2", 1)
        print("FAIL nonconformant quantity was accepted")
        return 1
    except TallyError:
        pass

    # a tampered ledger must be caught, not shrugged at
    tally.balances[("Mass", "ground")] += 1
    findings = tally.audit()
    if not any(f.code == "T201" for f in findings):
        print(f"FAIL tampering went unreported: {findings}")
        return 1
    if tally.exit_code(findings) != 1:
        print("FAIL a conservation breach must exit 1")
        return 1
    tally.balances[("Mass", "ground")] -= 1
    if tally.exit_code() != 0:
        print(f"FAIL a clean ledger must exit 0, got {tally.exit_code()} from {tally.audit()}")
        return 1

    # the digest is stable for identical play and sensitive to any difference at all
    first = tally.digest()
    if tally.digest() != first:
        print("FAIL digest is not reproducible")
        return 1
    tally.transfer("Credit", "bank", "player", 1)
    if tally.digest() == first:
        print("FAIL digest ignored a transfer")
        return 1

    print("xdb_tally: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())