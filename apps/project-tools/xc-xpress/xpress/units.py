"""Unit strings: one parser, both notations.

Server output writes bracket notation ([m], [kg/mol], [ ]); other producers
write bare forms (K, m s^-1). Brackets are a dimension wrapper: [expr] is
expr and [ ] is dimensionless. A string that cannot be parsed raises UnitsError
— it is never coerced to a guess.
"""
from __future__ import annotations

import re

# Length-unit enum shared by Meta / MeshControl / GridControl / TreeControl /
# Record64 (common/space.h): 0-8. Geometric lengths stay in the declared unit;
# conversion to SI metres happens only through this table.
LENGTH_UNITS: dict[int, str] = {0: "m", 1: "cm", 2: "mm", 3: "um", 4: "km",
                                5: "in", 6: "ft", 7: "yd", 8: "mi"}
LENGTH_TO_M: dict[str, float] = {"m": 1.0, "cm": 1e-2, "mm": 1e-3, "um": 1e-6,
                                 "km": 1e3, "in": 0.0254, "ft": 0.3048,
                                 "yd": 0.9144, "mi": 1609.344}

_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d*)?|\.\d+)|([A-Za-z][A-Za-z0-9_]*|[*/^()+\-]))")


class UnitsError(ValueError):
    """Malformed unit expression."""


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise UnitsError(f"unexpected {text[pos:]!r} in unit expression")
        tokens.append(("num", m.group(1)) if m.group(1) else ("sym", m.group(2)))
        pos = m.end()
    return tokens


def parse_units(text: str) -> dict[str, int]:
    """Parse a unit string to dimension exponents, e.g. 'kg/(m s^3 K)'.

    Returns {} for dimensionless ('[ ]', 'unitless', ''). Raises UnitsError on
    anything malformed or containing an unknown bare token handled as a symbol
    is fine — symbols are dimensions by name; only syntax errors raise.
    """
    if text is None:
        return {}
    t = text.strip()
    if t in ("", "[ ]", "[]", "unitless", "dimensionless"):
        return {}
    if t.startswith("[") and t.endswith("]"):
        inner = t[1:-1].strip()
        if not inner:
            return {}
        t = inner
    tokens = _tokenize(t)
    pos = 0

    def peek() -> tuple[str, str] | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> tuple[str, str]:
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        return tok

    def parse_factor() -> dict[str, int]:
        nonlocal pos
        tok = peek()
        if tok is None:
            raise UnitsError("unexpected end of unit expression")
        if tok == ("sym", "("):
            take()
            dims = parse_expr()
            if peek() != ("sym", ")"):
                raise UnitsError("missing ')' in unit expression")
            take()
            return dims
        if tok[0] == "num":
            # A bare number is a scale factor, not a dimension.
            take()
            return {}
        if tok[0] == "sym" and tok[1] not in ("*", "/", "^", ")"):
            name = take()[1]
            dims: dict[str, int] = {name: 1}
            if peek() == ("sym", "^"):
                take()
                sign = 1
                if peek() in (("sym", "+"), ("sym", "-")):
                    sign = -1 if take()[1] == "-" else 1
                num = peek()
                if num is None or num[0] != "num":
                    raise UnitsError(f"missing exponent after '^{name}'")
                dims = {name: int(float(take()[1])) * sign}
            return dims
        raise UnitsError(f"unexpected token {tok[1]!r} in unit expression")

    def parse_term() -> dict[str, int]:
        dims = parse_factor()
        while peek() and peek()[0] == "sym" and peek()[1] not in ("*", "/", ")"):
            # Juxtaposition is multiplication: 'm s^-1', 'kg/mol' handled by '/'.
            nxt = parse_factor()
            for k, v in nxt.items():
                dims[k] = dims.get(k, 0) + v
        return dims

    def parse_expr() -> dict[str, int]:
        dims = parse_term()
        while peek() and peek()[1] in ("*", "/"):
            op = take()[1]
            nxt = parse_term()
            for k, v in nxt.items():
                dims[k] = dims.get(k, 0) + (v if op == "*" else -v)
        return {k: v for k, v in dims.items() if v != 0}

    result = parse_expr()
    if pos != len(tokens):
        raise UnitsError(f"trailing tokens in unit expression {text!r}")
    return result
