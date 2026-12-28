"""S-N (Woehler) curve evaluation. Stress in Pa, cycles dimensionless.

Two forms, both explicit inputs -- never a built-in material allowable:

* ``SNTable`` -- measured/tabulated points, log-log interpolation between
  them. No extrapolation by default: stresses outside the tabulated range
  return ``None`` (unassessable) rather than a guessed life.
* ``basquin_life`` -- closed form S = A * N**(-m).
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence


class SNTable:
    """Tabulated S-N curve with log-log interpolation.

    ``points`` are (N, S) pairs; N strictly increasing, S strictly
    decreasing. ``endurance_limit`` (Pa) makes stresses at or below it
    infinite-life. ``extrapolate=True`` extends the end segments in log-log
    space instead of returning None outside the table.
    """

    def __init__(
        self,
        points: Iterable[tuple[float, float]],
        endurance_limit: float | None = None,
        extrapolate: bool = False,
    ) -> None:
        pts = sorted((float(n), float(s)) for n, s in points)
        if len(pts) < 2:
            raise ValueError("S-N table needs at least two points")
        for n, s in pts:
            if n <= 0 or s <= 0:
                raise ValueError(f"S-N point must be positive: N={n}, S={s}")
        for (n0, s0), (n1, s1) in zip(pts, pts[1:]):
            if n1 <= n0 or s1 >= s0:
                raise ValueError("S-N points must have strictly increasing N and decreasing S")
        self.points = tuple(pts)
        self.endurance_limit = endurance_limit
        self.extrapolate = extrapolate

    def life(self, stress: float) -> float | None:
        """Cycles to failure at ``stress`` (Pa); None if unassessable."""
        if stress <= 0:
            raise ValueError("stress must be positive")
        if self.endurance_limit is not None and stress <= self.endurance_limit:
            return math.inf
        pts = self.points
        if stress >= pts[0][1]:  # at/above highest tabulated stress (lowest N)
            seg = (pts[0], pts[1])
            if stress > pts[0][1] and not self.extrapolate:
                return None
        elif stress <= pts[-1][1]:  # at/below lowest tabulated stress
            seg = (pts[-2], pts[-1])
            if stress < pts[-1][1] and not self.extrapolate:
                return None
        else:
            for a, b in zip(pts, pts[1:]):
                if b[1] <= stress <= a[1]:
                    seg = (a, b)
                    break
        (n0, s0), (n1, s1) = seg
        # Log-log linear interpolation: log N vs log S.
        frac = (math.log(stress) - math.log(s0)) / (math.log(s1) - math.log(s0))
        return math.exp(math.log(n0) + frac * (math.log(n1) - math.log(n0)))

    def __call__(self, stress: float) -> float | None:
        return self.life(stress)


def basquin_life(stress: float, A: float, m: float) -> float:
    """Basquin closed form S = A * N**(-m)  =>  N = (S/A)**(-1/m)."""
    if stress <= 0 or A <= 0 or m <= 0:
        raise ValueError("basquin_life requires positive stress, A and m")
    return (stress / A) ** (-1.0 / m)
