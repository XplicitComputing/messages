"""
xccopilot.schema_doc -- the fillable-field catalog, with units and plausibility.

The XC-Messages System message is deliberately open-ended (property-keys are
string literals), so an LLM populating it needs a *curated* view of which
fields are meaningful to fill, in what SI units, and within what physical
range. This module is that catalog: one table of well-known physical
constants/parameters with dimensions and plausibility bands, plus the field
paths through which values enter a System message.

Plausibility is dimensional analysis made operational: a proposed value is
checked against the band for its property key (SI units). A value outside the
band is not silently accepted -- it becomes a *question* for the user, because
a density of 1e9 kg/m^3 is almost certainly a unit slip (g/cm^3 entered as
kg/m^3), and that is exactly the class of error this layer exists to catch.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- #
#  physical constant / parameter table                                         #
#  key -> (SI units, low, high)   [all bands are generous: they gate unit     #
#                                  slips and typos, not exotic materials]      #
# --------------------------------------------------------------------------- #

PHYSICAL_CONSTANT_TABLE: dict[str, tuple[str, float, float]] = {
    # mass density [kg/m^3]: vacuum-ish gases ~1e-3, air 1.2, water 1e3,
    # solids up to osmium 2.35e4
    "rho": ("kg/m^3", 1e-3, 1e5),
    "density": ("kg/m^3", 1e-3, 1e5),
    "fluid_density": ("kg/m^3", 1e-3, 1e5),
    "solid_density": ("kg/m^3", 1e-3, 1e5),
    # dynamic viscosity [Pa*s]: gases ~1e-5, water 1e-3, glycerol ~1.5
    "mu": ("Pa*s", 1e-7, 1e4),
    "viscosity": ("Pa*s", 1e-7, 1e4),
    "dynamic_viscosity": ("Pa*s", 1e-7, 1e4),
    # kinematic viscosity [m^2/s]: gases ~1e-5, water ~1e-6
    "nu": ("m^2/s", 1e-8, 1e-2),
    "kinematic_viscosity": ("m^2/s", 1e-8, 1e-2),
    # specific heat [J/(kg*K)]: air ~1e3, water 4.2e3
    "cp": ("J/(kg*K)", 100.0, 2e4),
    "cv": ("J/(kg*K)", 100.0, 2e4),
    # thermal conductivity [W/(m*K)]: air ~0.025, water ~0.6, copper ~4e2
    "k": ("W/(m*K)", 1e-3, 1e4),
    "thermal_conductivity": ("W/(m*K)", 1e-3, 1e4),
    # gravity [m/s^2]
    "g": ("m/s^2", 0.0, 25.0),
    "gravity": ("m/s^2", 0.0, 25.0),
    # specific gas constant [J/(kg*K)]: air 287
    "R": ("J/(kg*K)", 100.0, 3e3),
    "gas_constant": ("J/(kg*K)", 100.0, 3e3),
    # temperature [K]
    "T0": ("K", 1.0, 1e5),
    "temperature": ("K", 1.0, 1e5),
    "T_ref": ("K", 1.0, 1e5),
    # pressure [Pa]
    "P0": ("Pa", 1e-6, 1e9),
    "pressure": ("Pa", 1e-6, 1e9),
    "P_ref": ("Pa", 1e-6, 1e9),
    # velocity [m/s]
    "U_inf": ("m/s", 1e-6, 1e4),
    "velocity": ("m/s", 1e-6, 1e4),
    "U_ref": ("m/s", 1e-6, 1e4),
    # Reynolds number [-]: gate for unit slips only
    "Re": ("-", 1.0, 1e9),
    "reynolds_number": ("-", 1.0, 1e9),
    # length scale [m]
    "L_ref": ("m", 1e-6, 1e6),
    "characteristic_length": ("m", 1e-6, 1e6),
    # time step / duration [s]
    "dt": ("s", 1e-9, 1e6),
    "t_end": ("s", 1e-9, 1e7),
    # diffusivity [m^2/s]
    "D": ("m^2/s", 1e-10, 1.0),
    "diffusivity": ("m^2/s", 1e-10, 1.0),
}

# generic band for user-defined doubles with no known key: finite and sane
GENERIC_DOUBLE_UNITS = "SI"
GENERIC_DOUBLE_BAND = (1e-30, 1e30)

LENGTH_UNIT_NAMES = ("mm", "cm", "m", "km", "in", "ft", "yd", "mi")
LENGTH_UNIT_FACTORS = {  # local unit -> meters (SI)
    "mm": 1e-3, "cm": 1e-2, "m": 1.0, "km": 1e3,
    "in": 0.0254, "ft": 0.3048, "yd": 0.9144, "mi": 1609.344,
}
SI_LENGTH_UNITS = LENGTH_UNIT_NAMES.index("m")   # enum of meters: the SI default


@dataclass(frozen=True)
class FieldSpec:
    """One fillable field path in a System message."""
    path: str            # dotted path, e.g. "variables.double.<name>"
    kind: str            # double | string | bool | int | list_str
    units: str           # SI units (or "-" for dimensionless / n/a)
    description: str
    band: tuple[float, float] = field(default=GENERIC_DOUBLE_BAND)


# the catalog the LLM sees. Paths with a <name> placeholder are open-ended:
# the name is chosen by the model from the brief's context.
FILLABLE_FIELDS: list[FieldSpec] = [
    FieldSpec("meta.length_units", "int", "-",
              "length unit of the system, enum 0-7 (mm cm m km in ft yd mi); "
              "defaults to meters (2) when undeclared -- fill only if the brief says otherwise"),
    FieldSpec("model.<name>.dofs", "list_str", "-",
              "degrees of freedom carried by the model, e.g. [u, v, p] for incompressible flow"),
    FieldSpec("model.<name>.algorithms", "list_str", "-",
              "ordered algorithm names implementing the model (solver-side symbols)"),
    FieldSpec("variables.double.<name>", "double", "SI",
              "scalar physical parameter (density, viscosity, reference state, ...); SI units"),
    FieldSpec("variables.string.<name>", "string", "-",
              "named string parameter (material name, turbulence model id, ...)"),
    FieldSpec("variables.bool.<name>", "bool", "-",
              "named boolean switch (e.g. gravity on/off)"),
    FieldSpec("physical_constants.<pk>", "double", "SI",
              "physics property-key with a uniform value across the system; SI units"),
]


def _lookup(key: str) -> tuple[str, float, float] | None:
    """Case-insensitive table lookup for a property key."""
    if key in PHYSICAL_CONSTANT_TABLE:
        return PHYSICAL_CONSTANT_TABLE[key]
    low = key.lower()
    for k, v in PHYSICAL_CONSTANT_TABLE.items():
        if k.lower() == low:
            return v
    return None


def plausibility(key: str, value: float) -> tuple[bool, str]:
    """Dimensional-plausibility gate for a proposed physical value.

    Returns (ok, units). Unknown keys fall back to the generic band; NaN and
    infinities are always rejected. The message names the expected SI units so
    a unit slip is self-explaining when it becomes a user question.
    """
    if not math.isfinite(value):
        return False, "value must be finite"
    hit = _lookup(key)
    if hit is None:
        units, lo, hi = GENERIC_DOUBLE_UNITS, *GENERIC_DOUBLE_BAND
    else:
        units, lo, hi = hit
    if not (lo <= value <= hi):
        return False, f"{value:g} outside plausible band [{lo:g}, {hi:g}] for '{key}' ({units})"
    return True, units


def catalog_text() -> str:
    """Compact rendering of the fillable-field catalog for LLM prompts."""
    lines = [f"- {s.path} : {s.kind} [{s.units}] -- {s.description}" for s in FILLABLE_FIELDS]
    known = ", ".join(sorted(PHYSICAL_CONSTANT_TABLE))
    lines.append(f"known property keys (SI): {known}")
    return "\n".join(lines)
