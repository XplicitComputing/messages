"""Mean-stress correction and Miner damage accumulation.

All stresses in Pa (SI). A cycle's amplitude Sa = range/2 and mean Sm are
mapped to an equivalent fully-reversed amplitude, looked up on the S-N
curve, and accumulated as D = sum(n_i / N_i) per block. ``repeats`` scales
a recorded block to a service block; ``scatter`` divides life (a safety
factor applied explicitly, never hidden). Cycles whose corrected stress is
outside the curve return None from the lookup and are reported as
unassessable instead of silently dropped.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from .rainflow import Cycle, rainflow_count

LifeFn = Callable[[float], "float | None"]

METHODS = ("none", "goodman", "gerber", "walker")


def correct_amplitude(
    sa: float,
    sm: float,
    method: str = "goodman",
    su: float | None = None,
    gamma: float = 0.5,
) -> float | None:
    """Equivalent fully-reversed amplitude for (Sa, Sm).

    Returns None when the correction is undefined (mean at/above ultimate
    for Goodman/Gerber; non-positive Smax for Walker). 'none' passes Sa
    through unchanged.
    """
    if method == "none":
        return sa
    if method in ("goodman", "gerber"):
        if su is None or su <= 0:
            raise ValueError(f"{method} correction requires ultimate strength Su > 0")
        if sm >= su:
            return None
        if method == "goodman":
            return sa / (1.0 - sm / su)
        return sa / (1.0 - (sm / su) ** 2)
    if method == "walker":
        smax = sm + sa
        if smax <= 0:
            return None
        return smax ** (1.0 - gamma) * sa**gamma
    raise ValueError(f"unknown mean-stress method: {method!r}")


@dataclass
class DamageResult:
    damage_per_block: float
    life_blocks: float  # inf when damage is zero; None if unassessable cycles exist
    spectrum: list[Cycle] = field(default_factory=list)
    unassessable: int = 0
    repeats: float = 1.0
    scatter: float = 1.0

    @property
    def assessable(self) -> bool:
        return self.unassessable == 0


def miner_damage(
    cycles: Iterable[Cycle],
    life_fn: LifeFn,
    method: str = "goodman",
    su: float | None = None,
    gamma: float = 0.5,
    repeats: float = 1.0,
    scatter: float = 1.0,
) -> DamageResult:
    """Accumulate Miner damage for counted cycles.

    ``life_fn`` maps an equivalent fully-reversed amplitude (Pa) to cycles
    to failure, or None when unassessable. Infinite life contributes zero.
    """
    if method not in METHODS:
        raise ValueError(f"unknown mean-stress method: {method!r}")
    if repeats <= 0 or scatter <= 0:
        raise ValueError("repeats and scatter must be positive")
    damage = 0.0
    unassessable = 0
    spectrum: list[Cycle] = []
    for c in cycles:
        spectrum.append(c)
        sa_eq = correct_amplitude(0.5 * c.range, c.mean, method, su=su, gamma=gamma)
        if sa_eq is None:
            unassessable += 1
            continue
        n_fail = life_fn(sa_eq)
        if n_fail is None:
            unassessable += 1
            continue
        if math.isinf(n_fail):
            continue
        damage += c.count * repeats / (n_fail / scatter)
    life_blocks = (1.0 / damage) if damage > 0 else math.inf
    return DamageResult(
        damage_per_block=damage,
        life_blocks=life_blocks if unassessable == 0 else None,
        spectrum=spectrum,
        unassessable=unassessable,
        repeats=repeats,
        scatter=scatter,
    )


def assess_history(
    values: Sequence[float],
    life_fn: LifeFn,
    method: str = "goodman",
    su: float | None = None,
    gamma: float = 0.5,
    tolerance: float = 0.0,
    residual: str = "half",
    repeats: float = 1.0,
    scatter: float = 1.0,
) -> DamageResult:
    """Rainflow-count a raw history and accumulate Miner damage in one call."""
    cycles = rainflow_count(values, tolerance=tolerance, residual=residual)
    return miner_damage(
        cycles,
        life_fn,
        method=method,
        su=su,
        gamma=gamma,
        repeats=repeats,
        scatter=scatter,
    )
