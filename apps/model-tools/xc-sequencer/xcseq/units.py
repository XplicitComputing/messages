"""
xcseq.units -- unit parsing and dimensional analysis for XC-Messages graphs.

Vendored from apps/data-review/xc-fieldlab/xclab/units.py (identical to xc-viz's copy), which tracks
the current 0-8 length-unit enum; the older xcmq variant still documents 0-7. House precedent is to
vendor rather than import across apps, so each app carries its own copy -- regenerate from the source
above if that one changes.

XC-Messages carries physical units as string literals (see vector.proto,
field 'units', e.g. "kg m s^2") and geometric length units as an enumeration
(0-8: m, cm, mm, um, km, in, ft, yd, mi; see spatial.proto). This module turns
those conventions into first-class objects for dimensional analysis:

    >>> u = parse_units("kg m / s^2")
    >>> u.is_consistent(parse_units("N"))
    True
    >>> parse_units("atm").conversion_to(parse_units("Pa"))
    101325.0

A unit is a coefficient times a product of SI base quantities raised to
(possibly fractional) powers. Dimensional analysis is multiplicative: there
is no addition or subtraction of units.

Grammar (left to right, whitespace = implicit multiplication):
    expr   := term (('*' | '/') term)*
    term   := factor+                    # implicit product
    factor := atom ['^' number]
    atom   := number | '(' expr ')' | symbol
    symbol := [prefix] base | derived name     # longest match wins

SI convention is honored: "ms" parses as millisecond (a space is required
for meter-second, i.e. "m s"); "kg" is the kilogram; "mm" is millimeter.
"""

from __future__ import annotations

import math
import re

# --------------------------------------------------------------------------- #
#  errors                                                                      #
# --------------------------------------------------------------------------- #


class UnitsError(ValueError):
    """Malformed unit expression."""


class UnitsInconsistencyError(UnitsError):
    """Two units that are not dimensionally compatible were combined."""


# --------------------------------------------------------------------------- #
#  the Unit object                                                             #
# --------------------------------------------------------------------------- #

SI_BASES = ("m", "kg", "s", "K", "A", "mol", "cd")  # SI base quantities, canonical order


class Unit:
    """A physical unit: coefficient * product of SI base quantities.

    factor : float   -- conversion coefficient to the implied SI unit
    dims   : dict    -- {base quantity symbol: exponent} (zeros removed)
    """

    __slots__ = ("factor", "dims")

    def __init__(self, factor: float = 1.0, dims: dict | None = None):
        self.factor = float(factor)
        d = {}
        for k, v in (dims or {}).items():
            if abs(v) > 1e-15:
                d[k] = float(v)
        self.dims = d

    # -- algebra ---------------------------------------------------------- #

    def __mul__(self, other: "Unit") -> "Unit":
        dims = dict(self.dims)
        for k, v in other.dims.items():
            dims[k] = dims.get(k, 0.0) + v
        return Unit(self.factor * other.factor, dims)

    def __truediv__(self, other: "Unit") -> "Unit":
        dims = dict(self.dims)
        for k, v in other.dims.items():
            dims[k] = dims.get(k, 0.0) - v
        return Unit(self.factor / other.factor, dims)

    def __pow__(self, exp: float) -> "Unit":
        if not isinstance(exp, (int, float)):
            raise UnitsError(f"unit exponent must be numeric, got {exp!r}")
        return Unit(self.factor ** float(exp), {k: v * float(exp) for k, v in self.dims.items()})

    # -- dimensional analysis --------------------------------------------- #

    @property
    def is_dimensionless(self) -> bool:
        return not self.dims

    def is_consistent(self, other: "Unit", tol: float = 1e-9) -> bool:
        """True when both units share the same physical dimensions."""
        keys = set(self.dims) | set(other.dims)
        return all(abs(self.dims.get(k, 0.0) - other.dims.get(k, 0.0)) <= tol for k in keys)

    def conversion_to(self, other: "Unit") -> float:
        """Factor f such that value_in_other = f * value_in_self.

        Raises UnitsInconsistencyError when the dimensions differ.
        """
        if not self.is_consistent(other):
            raise UnitsInconsistencyError(
                f"inconsistent units: {self.to_string()} vs {other.to_string()}"
            )
        return self.factor / other.factor

    # -- presentation ------------------------------------------------------- #

    def dimension_string(self) -> str:
        """Bracketed dimension, e.g. '[kg m s^-2]' or '[-]' for dimensionless."""
        if not self.dims:
            return "[-]"
        parts = []
        for k in SI_BASES:
            v = self.dims.get(k, 0.0)
            if abs(v) > 1e-15:
                parts.append(k if abs(v - 1.0) < 1e-15 else f"{k}^{_fmt_exp(v)}")
        for k in sorted(set(self.dims) - set(SI_BASES)):  # non-SI bases, if ever
            v = self.dims[k]
            parts.append(k if abs(v - 1.0) < 1e-15 else f"{k}^{_fmt_exp(v)}")
        return "[" + " ".join(parts) + "]"

    def to_string(self) -> str:
        """Canonical string; prefers a known symbol name when it matches exactly."""
        for name, u in _SYMBOLS.items():  # exact (factor, dims) match -> standard name
            if u.factor == self.factor and u.dims == self.dims:
                return name
        s = f"{_fmt_num(self.factor)}".strip()
        for k in SI_BASES:
            v = self.dims.get(k, 0.0)
            if abs(v) > 1e-15:
                s += (" " if s else "") + (k if abs(v - 1.0) < 1e-15 else f"{k}^{_fmt_exp(v)}")
        return s or "1"

    def __repr__(self) -> str:
        return f"Unit({self.to_string()})"

    def __eq__(self, other) -> bool:
        return isinstance(other, Unit) and self.factor == other.factor and self.dims == other.dims


def _fmt_num(x: float) -> str:
    s = f"{x:g}"
    return s


def _fmt_exp(v: float) -> str:
    return str(int(v)) if abs(v - round(v)) < 1e-12 else f"{v:g}"


# --------------------------------------------------------------------------- #
#  symbol table                                                                #
# --------------------------------------------------------------------------- #

# SI decimal prefixes (exact powers of ten)
_PREFIXES = {
    "Y": 1e24, "Z": 1e21, "E": 1e18, "P": 1e15, "T": 1e12, "G": 1e9,
    "k": 1e3, "h": 1e2, "da": 1e1, "d": 1e-1, "c": 1e-2, "m": 1e-3,
    "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18, "z": 1e-21, "y": 1e-24,
}

# base quantities (factor to SI, dims in SI bases)
_BASES = {
    "m":   (1.0, {"m": 1}),
    "kg":  (1.0, {"kg": 1}),
    "g":   (1e-3, {"kg": 1}),
    "s":   (1.0, {"s": 1}),
    "K":   (1.0, {"K": 1}),
    "A":   (1.0, {"A": 1}),
    "mol": (1.0, {"mol": 1}),
    "cd":  (1.0, {"cd": 1}),
}

# derived and non-SI units (exact conversion factors where defined)
_DERIVED = {
    # mechanics
    "N":   (1.0, {"kg": 1, "m": 1, "s": -2}),
    "dyn": (1e-5, {"kg": 1, "m": 1, "s": -2}),
    "lbf": (4.4482216152605, {"kg": 1, "m": 1, "s": -2}),
    "Pa":  (1.0, {"kg": 1, "m": -1, "s": -2}),
    "bar": (1e5, {"kg": 1, "m": -1, "s": -2}),
    "atm": (101325.0, {"kg": 1, "m": -1, "s": -2}),
    "psi": (6894.757293168361, {"kg": 1, "m": -1, "s": -2}),
    "J":   (1.0, {"kg": 1, "m": 2, "s": -2}),
    "eV":  (1.602176634e-19, {"kg": 1, "m": 2, "s": -2}),
    "cal": (4.184, {"kg": 1, "m": 2, "s": -2}),
    "BTU": (1055.05585262, {"kg": 1, "m": 2, "s": -2}),
    "W":   (1.0, {"kg": 1, "m": 2, "s": -3}),
    "hp":  (745.6998715822702, {"kg": 1, "m": 2, "s": -3}),
    # electromagnetism
    "C":   (1.0, {"A": 1, "s": 1}),
    "V":   (1.0, {"kg": 1, "m": 2, "s": -3, "A": -1}),
    "F":   (1.0, {"kg": -1, "m": -2, "s": 4, "A": 2}),
    # frequency / angle / solid angle
    "Hz":  (1.0, {"s": -1}),
    "rad": (1.0, {}),
    "deg": (math.pi / 180.0, {}),
    "sr":  (1.0, {}),
    # length (non-SI)
    "in":       (0.0254, {"m": 1}),
    "ft":       (0.3048, {"m": 1}),
    "yd":       (0.9144, {"m": 1}),
    "mi":       (1609.344, {"m": 1}),
    "nmi":      (1852.0, {"m": 1}),
    "angstrom": (1e-10, {"m": 1}),
    # mass
    "lb":    (0.45359237, {"kg": 1}),
    "oz":    (0.45359237 / 16.0, {"kg": 1}),
    "tonne": (1e3, {"kg": 1}),
    # volume
    "L": (1e-3, {"m": 3}),
    "l": (1e-3, {"m": 3}),
    # time
    "min":  (60.0, {"s": 1}),
    "hr":   (3600.0, {"s": 1}),
    "hour": (3600.0, {"s": 1}),
    # velocity
    "mph":  (0.44704, {"m": 1, "s": -1}),
    "knot": (1852.0 / 3600.0, {"m": 1, "s": -1}),
}

# derived units for which prefixed forms are common in engineering practice
_PREFIXABLE_DERIVED = ("N", "Pa", "J", "W", "V", "F", "Hz", "C", "L")


def _build_symbols() -> dict:
    """Assemble the master symbol table: bases, derived names, prefix composites."""
    syms = {}
    for name, (f, d) in _BASES.items():
        syms[name] = Unit(f, d)
    for name, (f, d) in _DERIVED.items():
        syms[name] = Unit(f, d)
    prefixable = {**_BASES, **{k: _DERIVED[k] for k in _PREFIXABLE_DERIVED}}
    for pname, pf in _PREFIXES.items():
        for bname, (bf, bd) in prefixable.items():
            syms[pname + bname] = Unit(pf * bf, bd)
    return syms


_SYMBOLS = _build_symbols()
# longest symbol first so "min" beats "m", "mm" beats "m", etc.
_SYMBOL_KEYS = sorted(_SYMBOLS, key=len, reverse=True)
_NUM_RE = re.compile(r"\s*([+-]?(?:\d+\.?\d*|\.\d+))(?:[eE][+-]?\d+)?")


# --------------------------------------------------------------------------- #
#  parser                                                                      #
# --------------------------------------------------------------------------- #


class _Parser:
    def __init__(self, text: str):
        self.t = text.replace("\u00b5", "u")  # micro sign -> 'u'
        self.i = 0
        self.n = len(self.t)

    def peek(self) -> str:
        return self.t[self.i] if self.i < self.n else ""

    def skip_ws(self):
        while self.i < self.n and self.t[self.i].isspace():
            self.i += 1

    def parse(self) -> Unit:
        u = self.parse_expr()
        self.skip_ws()
        if self.i < self.n:
            raise UnitsError(f"unexpected {self.t[self.i:]!r} in unit expression")
        return u

    def parse_expr(self) -> Unit:
        u = self.parse_term()
        while True:
            save = self.i
            self.skip_ws()
            c = self.peek()
            if c == "*":
                self.i += 1
                u = u * self.parse_term()
            elif c == "/":
                self.i += 1
                u = u / self.parse_term()
            else:
                self.i = save
                break
        return u

    def parse_term(self) -> Unit:
        """Implicit product: a run of factors with no explicit operator."""
        u = Unit()  # multiplicative identity
        while True:
            save = self.i
            self.skip_ws()
            c = self.peek()
            if c == "" or c in "*/^)":
                self.i = save
                break
            u = u * self.parse_factor()
        return u

    def parse_factor(self) -> Unit:
        a = self.parse_atom()
        self.skip_ws()
        if self.peek() == "^":
            self.i += 1
            e = self.parse_number(require=True)
            return a ** e
        return a

    def parse_atom(self) -> Unit:
        self.skip_ws()
        c = self.peek()
        if c == "":
            raise UnitsError("unexpected end of unit expression")
        if c == "(":
            self.i += 1
            u = self.parse_expr()
            self.skip_ws()
            if self.peek() != ")":
                raise UnitsError("missing ')' in unit expression")
            self.i += 1
            return u
        if c.isdigit() or c == ".":
            return Unit(self.parse_number(require=True))
        # symbol: longest match from the master table
        for key in _SYMBOL_KEYS:
            if self.t.startswith(key, self.i):
                # a bare prefix (e.g. 'k') is only valid when it formed a composite;
                # single-char prefixes never appear alone in _SYMBOLS, so this is safe.
                self.i += len(key)
                return _SYMBOLS[key]
        raise UnitsError(f"unknown unit symbol at {self.t[self.i:]!r}")

    def parse_number(self, require: bool = False) -> float:
        m = _NUM_RE.match(self.t, self.i)
        if not m:
            if require:
                raise UnitsError(f"expected a number at {self.t[self.i:]!r}")
            return 1.0
        self.i = m.end()
        return float(m.group(0).strip())


def parse_units(expr: str | None) -> Unit:
    """Parse an XC-Messages unit string literal into a Unit.

    Empty or None yields the dimensionless unit.
    """
    if expr is None or not str(expr).strip():
        return Unit()
    return _Parser(str(expr)).parse()


# --------------------------------------------------------------------------- #
#  geometric length units (spatial.proto enumeration 0-8)                      #
# --------------------------------------------------------------------------- #

LENGTH_UNIT_NAMES = ("m", "cm", "mm", "um", "km", "in", "ft", "yd", "mi")
LENGTH_UNIT_METERS = (1.0, 1e-2, 1e-3, 1e-6, 1e3, 0.0254, 0.3048, 0.9144, 1609.344)


def meters_per_length_unit(enum: int) -> float:
    """SI meters per local geometric unit, for the spatial.proto enumeration.

    0-8: m, cm, mm, um, km, in, ft, yd, mi (as defined in common/space.hpp).
    The default (0) is SI meters, matching proto3's zero value.
    """
    if not isinstance(enum, int) or not (0 <= enum < len(LENGTH_UNIT_NAMES)):
        raise UnitsError(f"length_units enum out of range 0-8: {enum!r}")
    return LENGTH_UNIT_METERS[enum]


def length_unit_name(enum: int) -> str:
    if not (0 <= enum < len(LENGTH_UNIT_NAMES)):
        raise UnitsError(f"length_units enum out of range 0-8: {enum!r}")
    return LENGTH_UNIT_NAMES[enum]