"""Empirical CDF summaries (spec §7 v1): quantiles + moments per QoI, stdlib-only.

Quantile method: linear interpolation between closest ranks (the common 'linear' /
numpy-default convention) — documented here so summary.cfg numbers are reproducible
by hand.  Values arrive SI-normalized from harvest; units are recorded alongside.
"""
from __future__ import annotations

import math


def quantile(sorted_vals, q: float) -> float:
    """Linear-interpolation quantile of an ascending-sorted list (q in [0,1])."""
    n = len(sorted_vals)
    if n == 0:
        raise ValueError("quantile of empty sample")
    if n == 1:
        return sorted_vals[0]
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def summarize(values):
    """dict of descriptive statistics for one QoI sample (all floats; exact repr via cfg)."""
    if not values:
        return {}
    s = sorted(float(v) for v in values)
    n = len(s)
    mean = sum(s) / n
    rms = math.sqrt(sum(v * v for v in s) / n)
    out = {
        "n": n,
        "mean": mean,
        "min": s[0],
        "max": s[-1],
        "rms": rms,
        "q05": quantile(s, 0.05),
        "q25": quantile(s, 0.25),
        "q50": quantile(s, 0.50),
        "q75": quantile(s, 0.75),
        "q95": quantile(s, 0.95),
    }
    return out
