"""Dimensional unit parsing for fatigue quantities.

All computation is SI (stress in Pa, time in s). A file's ``units`` string
is parsed against an explicit table -- never guessed. Ambiguities are
rejected rather than resolved silently: 'ms' means milliseconds (time),
never metre-seconds; a stress history must carry a pressure unit.
"""
from __future__ import annotations

# dimension -> {unit string: factor to SI}
_TABLE: dict[str, dict[str, float]] = {
    "stress": {
        "Pa": 1.0,
        "kPa": 1e3,
        "MPa": 1e6,
        "GPa": 1e9,
        "psi": 6894.757293168,
        "ksi": 6894757.293168,
    },
    "time": {
        "ms": 1e-3,
        "s": 1.0,
        "sec": 1.0,
        "min": 60.0,
        "h": 3600.0,
        "hr": 3600.0,
    },
    "strain": {
        "": 1.0,
        "dimensionless": 1.0,
        "microstrain": 1e-6,
        "ue": 1e-6,
    },
}

# Reverse lookup: unit string -> (dimension, factor). Unit strings are
# case-sensitive on purpose ('Pa' != 'pa'); unknown spellings are errors.
_LOOKUP: dict[str, tuple[str, float]] = {
    u: (dim, f) for dim, table in _TABLE.items() for u, f in table.items()
}


class UnitsError(ValueError):
    """Raised when a unit string is unknown or dimensionally incompatible."""


def parse_units(units: str) -> tuple[str, float]:
    """Return (dimension, factor_to_SI) for a unit string."""
    key = units.strip()
    if key not in _LOOKUP:
        raise UnitsError(
            f"unknown unit {units!r}; known: {', '.join(sorted(_LOOKUP))}"
        )
    return _LOOKUP[key]


def to_si(value: float, units: str, dimension: str) -> float:
    """Convert ``value`` in ``units`` to SI; require the given dimension."""
    dim, factor = parse_units(units)
    if dim != dimension:
        raise UnitsError(
            f"unit {units!r} is {dim}, not {dimension}; refusing to guess"
        )
    return value * factor


def require_dimension(units: str, dimension: str) -> float:
    """Return the SI factor for ``units`` after checking its dimension."""
    dim, factor = parse_units(units)
    if dim != dimension:
        raise UnitsError(
            f"unit {units!r} is {dim}, not {dimension}; refusing to guess"
        )
    return factor
