"""Units and property keys for xc-deepbarron -- vendored, trimmed, standalone.

Apps in this repository do not import from one another, so the two facts a conserved-economy
game needs about XC notation live here rather than being re-derived badly:

  1. A unit string is an exponent product over the seven SI axes in METRIC_MKS order -- mass,
     length, time, current, temperature, amount, intensity. That is the tuple shape xc-converge's
     REGISTRY uses and what xcompute-server's Units::getString() writes.
  2. Brackets are a dimension wrapper, not a rival notation: "[m]" == "m", "[ ]" is dimensionless.
     Server exports write brackets; examples/hello_vector writes bare symbols. Accepting both is
     the repo-wide convention (HANDOFF Issue A), so this module strips them instead of rejecting
     them -- and rejects anything else loudly, because a silent reinterpretation is how FP64 data
     turns into garbage (Issue B).

Two spellings of the same dimension occur in real files and must agree: a slash group negates its
tokens ("kg m^2/s^2") while an inline exponent carries its own sign ("kg m^2 s^-2"). Mixing them
(".../s^-2") is arithmetic, not intent, so it parses but is reported as D104. Chained denominators are
read left to right -- "kg/m/s^2" means kg per metre per second squared.

Property keys are PROPERTY|MODIFIER|...; components = nDim^dimExponent, so Area carries three
components per node while Energy carries one.
"""
from __future__ import annotations

import re
import sys

AXES = ("mass", "length", "time", "current", "temperature", "amount", "intensity")
DIMENSIONLESS = (0,) * 7
N_DIM = 3                                    # spatial dimensions a vector component can span

# serialized property name -> (axis exponents, dimExponent). Trimmed from xc-converge's REGISTRY,
# which stays faithful to what the server writes; only keys this game can legitimately carry.
REGISTRY: dict[str, tuple[tuple[int, ...], int]] = {
    # generic placeholders
    "AnyProperty": (DIMENSIONLESS, 0), "Objective": (DIMENSIONLESS, 0),
    "Safety": (DIMENSIONLESS, 0), "Quality": (DIMENSIONLESS, 0),

    # geometric -- the world's cells and their measure
    "Length": ((0, 1, 0, 0, 0, 0, 0), 0),
    "Distance": ((0, 1, 0, 0, 0, 0, 0), 0),          # C++ symbol: SignedDistance
    "Area": ((0, 2, 0, 0, 0, 0, 0), 1),
    "Volume": ((0, 3, 0, 0, 0, 0, 0), 0),

    # conserved quantities the economy is built from
    "Mass": ((1, 0, 0, 0, 0, 0, 0), 0),
    "Energy": ((1, 2, -2, 0, 0, 0, 0), 0),
    "Heat": ((1, 2, -2, 0, 0, 0, 0), 0),
    "InternalEnergy": ((1, 2, -2, 0, 0, 0, 0), 0),
    "Enthalpy": ((1, 2, -2, 0, 0, 0, 0), 0),
    "Power": ((1, 2, -3, 0, 0, 0, 0), 0),
    "Time": ((0, 0, 1, 0, 0, 0, 0), 0),

    # rates and gradients the game reads off a field
    "Mass|Density": ((1, -3, 0, 0, 0, 0, 0), 0),
    "Volume|Flow": ((0, 3, -1, 0, 0, 0, 0), 0),
    "Energy|Flux": ((1, 0, -3, 0, 0, 0, 0), 0),
    "Temperature": ((0, 0, 0, 0, 1, 0, 0), 0),
    "Pressure": ((1, -1, -2, 0, 0, 0, 0), 0),
    "ThermalConductivity": ((1, -1, -3, 0, -1, 0, 0), 0),
    "SpecificHeat": ((0, 2, -2, 0, -1, 0, 0), 0),
    "Force": ((1, 1, -2, 0, 0, 0, 0), 1),
    "Velocity": ((0, 1, -1, 0, 0, 0, 0), 1),

    # bookkeeping -- dimensionless by construction, which is exactly why they need a declared unit
    "Count": (DIMENSIONLESS, 0),
    "Fraction": (DIMENSIONLESS, 0),
    "Coefficient": (DIMENSIONLESS, 0),
}

# Keys this game needs that xcompute-server's property.cpp does not publish yet. They are declared
# here and reported as D401 rather than passed off as standard: an economy has to name its unit of
# account, and the honest move is to propose it upstream -- the way xc-modelqa files schema feedback
# -- while still letting the game run today.
PROPOSED: dict[str, tuple[tuple[int, ...], int]] = {
    "Credit": (DIMENSIONLESS, 0),      # unit of account; dimensionless by construction
    "Grade": (DIMENSIONLESS, 0),       # surveyed ore grade as a fraction in [0, 1]
    "Survey|Done": (DIMENSIONLESS, 0), # per-cell survey flag: 1 surveyed, 0 unknown (never NaN)
}

MODIFIERS = frozenset("""
AnyProperty TestModifier Count Density Net Size Real Imaginary Quality Total Specific ConstantVolume
Coefficient Ratio Reference Standard Stagnation Static Dynamic Molar Ambient Factor Margin Tensor
Normal Tangent Linear Angular Filtered Magnitude Max Mean Median Min Mode RMS Sum Fraction Fuel
Oxidizer Delta Divergence DT Flux Gradient Integral Sonic""".split())

# symbol or axis name, with an optional signed exponent: "kg", "m^2", "s^-1"
_TOKEN = re.compile(r"^([A-Za-z]+)(?:\^(-?\d+))?$")

# Units::getString() writes base symbols; the registry indexes axes by name.
SYMBOLS = {"kg": "mass", "m": "length", "s": "time", "A": "current",
           "K": "temperature", "mol": "amount", "cd": "intensity"}


def _axis(token: str) -> int | None:
    """Axis index for a symbol or axis name; SI prefixes are xc-viz's business, not ours."""
    name = SYMBOLS.get(token, token)
    return AXES.index(name) if name in AXES else None


class UnitsError(ValueError):
    """A unit string this module will not guess at."""


def strip_brackets(text: str) -> str:
    """Brackets wrap a dimension; they never change one. '[kg m/s^2]' and 'kg m/s^2' agree."""
    return text.strip().strip("[]").strip()


def parse_units_string(text: str | None) -> tuple[int, ...] | None:
    """Parse a Units::getString() literal or its bare file form; None rather than a wrong answer.

    Accepts the numerator/denominator and space- or '*' separated forms the server writes,
    with or without brackets. Anything unrecognised returns None so callers can report it.

    An absent declaration (None) stays None: "no units written" is not the same claim as
    "dimensionless", and conflating them is how a missing field becomes a plausible number.
    The empty string, which is what protobuf hands back for an unset field, *is* dimensionless.
    """
    if text is None:
        return None
    s = strip_brackets(str(text))
    if not s or s in {"1", ""}:
        return DIMENSIONLESS
    # every slash starts a new denominator group: "kg/m/s^2" is kg per m per s^2, not kg/(m/s^2)
    groups = s.split("/")
    exponents = [0] * 7
    for position, side in enumerate(groups):
        sign = 1 if position == 0 else -1
        side = strip_brackets(side).strip("()")
        if not side:
            continue
        for token in [t for t in re.split(r"[*\s]+", side) if t]:
            match = _TOKEN.match(token)
            axis = _axis(match.group(1)) if match else None
            if axis is None:
                return None
            exponents[axis] += sign * int(match.group(2) or 1)
    return tuple(exponents)


def format_dimensions(exponents: tuple[int, ...]) -> str:
    """Render axis exponents the way Units::getString() reads back."""
    numerator = [f"{a}^{e}" if e != 1 else a for a, e in zip(AXES, exponents) if e > 0]
    denominator = [f"{a}^{-e}" if e != -1 else a for a, e in zip(AXES, exponents) if e < 0]
    head = " ".join(numerator) or "1"
    return f"{head}/{' '.join(denominator)}" if denominator else head


def is_dimensionless(exponents: tuple[int, ...]) -> bool:
    return not any(exponents)


class PropertyKey:
    """A parsed PROPERTY|MODIFIER phrase with the dimensions and component count it implies."""

    __slots__ = ("phrase", "property", "modifiers", "exponents", "dim_exponent", "proposed")

    def __init__(self, phrase: str, exponents: tuple[int, ...], dim_exponent: int,
                 proposed: bool = False):
        head, _, tail = phrase.partition("|")
        self.phrase = phrase
        self.property = head
        self.modifiers = tuple(m for m in tail.split("|") if m)
        self.exponents = tuple(exponents)
        self.dim_exponent = dim_exponent
        self.proposed = proposed

    @property
    def components(self) -> int:
        """components = nDim^dimExponent -- scalars carry one, vectors and tensors more."""
        return N_DIM ** self.dim_exponent

    @property
    def dimensionless(self) -> bool:
        return is_dimensionless(self.exponents)

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, PropertyKey) and other.phrase == self.phrase
                and other.exponents == self.exponents
                and other.dim_exponent == self.dim_exponent)

    def __repr__(self) -> str:
        return f"PropertyKey({self.phrase!r}, {format_dimensions(self.exponents)}, d={self.dim_exponent})"


def parse(phrase: str) -> PropertyKey | None:
    """Resolve a Vector64.name against the registry; None when this app does not know it.

    The whole phrase is looked up before its head alone. That order matters: "Mass|Density" is kg/m^3,
    not kg, so resolving the head first would silently mis-dimension every modified key in the registry.
    """
    phrase = (phrase or "").strip()
    if not phrase:
        return None
    head, _, tail = phrase.partition("|")

    # a phrase listed verbatim is authoritative: its modifiers are part of the definition, not something
    # to re-validate against a list that may simply not carry that word
    entry = REGISTRY.get(phrase)
    proposed = False
    if entry is None and phrase in PROPOSED:
        entry, proposed = PROPOSED[phrase], True

    if entry is None:
        # otherwise fall back to the head alone, and only then insist the modifiers are known ones
        entry = REGISTRY.get(head)
        if entry is None:
            entry = PROPOSED.get(head)
            proposed = entry is not None
        if entry is None:
            return None
        for modifier in (m for m in tail.split("|") if m):
            if modifier not in MODIFIERS:
                return None

    exponents, dim_exponent = entry
    return PropertyKey(phrase, exponents, dim_exponent, proposed)


_DENOM_NEGATIVE = re.compile(r"/(?P<tail>[^/]*\^-)")


def check_vector(name: str | None, units: str | None) -> list[str]:
    """Findings for one Vector64 header: is the key known and do its units agree with it?

    Empty means conformant. This is the gate that keeps player-built assets honest -- a vector
    cannot claim kilograms while carrying energy, because the registry says what Energy is.
    """
    findings: list[str] = []
    key = parse(name or "")
    if key is None:
        findings.append(f"D101 unknown property key {name!r}")
        return findings
    if key.proposed:
        findings.append(f"D401 {key.phrase!r} is proposed here, not yet published by "
                        "xcompute-server's property.cpp")
    if units is None:
        findings.append(f"D105 no units declared on {key.phrase!r}")
        return findings
    text = strip_brackets(str(units))
    if _DENOM_NEGATIVE.search(text):
        findings.append(f"D104 mixed unit forms in {units!r}: a slash group already negates, "
                        "so '/s^-2' means s^+2 -- write one form or the other")
    exponents = parse_units_string(units)
    if exponents is None:
        findings.append(f"D102 unparseable units {units!r} on {key.phrase!r}")
    elif exponents != key.exponents:
        findings.append(
            f"D103 units {units!r} imply {format_dimensions(exponents)} but "
            f"{key.phrase!r} is {format_dimensions(key.exponents)}")
    return findings


def _self_test() -> int:
    from xdb_tally import CODE_SEVERITY          # the one table that owns code severity

    def severity_of_code(finding: str) -> str:
        return CODE_SEVERITY.get(finding.split(" ", 1)[0][:4], "warn")

    cases = [
        ("kg m^2/s^2", (1, 2, -2, 0, 0, 0, 0)),           # Energy, slash form as the server writes it
        ("[kg m^2 s^-2]", (1, 2, -2, 0, 0, 0, 0)),        # the same dimension, inline and bracketed
        ("kg m^2 / s^2", (1, 2, -2, 0, 0, 0, 0)),         # spacing around the slash is not meaning
        ("kg m/s^2", (1, 1, -2, 0, 0, 0, 0)),             # one metre fewer: force, not energy
        ("[m]", (0, 1, 0, 0, 0, 0, 0)),
        ("[ ]", DIMENSIONLESS),
        ("[]", DIMENSIONLESS),
        ("", DIMENSIONLESS),                              # protobuf's unset string
        ("1", DIMENSIONLESS),
        ("kg*m/s", (1, 1, -1, 0, 0, 0, 0)),               # momentum
        ("kg/m^3", (1, -3, 0, 0, 0, 0, 0)),               # density
        ("m s^-1", (0, 1, -1, 0, 0, 0, 0)),               # velocity
    ]
    for text, expected in cases:
        got = parse_units_string(text)
        if got != expected:
            print(f"FAIL units {text!r}: got {got}, want {expected}")
            return 1

    for unknown in ("parsec per fortnight", None):
        if parse_units_string(unknown) is not None:
            print(f"FAIL {unknown!r} must yield None, not a guess")
            return 1

    # the two spellings of one dimension are the whole point of accepting both
    if parse_units_string("kg m^2/s^2") != parse_units_string("[kg m^2 s^-2]"):
        print("FAIL slash and inline forms disagree")
        return 1

    energy = parse("Energy")
    if energy is None or energy.exponents != (1, 2, -2, 0, 0, 0, 0) or energy.components != 1:
        print(f"FAIL Energy key: {energy!r}")
        return 1

    area = parse("Area")
    if area is None or area.components != N_DIM:
        print(f"FAIL Area must carry nDim components: {area!r}")
        return 1

    # a modified key must not inherit its head's dimensions: density is not mass, irradiance is not energy
    for phrase, units in (("Mass|Density", "kg/m^3"), ("Energy|Flux", "kg/s^3"),
                          ("Volume|Flow", "m^3/s")):
        key = parse(phrase)
        if key is None:
            print(f"FAIL {phrase} does not resolve")
            return 1
        if check_vector(phrase, units):
            print(f"FAIL {phrase} rejected its own dimension {units}: {check_vector(phrase, units)}")
            return 1
    if parse("Mass|Density").exponents == parse("Mass").exponents:
        print("FAIL Mass|Density inherited Mass's dimensions instead of resolving as a phrase")
        return 1

    # operating envelopes are declared in real keys, so they must resolve and dimension-check
    if parse("Pressure") is None or parse("ThermalConductivity") is None:
        print("FAIL thermal/pressure keys missing from the registry")
        return 1
    if check_vector("Pressure", "kg/m/s^2"):
        print(f"FAIL Pressure must accept kg/m/s^2: {check_vector('Pressure', 'kg/m/s^2')}")
        return 1

    for units in ("kg m^2/s^2", "[kg m^2 s^-2]", "kg m^2 / s^2"):
        if check_vector("Energy", units):
            print(f"FAIL conformant Energy vector reported a finding for {units!r}")
            return 1

    mixed = check_vector("Energy", "kg m^2/s^-2")
    if not any(f.startswith("D104") for f in mixed):
        print(f"FAIL mixed unit forms must be reported, got {mixed}")
        return 1

    for name, units, code in (("Mass", "kg m^2/s^2", "D103"),        # kilograms on energy
                              ("Nonsense", "kg", "D101"),             # unknown key
                              ("Energy", "parsec", "D102")):          # unparseable units
        found = check_vector(name, units)
        if not found or not found[0].startswith(code):
            print(f"FAIL expected {code} for ({name!r}, {units!r}), got {found}")
            return 1

    if format_dimensions((1, 2, -2, 0, 0, 0, 0)) != "mass length^2/time^2":
        print(f"FAIL format_dimensions: {format_dimensions((1, 2, -2, 0, 0, 0, 0))!r}")
        return 1

    print("xdb_units: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())