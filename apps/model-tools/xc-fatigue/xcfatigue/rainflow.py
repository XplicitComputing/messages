"""Rainflow cycle counting (four-point method, ASTM E1049 style).

Pure functions over a scalar history in SI units (stress in Pa, strain
unitless, load in N -- the caller owns unit conversion). No I/O here.

Counting convention: a closed hysteresis loop is one full cycle
(count 1.0); an open residual range is counted as a half cycle
(count 0.5) unless ``residual='discard'`` or ``'full'`` is requested.
Invariant (checked in tests): total variation of the reversal series
== 2 * sum(count * range) over all extracted cycles.
"""
from __future__ import annotations

from collections import deque
from typing import Iterable, NamedTuple, Sequence


class Cycle(NamedTuple):
    """One counted cycle: stress range, mean stress, and count (0.5 or 1.0)."""

    range: float
    mean: float
    count: float


def _extrema(points: Sequence[float]) -> list[float]:
    """Keep only direction changes (local extrema) plus both endpoints."""
    if len(points) < 3:
        return list(points)
    out = [points[0]]
    for i in range(1, len(points) - 1):
        d_in = points[i] - points[i - 1]
        d_out = points[i + 1] - points[i]
        if (d_in > 0 and d_out < 0) or (d_in < 0 and d_out > 0):
            out.append(points[i])
    out.append(points[-1])
    return out


def _apply_tolerance(points: list[float], tolerance: float) -> list[float]:
    """Drop excursions whose smaller adjacent range is <= tolerance.

    Repeatedly removes the interior extremum with the smallest excursion;
    removing it merges its two segments into one monotonic run. O(n^2)
    worst case -- acceptable for M1; revisit if histories get very long.
    """
    pts = list(points)
    while len(pts) >= 3:
        best_i, best_exc = None, None
        for i in range(1, len(pts) - 1):
            exc = min(abs(pts[i] - pts[i - 1]), abs(pts[i + 1] - pts[i]))
            if best_exc is None or exc < best_exc:
                best_i, best_exc = i, exc
        if best_exc > tolerance:
            break
        del pts[best_i]
    return pts


def reversals(values: Iterable[float], tolerance: float = 0.0) -> list[float]:
    """Reduce a raw history to its turning points (reversals).

    Consecutive duplicates are dropped, only direction changes survive,
    and excursions at or below ``tolerance`` (same units as the history)
    are filtered out.
    """
    if tolerance < 0:
        raise ValueError("tolerance must be >= 0")
    pts: list[float] = []
    for v in values:
        v = float(v)
        if not pts or v != pts[-1]:
            pts.append(v)
    out = _extrema(pts)
    return _apply_tolerance(out, tolerance) if tolerance > 0 else out


def extract_cycles(series: Sequence[float], residual: str = "half") -> list[Cycle]:
    """Four-point rainflow extraction over a reversal series.

    ``residual`` selects how leftover open ranges are counted:
    'half' (standard), 'full', or 'discard'.
    """
    if residual not in ("half", "full", "discard"):
        raise ValueError(f"unknown residual policy: {residual!r}")
    points: deque[float] = deque()
    cycles: list[Cycle] = []

    def emit(a: float, b: float, count: float) -> None:
        cycles.append(Cycle(range=abs(b - a), mean=0.5 * (a + b), count=count))

    for x in series:
        points.append(float(x))
        while len(points) >= 3:
            # Ranges of the two most recent segments.
            X = abs(points[-1] - points[-2])
            Y = abs(points[-2] - points[-3])
            if X < Y:
                break
            if len(points) == 3:
                # Y includes the starting point: half cycle, drop first point.
                emit(points[0], points[1], 0.5)
                points.popleft()
            else:
                # Closed loop in Y: full cycle, discard its peak and valley.
                emit(points[-3], points[-2], 1.0)
                last = points.pop()
                points.pop()
                points.pop()
                points.append(last)
    if residual != "discard":
        count = 0.5 if residual == "half" else 1.0
        while len(points) > 1:
            emit(points[0], points[1], count)
            points.popleft()
    return cycles


def rainflow_count(
    values: Iterable[float], tolerance: float = 0.0, residual: str = "half"
) -> list[Cycle]:
    """Full pipeline: raw history -> reversals -> counted cycles."""
    return extract_cycles(reversals(values, tolerance), residual=residual)


def aggregate(cycles: Iterable[Cycle]) -> list[Cycle]:
    """Bin cycles by exact (range, mean); counts summed. Sorted by range desc."""
    bins: dict[tuple[float, float], float] = {}
    for c in cycles:
        key = (c.range, c.mean)
        bins[key] = bins.get(key, 0.0) + c.count
    return sorted(
        (Cycle(r, m, n) for (r, m), n in bins.items()),
        key=lambda c: (-c.range, c.mean),
    )
