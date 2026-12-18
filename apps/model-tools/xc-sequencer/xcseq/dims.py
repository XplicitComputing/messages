"""
xcseq.dims -- dimensional analysis along the graph's property keys.

Every Vector64 in XC-Messages carries a unit string, and no other app in the deck checks those strings
*along dataflow*: modelqa audits a whole system, but it cannot say which connection is wrong. Here the
unit of evidence is a key, so a finding names the instruction that disagrees.

Two kinds of statement are made, and they are kept strictly apart:

  * **evidence** -- what the message actually declares (G301 unparseable, G302 one key at two
    dimensions, G303 equivalent spellings). Pure algebra on stored strings; no interpretation.
  * **convention** -- what a modifier stage is taken to mean (G304). `X|Gradient` is read as a spatial
    derivative of X. That reading is inferred from observed use (`grid_gradient`: AnyProperty ->
    AnyProperty|Gradient), so it is advisory and table-driven, never an error.
"""
from __future__ import annotations

from .ports import parse_pk
from .units import UnitsError, Unit, parse_units

# Modifier-stage semantics, expressed as unit multipliers so the vendored algebra does the work.
# Only stages with defensible meaning are listed; an unknown stage makes no claim at all rather than
# guessing. Extend this table -- it is data, not code.
STAGE_UNITS = {
    "Gradient": "1/m",     # d/d(length): grid_gradient turns AnyProperty into AnyProperty|Gradient
}


class Evidence:
    """One declared unit for one property key, with the instruction that declared it."""

    __slots__ = ("pk", "units", "path")

    def __init__(self, pk: str, units: str, path: str):
        self.pk, self.units, self.path = pk, units, path

    def __repr__(self) -> str:
        return f"Evidence({self.pk!r}, {self.units!r}, @{self.path})"


def key_units(graph) -> dict[str, list]:
    """Map property key -> every unit declaration for it in the system.

    Command.data vectors are the only place a key carries units; script Variables hold bare numbers,
    so they contribute no dimensional evidence and are deliberately ignored here.
    """
    out: dict[str, list] = {}
    for n in graph.commands():
        for v in n.command.data.data:
            if not v.name:
                continue
            out.setdefault(v.name, []).append(Evidence(v.name, v.units or "", n.ident.path))
    return out


def _parsed(units: str):
    """Parse a unit string, returning None when it cannot be read (caller reports G301)."""
    try:
        return parse_units(units)
    except UnitsError:
        return None


def expected_for_stages(base_unit: Unit, pk: str):
    """Dimensions implied for `pk` by its base key plus every recognised modifier stage.

    Returns None when the claim cannot be made honestly: no stages, an unrecognised stage, or a base
    unit that will not parse. Silence is preferable to a guess about someone's physics.
    """
    stages = parse_pk(pk)[1:]
    if not stages:
        return None
    expected = base_unit
    for stage in stages:
        mult = STAGE_UNITS.get(stage)
        if mult is None:
            return None                      # unknown modifier: no claim
        try:
            expected = expected * parse_units(mult)
        except UnitsError:                   # pragma: no cover - table is ours and well-formed
            return None
    return expected


def check_dimensions(graph) -> list:
    """G3xx -- dimensional consistency of the keys that carry data through the graph."""
    from .gates import Finding, SEV_ERROR, SEV_INFO, SEV_WARNING

    out: list[Finding] = []
    registry = key_units(graph)

    for pk, evidence in sorted(registry.items()):
        parsed: dict[str, Unit] = {}
        for ev in evidence:
            if not ev.units:
                continue                     # unannotated is common and legal; not a finding
            u = _parsed(ev.units)
            if u is None:
                out.append(Finding("G301", SEV_ERROR,
                                   f"unparseable units {ev.units!r} on key {pk!r}", ev.path))
                continue
            parsed[ev.units] = u

        # G302: one key, incompatible dimensions -- the finding that matters most here.
        # A flag rather than an early return: every conflicting pair is worth reporting once.
        distinct = list(parsed.items())
        conflict = False
        for i, (units_a, unit_a) in enumerate(distinct):
            for units_b, unit_b in distinct[i + 1:]:
                if not unit_a.is_consistent(unit_b):
                    conflict = True
                    ev = next(e for e in evidence if e.units == units_b)
                    out.append(Finding(
                        "G302", SEV_ERROR,
                        f"key {pk!r} declared as both {units_a!r} and {units_b!r} "
                        f"(different dimensions)", ev.path))

        # G303: same dimensions, different spelling -- informational aliasing (mirrors M303).
        # Only when nothing actually conflicts; a conflict already says what is wrong.
        if not conflict and len(parsed) > 1:
            spellings = sorted(parsed)
            out.append(Finding(
                "G303", SEV_INFO,
                f"key {pk!r} uses equivalent unit spellings: {', '.join(repr(s) for s in spellings)}",
                evidence[0].path))

        # G304: derived key vs its base quantity under the stage convention (advisory)
        stages = parse_pk(pk)[1:]
        if not stages:
            continue
        base = parse_pk(pk)[0]
        base_evidence = registry.get(base) or []
        base_unit = next((u for u in (_parsed(e.units) for e in base_evidence) if u), None)
        expected = expected_for_stages(base_unit, pk) if base_unit else None
        if expected is None:
            continue
        declared = next(((e, _parsed(e.units)) for e in evidence if e.units), (None, None))
        ev, got = declared
        if ev is not None and got is not None and not got.is_consistent(expected):
            out.append(Finding(
                "G304", SEV_WARNING,
                f"{pk!r} declared {ev.units!r} but its stages imply "
                f"{_fmt(expected)} (convention: {', '.join(sorted(set(stages)))})",
                ev.path))
    return out


def _fmt(unit: Unit) -> str:
    """Render a Unit's dimensions readably, e.g. 'm^2/s' or 'dimensionless'."""
    if unit.is_dimensionless:
        return "dimensionless"
    pos = [f"{k}" if v == 1 else f"{k}^{int(v)}" for k, v in sorted(unit.dims.items()) if v > 0]
    neg = [f"{k}" if v == -1 else f"{k}^{abs(int(v))}" for k, v in sorted(unit.dims.items()) if v < 0]
    expr = " ".join(pos) or "1"
    return f"{expr}/{' '.join(neg)}" if neg else expr
