"""Morris elementary-effects design + estimator (spec §7, v1 screening).

Design convention — documented so results are reproducible and comparable:
  * grid of L = max(8, k + 2r) levels per factor; jump Δ = 1/(L-1) in the unit cube
  * r trajectories; each visits a random base point then steps one factor at a time by ±Δ
    (random sign, boundary reflection), giving N = r·(k+1) evaluations — exactly the
    Morris minimum that S203 guards against falling below.
  * seed derives from the CONTENT-ADDRESSED study id (§4.2), never wall clock: identical
    inputs reproduce identical designs on any machine (determinism rule, §3).

Estimator convention:
  EE_i = [f(x + Δ·e_i) - f(x)] / Δ   (signed; Δ > 0 is the grid jump in unit-cube terms)
  μ*_i = mean(|EE|)                  activity ranking (dominant for monotone effects)
  σ_i  = std(EE, signed)             interaction / nonlinearity flag (cancellation ⇒ large σ)
Rankings are in scaled (unit-cube) space; physical units ride along in the report.

Validation culture (§10): exactness is asserted on a hand-computable linear function first
(constant-gradient EEs recover coefficients exactly, independent of Δ), then coverage, then
the Ishigami family's known dominance structure — analytic truth, not plausibility.
"""
from __future__ import annotations

import math
import random


def grid_levels(k: int, r: int) -> int:
    """Levels per factor — ONE formula shared by design() and adaptive refinement guards."""
    return max(8, k + 2 * r)


def design(bounds, r: int, seed: int, focus=None):
    """bounds: [(name, min, max), ...] physical ranges; returns list of run dicts.

    Each dict: {traj, step (-1 for base), factor (index or -1), u: [unit-cube values],
                x: [physical values]} — deterministic given (bounds, r, seed).

    focus (M3 adaptive loop): optional per-factor (u_lo, u_hi) windows in UNIT space that bias
    where trajectory BASES are drawn from (sweep ≥ 2 refinement, spec §7/§11).  Steps still move
    ±Δ one level at a time from the base, so step rows may leave the window by design — only
    bases are concentrated.  None ⇒ uniform over the full grid (sweep 1 screening).
    """
    k = len(bounds)
    if k == 0:
        raise ValueError("Morris design needs at least one factor")
    L = grid_levels(k, r)                       # levels per factor (documented convention)
    delta = 1.0 / (L - 1)                       # grid jump in unit-cube space [–]
    rng = random.Random(seed)

    if focus is not None:
        if len(focus) != k:
            raise ValueError("focus must give one window per factor")
        windows = []
        for (u_lo, u_hi) in focus:
            lo_lvl = max(0, min(L - 1, int(math.ceil(u_lo * (L - 1)))))
            hi_lvl = max(lo_lvl, min(L - 1, int(math.floor(u_hi * (L - 1)))))
            windows.append((lo_lvl, hi_lvl))    # inclusive level range; empty collapses to one level
    else:
        windows = [(0, L - 1)] * k

    runs = []
    for t in range(r):
        base_level = [rng.randint(lo, hi) for (lo, hi) in windows]   # bases within focus windows
        order = list(range(k))
        rng.shuffle(order)                                          # one factor per step, random order
        u = [lvl * delta for lvl in base_level]
        runs.append({"traj": t, "step": -1, "factor": -1,
                     "u": list(u), "x": _scale(bounds, u)})
        cur = list(base_level)
        for s, fi in enumerate(order):
            direction = rng.choice((+1, -1))
            nxt = cur[fi] + direction
            if nxt < 0 or nxt > L - 1:                              # boundary reflection keeps values on-grid
                direction = -direction
                nxt = cur[fi] + direction
            cur[fi] = nxt
            u[fi] = cur[fi] * delta
            runs.append({"traj": t, "step": s, "factor": fi,
                         "u": list(u), "x": _scale(bounds, u)})
    return runs


def _scale(bounds, u):
    """Unit-cube -> physical: x_i = min_i + u_i·(max_i − min_i)  (dimensional consistency)."""
    return [lo + ui * (hi - lo) for (_, lo, hi), ui in zip(bounds, u)]


def elementary_effects(runs, evaluate):
    """runs: design rows; evaluate(x_list) -> float.  Returns {factor_index: [EE samples]}.

    Classical Morris pairing: consecutive points along a trajectory differ in EXACTLY one factor
    (the step's), so EE compares row[j] against row[j-1] — never against the base.  Pairing every
    step against the base would contaminate later EEs with earlier steps' changes.
    """
    by_traj = {}
    for run in runs:
        by_traj.setdefault(run["traj"], []).append(run)

    ees = {}
    for traj, rows in sorted(by_traj.items()):
        rows.sort(key=lambda r: r["step"])                          # base (-1) first, then 0..k-1 consecutive
        prev = rows[0]
        f_prev = evaluate(prev["x"])
        for row in rows[1:]:
            fi = row["factor"]
            du = row["u"][fi] - prev["u"][fi]                       # signed unit-cube jump (±Δ); one factor only
            if du == 0.0:                                           # degenerate step — skip, never divide by zero
                continue
            ee = (evaluate(row["x"]) - f_prev) / du                 # [f]/[unit-cube] — scaled sensitivity
            ees.setdefault(fi, []).append(ee)
            prev, f_prev = row, evaluate(row["x"])
    return ees


def summarize_effects(ees):
    """{factor_index: (mu_star, sigma)} — μ* from |EE|, σ from signed EE (cancellation ⇒ interactions)."""
    out = {}
    for fi, samples in sorted(ees.items()):
        n = len(samples)
        mu_abs = sum(abs(e) for e in samples) / n
        mean = sum(samples) / n
        var = sum((e - mean) ** 2 for e in samples) / (n - 1) if n > 1 else 0.0
        out[fi] = (mu_abs, math.sqrt(var))
    return out


def active_set(mu_star: dict, m: int | None = None):
    """Top-m factors by μ* (default m = ceil(k/2)); returns factor indices sorted by rank."""
    k = len(mu_star)
    m = m if m is not None else max(1, math.ceil(k / 2))
    ranked = sorted(mu_star, key=lambda fi: -mu_star[fi][0])
    return ranked[:m]


# ---- analytic truth families for tests (spec §10) ------------------------------------

def ishigami(x):
    """Homma–Saltelli test function on the unit cube mapped to [-π, π]^3 (domain documented).

        f = sin(x1) + a·sin²(x2) + b·x3⁴·sin(x1),   a = 7,  b = 0.1

    Known structure: X2 dominates variance (a=7 ⇒ ≈49/8 contribution), X1 next,
    X3 weak but interacting with X1 through the product term — the ranking target
    for screening validation.
    """
    a, b = 7.0, 0.1
    pi = math.pi
    x1 = -pi + x[0] * 2.0 * pi          # m: none — dimensionless test function on [-π, π]
    x2 = -pi + x[1] * 2.0 * pi
    x3 = -pi + x[2] * 2.0 * pi
    return math.sin(x1) + a * math.sin(x2) ** 2 + b * x3 ** 4 * math.sin(x1)


def linear(k):
    """f = Σ (i+1)·x_i on the unit cube — constant gradients; EEs recover coefficients exactly."""
    return lambda x: sum((i + 1) * xi for i, xi in enumerate(x))
