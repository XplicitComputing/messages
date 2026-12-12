"""
xcviz.stats -- descriptive statistics for XC-Messages field data.

The graphical counterpart to xc-fieldlab's `stats`: the same first principles
(extrema, moments, quantiles) computed over nodal values, arranged so the GUI
can tabulate one iteration and chart a metric across all iterations.

Values are plain float arrays in the field's own unit string; no dimensional
conversion is applied here (the schema carries units as literals -- display
them, do not silently change them).
"""

from __future__ import annotations

import numpy as np

# metrics reported per selection (order = display order)
METRICS = ("min", "p5", "median", "mean", "std", "rms", "p95", "max")


def component_values(field, component) -> np.ndarray:
    """1-D values for one selection of a Field.

    component : int index 0..C-1, or "magnitude" (Euclidean norm over the
                components; only meaningful when C > 1).
    """
    if component == "magnitude":
        if field.components < 2:
            raise ValueError("magnitude requires a vector field with >= 2 components")
        return np.linalg.norm(field.values, axis=1)
    c = int(component)
    if not (0 <= c < field.components):
        raise ValueError(f"component {c} out of range [0, {field.components})")
    return field.values[:, c]


def summarize(values: np.ndarray) -> dict:
    """Descriptive statistics of a 1-D array, NaN-safe.

    std is the population standard deviation (ddof=0): the nodal set *is*
    the sample -- there is no super-population to infer from.
    """
    v = np.asarray(values, dtype=np.float64).ravel()
    v = v[np.isfinite(v)]
    if v.size == 0:
        return {m: float("nan") for m in METRICS} | {"n": 0}
    return {
        "min": float(v.min()),
        "p5": float(np.percentile(v, 5)),
        "median": float(np.median(v)),
        "mean": float(v.mean()),
        "std": float(v.std(ddof=0)),
        "rms": float(np.sqrt(np.mean(v * v))),
        "p95": float(np.percentile(v, 95)),
        "max": float(v.max()),
        "n": int(v.size),
    }


def series_table(session, field_name: str, component) -> dict:
    """Per-iteration statistics for one field selection.

    Returns {"iterations": [...], "metrics": {name: [values per iteration]}}
    with NaN where an iteration lacks the field -- enough structure to chart
    any metric versus iteration without further processing.
    """
    s = session.series.get(field_name)
    if s is None:
        raise KeyError(f"no such field: {field_name}")
    iters = sorted(s.frames)
    table = {m: [] for m in METRICS}
    counts = []
    for it in iters:
        f = s.frames[it]
        try:
            st = summarize(component_values(f, component))
        except ValueError:
            st = {m: float("nan") for m in METRICS} | {"n": 0}
        for m in METRICS:
            table[m].append(st[m])
        counts.append(st["n"])
    return {"iterations": iters, "metrics": table, "counts": counts}


def global_range(session, field_name: str, component) -> tuple[float, float]:
    """[min, max] of a selection over ALL iterations -- the fixed color scale
    that makes iteration-to-iteration differences visually honest."""
    s = session.series.get(field_name)
    if s is None or not s.frames:
        return 0.0, 1.0
    lo, hi = np.inf, -np.inf
    for f in s.frames.values():
        v = component_values(f, component)
        v = v[np.isfinite(v)]
        if v.size:
            lo = min(lo, float(v.min()))
            hi = max(hi, float(v.max()))
    if not np.isfinite(lo):
        return 0.0, 1.0
    if lo == hi:                      # constant field: avoid a degenerate cmap
        lo, hi = lo - 0.5, hi + 0.5
    return lo, hi
