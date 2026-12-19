"""Property keys: the PROPERTY|MODIFIER|... phrase used everywhere in XC data.

A key is one PROPERTY plus an ordered list of MODIFIERs; serialize() joins them with '|',
which is both Vector64.name and the .xco file name Data::save writes.

Three facts only property.cpp can give, all encoded here:
  1. The SERIALIZED name is the first constructor argument and sometimes differs from the
     C++ symbol: SignedDistance -> "Distance", MisesStress -> "VonMisesStress", and the
     NC variants carry parentheses.  Files are named by PropertyKey::name().
  2. dimExponent drives component count: Area has 1 and stores three components per node,
     CauchyStress/SmallStrain have 2 (tensors), scalars have 0 -- so components = nDim^d.
  3. Units{mass, length, time, current, temperature, amount, intensity} in METRIC_MKS.

Divergences from textbook dimensions are classified, never silently rewritten:
  INTENTIONAL  a deliberate xcompute convention        -> no finding
  NOTED        documented quirk, settled by decision   -> no finding
  CORRECTIONS  wrong upstream with a fix pending       -> reported (U108)
REGISTRY stays faithful to what the server writes, so files validate against reality.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# serialized name -> (dimension exponents, dimExponent)
REGISTRY: dict[str, tuple[tuple[int, ...], int]] = {
    # generic placeholders (dimensionless)
    "AnyProperty": ((0,) * 7, 0), "Random": ((0,) * 7, 0), "UnknownProperty": ((0,) * 7, 0),
    "TestProperty": ((0,) * 7, 0), "Objective": ((0,) * 7, 0), "Adjoint": ((0,) * 7, 0),
    "Safety": ((0,) * 7, 0),

    # geometric
    "Area": ((0, 2, 0, 0, 0, 0, 0), 1),
    "Radial": ((0, 1, 0, 0, 0, 0, 0), 1),
    "Length": ((0, 1, 0, 0, 0, 0, 0), 0),
    "Position": ((0, 1, 0, 0, 0, 0, 0), 1),
    "Distance": ((0, 1, 0, 0, 0, 0, 0), 0),                       # C++ symbol: SignedDistance
    "Volume": ((0, 3, 0, 0, 0, 0, 0), 0),
    "Curvature": ((0,) * 7, 0),                                   # INTENTIONAL
    "Element": ((0,) * 7, 0), "Feature": ((0,) * 7, 0), "Quality": ((0,) * 7, 0),
    "Topology": ((1, 0, 0, 0, 0, 0, 0), 0),                       # CORRECTIONS: unitless

    # kinematic
    "Acceleration": ((0, 1, -2, 0, 0, 0, 0), 1),
    "Displacement": ((0, 1, 0, 0, 0, 0, 0), 1),
    "Mass": ((1, 0, 0, 0, 0, 0, 0), 0),
    "Momentum": ((1, 1, -1, 0, 0, 0, 0), 1),
    "Traction": ((1, -1, -2, 0, 0, 0, 0), 1),                     # stress-like
    "Velocity": ((0, 1, -1, 0, 0, 0, 0), 1),
    "Force": ((1, 1, -2, 0, 0, 0, 0), 1),

    # thermodynamic
    "Energy": ((1, 2, -2, 0, 0, 0, 0), 0),
    "Heat": ((1, 2, -2, 0, 0, 0, 0), 0),
    "InternalEnergy": ((1, 2, -2, 0, 0, 0, 0), 0),
    "KineticEnergy": ((1, 2, -2, 0, 0, 0, 0), 0),
    "MolarMass": ((1, 0, 0, 0, 0, -1, 0), 0),
    "Pressure": ((1, -1, -2, 0, 0, 0, 0), 0),
    "Temperature": ((0, 0, 0, 0, 1, 0, 0), 0),
    "Enthalpy": ((1, 2, -2, 0, 0, 0, 0), 0),
    "Entropy": ((1, 2, -2, 0, -1, 0, 0), 0),
    "CFL": ((0,) * 7, 0),
    "SpecificHeat": ((0, 2, -2, 0, -1, 0, 0), 0),
    "SpeedOfSound": ((0, 1, -1, 0, 0, 0, 0), 0),
    "Mach": ((0,) * 7, 0),
    "Time": ((0, 0, 1, 0, 0, 0, 0), 0),

    # mechanic
    "BulkModulus": ((1, -1, -2, 0, 0, 0, 0), 0),
    "CauchyStress": ((1, -1, -2, 0, 0, 0, 0), 2),                 # tensor
    "HeatTransfer": ((1, -1, -3, 0, -1, 0, 0), 0),
    "LameLambda": ((1, -1, -2, 0, 0, 0, 0), 0),
    "VonMisesStress": ((1, -1, -2, 0, 0, 0, 0), 0),               # C++ symbol: MisesStress
    "YieldStress": ((1, -1, -2, 0, 0, 0, 0), 0),
    "PoissonRatio": ((0,) * 7, 0),
    "ShearModulus": ((1, -1, -2, 0, 0, 0, 0), 0),
    "SmallStrain": ((0,) * 7, 2),                                 # tensor
    "ThermalConductivity": ((1, -1, -3, 0, -1, 0, 0), 0),
    "ThermalExpansion": ((0, 0, 0, 0, -1, 0, 0), 0),
    "YoungsModulus": ((1, -1, -2, 0, 0, 0, 0), 0),
    "Stiffness": ((1, 0, -2, 0, 0, 0, 0), 1),                     # N/m = kg/s^2

    # numeric
    "Coefficient": ((0,) * 7, 0),                                 # also a MODIFIER name
    "Distribution": ((0, -6, 3, 0, 0, 1, 0), 3),                  # NOTED
    "Impedance": ((0,) * 7, 0), "Resistance": ((0,) * 7, 0),
    "Capacitance": ((0,) * 7, 0), "Inductance": ((0,) * 7, 0), "Impulse": ((0,) * 7, 0),

    # fluidic / transport
    "DiffusionCoefficient": ((0, 2, -1, 0, 0, 0, 0), 0),
    "DiffusionMass": ((0, 0, -1, 0, 0, 0, 0), 0),
    "KinematicViscosity": ((0, 2, -1, 0, 0, 0, 0), 0),
    "SutherlandTemperature": ((0, 0, 0, 0, 1, 0, 0), 0),
    "TimeConstant": ((0,) * 7, 0),
    "TurbulentFrequency": ((1, 0, 1, 0, 0, 0, 0), 0),             # CORRECTIONS: [1/s]
    "TurbulentFrequency(NC)": ((0, 0, 1, 0, 0, 0, 0), 0),         # NOTED
    "TurbulentKineticEnergy": ((2, -1, -2, 0, 0, 0, 0), 0),       # CORRECTIONS: [m^2/s^2]
    "TurbulentKineticEnergyDissipation": ((2, -1, -3, 0, 0, 0, 0), 0),   # CORRECTIONS
    "TurbulentKineticEnergyDissipation(NC)": ((1, -1, -3, 0, 0, 0, 0), 0),   # NOTED
    "TurbulentKineticEnergy(NC)": ((1, -1, -2, 0, 0, 0, 0), 0),             # NOTED
    "TurbulentViscosity": ((1, -1, -1, 0, 0, 0, 0), 0),
    "TurbulentIntensity": ((0,) * 7, 0),
    "Viscosity": ((1, -1, -1, 0, 0, 0, 0), 0),
    "Vorticity": ((0, 0, -1, 0, 0, 0, 0), 0),
    "Reynolds": ((0,) * 7, 0),

    # electric / radiant
    "Charge": ((0, 0, 1, 1, 0, 0, 0), 0),
    "Voltage": ((1, 2, -3, -1, 0, 0, 0), 0),                      # Energy / Charge
    "Permittivity": ((0,) * 7, 0), "Permeability": ((0,) * 7, 0),
    "Emissivity": ((0,) * 7, 0), "Absorptivity": ((0,) * 7, 0),
}

PROPERTIES = frozenset(REGISTRY)

MODIFIERS = frozenset("""
UnknownModifier AnyModifier TestModifier Count Density Net Size Real Imaginary Quality
Approx Exact Limit Residual Scratch Bias Number Amplitude Frequency Moment Numerator
Denominator Response Sensitivity Specific ConstantVolume ConstantPressure
Coefficient Equilibrium Ratio Reference Standard Total Stagnation Critical Static Dynamic
Molar Ambient Factor Margin Tensor Adjacency Assembly Normal Tangent Linear Angular
Filtered Gaussian Magnitude Max Mean Median Min Mode RMS Deviation Sum Fraction Fuel Oxidizer
Delta Divergence DT Flux Gradient Integral Sonic Cu""".split() + ["rl"])

# Deliberate xcompute conventions: no finding, and never "corrected".
INTENTIONAL = frozenset({"Curvature"})

# Settled by decision: documented once, then left alone.
NOTED = frozenset({
    "Distribution",                     # mol*s^3/m^6 with dimExponent 3
    "TurbulentFrequency(NC)",
    "TurbulentKineticEnergy(NC)",
    "TurbulentKineticEnergyDissipation(NC)",
})

# Wrong upstream, fix pending in patches/server-fixes.patch; reported as U108.
CORRECTIONS: dict[str, tuple[tuple[int, ...], str]] = {
    "TurbulentFrequency": ((0, 0, -1, 0, 0, 0, 0),
                           "a frequency is 1/s; the registration kg*s cannot be a frequency"),
    "TurbulentKineticEnergy": ((0, 2, -2, 0, 0, 0, 0),
                               "turbulent kinetic energy k has dimensions of velocity squared, m^2/s^2"),
    "TurbulentKineticEnergyDissipation": ((0, 2, -3, 0, 0, 0, 0),
                                          "dissipation rate epsilon is k^(3/2)/length, i.e. m^2/s^3"),
    "Topology": ((0,) * 7, "a topology is not a mass; it carries no dimensions"),
}

# Modifiers that change dimensions compose additively (Mass + Density = M L^-3).
MODIFIER_DIMENSIONS: dict[str, tuple[int, ...]] = {
    "Density": (0, -3, 0, 0, 0, 0, 0),      # per volume   [m^-3]
    "Specific": (-1, 0, 0, 0, 0, 0, 0),     # per mass     [kg^-1]
    "Molar": (0, 0, 0, 0, 0, -1, 0),        # per amount   [mol^-1]
}
DIMENSION_CHANGING = frozenset(MODIFIER_DIMENSIONS)
VECTOR_MODIFIERS = frozenset({"Normal", "Tangent", "Gradient", "Cu" + "rl"})
TENSOR_MODIFIERS = frozenset({"Tensor"})

# units.cpp spells current "I", not the SI symbol "A"; both are accepted on input.
_BASE = ["kg", "m", "s", "I", "K", "mol", "cd"]
_ALIASES = {"A": "I", "amp": "I", "candela": "cd"}


@dataclass(frozen=True)
class PropertyKey:
    phrase: str
    property_name: str | None
    modifiers: tuple[str, ...]

    @property
    def known(self) -> bool:
        return self.property_name in PROPERTIES and all(m in MODIFIERS for m in self.modifiers)

    @property
    def dimensions_confident(self) -> bool:
        return not (set(self.modifiers) - DIMENSION_CHANGING - VECTOR_MODIFIERS - TENSOR_MODIFIERS)

    def dimensions(self) -> tuple[int, ...] | None:
        entry = REGISTRY.get(self.property_name or "")
        if entry is None:
            return None
        base = entry[0]
        mods = set(self.modifiers)
        if (mods & DIMENSION_CHANGING) and not self.dimensions_confident:
            return None                      # refuse to guess rather than mislead
        return tuple(b + sum(MODIFIER_DIMENSIONS.get(m, (0,) * 7)[i] for m in mods)
                     for i, b in enumerate(base))

    def dim_exponent(self) -> int | None:
        entry = REGISTRY.get(self.property_name or "")
        return entry[1] if entry else None

    def units_string(self, bracketed: bool = False) -> str | None:
        d = self.dimensions()
        return None if d is None else format_dimensions(d, bracketed)

    def expected_components(self, ndim: int = 3) -> int | None:
        """components = nDim ** dimExponent (verified: Area stores 3 with d=1)."""
        d = self.dim_exponent()
        if d is None:
            return None
        mods = set(self.modifiers)
        if mods & TENSOR_MODIFIERS:
            d = max(d, 2)
        elif mods & VECTOR_MODIFIERS and d == 0:
            d = 1
        return ndim ** d


def format_dimensions(exps, bracketed: bool = False) -> str:
    """Render seven SI exponents in Units::getString style (I for current, no ^1)."""
    num, den = [], []
    for base, e in zip(_BASE, exps):
        if e > 0:
            num.append(base if abs(e) == 1 else f"{base}^{abs(e)}")
        elif e < 0:
            den.append(base if abs(e) == 1 else f"{base}^{abs(e)}")
    n, d = " ".join(num), " ".join(den)
    if len(num) > 1:
        n = f"({n})"
    if len(den) > 1:
        d = f"({d})"
    # explicit branches: a conditional expression here would bind the wrong way round
    if not num and not den:
        body = "[ ]"
    elif not den:
        body = n
    elif not num:
        body = f"1/{d}"
    else:
        body = f"{n}/{d}"
    return f"[{body}]" if bracketed and body != "[ ]" else body


def parse(phrase: str) -> PropertyKey:
    parts = [p.strip() for p in phrase.split("|") if p.strip()]
    if not parts:
        return PropertyKey(phrase, None, ())
    head, *tail = parts
    if head in MODIFIERS and head not in PROPERTIES:      # modifier-only key is legal
        return PropertyKey(phrase, None, tuple([head] + tail))
    return PropertyKey(phrase, head, tuple(tail))


def from_filename(path: str) -> PropertyKey | None:
    import os
    stem = os.path.basename(path)
    if stem.endswith(".xco"):
        stem = stem[: -len(".xco")]
    return parse(stem) if stem else None


def parse_units_string(text: str) -> tuple[int, ...] | None:
    """Parse Units::getString() or the bare file form; None rather than a wrong answer."""
    if text is None:
        return None
    s = text.strip().strip("[]")
    if not s:
        return (0,) * 7
    if s in {"1", "[ ]"}:
        return (0,) * 7
    if s.startswith("1/"):
        num, den = "", s[2:]
    else:
        num, _, den = s.partition("/")

    exps = [0] * 7
    for side, sign in ((num, 1), (den, -1)):
        side = side.strip().strip("()")
        if not side:
            continue
        for token in [t for t in re.split(r"[*\s]+", side) if t]:
            m = re.match(r"^([A-Za-z]+)(?:\^?(\d+))?$", token)
            if not m:
                return None
            base = _ALIASES.get(m.group(1), m.group(1))
            if base not in _BASE:
                return None
            exps[_BASE.index(base)] += sign * int(m.group(2) or 1)
    return tuple(exps)
