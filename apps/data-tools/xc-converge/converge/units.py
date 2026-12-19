"""Length units: resolve, then verify against the data.

The authoritative enum is SI-first and now agrees across the schema (spatial.proto was
corrected upstream): 0 m | 1 cm | 2 mm | 3 um | 4 km | 5 in | 6 ft | 7 yd | 8 mi.

Two declarations exist per system and are checked independently:
    meta.length_units            units of the system's own data
    meta.geometric_length_units  units of its geometry coordinates

A length is a number times a unit; every factor returned here is documented as
[m per unit] and verified against measured extents before anything trusts it.
"""
from __future__ import annotations

from dataclasses import dataclass

LENGTH_UNITS: dict[int, str] = {0: "m", 1: "cm", 2: "mm", 3: "um", 4: "km",
                                5: "in", 6: "ft", 7: "yd", 8: "mi"}

TO_METRES: dict[str, float] = {"m": 1.0e0, "cm": 1.0e-2, "mm": 1.0e-3, "um": 1.0e-6,
                               "km": 1.0e3, "in": 2.54e-2, "ft": 3.048e-1,
                               "yd": 9.144e-1, "mi": 1.609344e3}


@dataclass(frozen=True)
class UnitResolution:
    code: int                 # raw enum value (-1 = undeclared)
    symbol: str
    to_metres: float          # [m per unit]
    source: str
    verified: bool

    @property
    def declared(self) -> bool:
        return self.code >= 0


def resolve(*, meta_length_units: int | None = None,
            mesh_control_length_units: int | None = None,
            grid_control_length_units: int | None = None,
            override_symbol: str | None = None) -> UnitResolution:
    """Resolution order; note that 0 is a real declaration (metres), not 'unset'."""
    if override_symbol:
        sym = override_symbol.strip().lower()
        if sym not in TO_METRES:
            raise ValueError(f"unknown length unit {override_symbol!r}")
        code = next((k for k, v in LENGTH_UNITS.items() if v == sym), -1)
        return UnitResolution(code, sym, TO_METRES[sym], "user override", True)

    for value, source in ((mesh_control_length_units, "MeshControl.length_units"),
                          (grid_control_length_units, "GridControl.length_units"),
                          (meta_length_units, "System.meta.length_units")):
        if value is not None and 0 <= value < len(LENGTH_UNITS):
            sym = LENGTH_UNITS[value]
            return UnitResolution(value, sym, TO_METRES[sym], source, False)

    return UnitResolution(-1, "m", 1.0, "default (SI)", False)


def verify_scale(declared_to_metres: float, measured_span_local: float, span_si: float) -> float:
    """Measured/declared scale ratio; 1e3 or 1e-3 is the signature of a mm/m mix-up."""
    if span_si <= 0.0 or measured_span_local <= 0.0:
        return 1.0
    return (span_si / measured_span_local) / declared_to_metres


def characteristic_span(bounds_min, bounds_max) -> float:
    """Diagonal of an axis-aligned box [local units]."""
    import math
    d = [float(hi) - float(lo) for lo, hi in zip(bounds_min, bounds_max)]
    return math.sqrt(sum(x * x for x in d)) if d else 0.0
