"""Verification standards: factor-of-safety table and GCI mathematics.

Values are the published recommendations; where a number is conventional rather than
normative it is marked as such, because the authoritative text governs and editions differ.

    [ASME]   ASME V&V 20-2009 (R2018)
    [AIAA]   AIAA G-077-1998 (R2002)
    [NASA]   NASA GRC V&V Computing Resources, "Examining Spatial (Grid) Convergence"
             -- Fs = 3.0 for two grids, Fs = 1.25 for three or more
    [ROACHE] Roache (1994, 1998); Celik et al., J. Fluids Eng. 130(1):078007 (2008)
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Standard:
    key: str
    label: str
    reference: str
    fs_two_grid: float       # [-]
    fs_many_grid: float      # [-]
    coverage_k: float        # one-sided 95% normal deviate, for validation bands
    note: str = ""


STANDARDS: dict[str, Standard] = {
    "asme-vv20": Standard("asme-vv20", "ASME V&V 20-2009 (R2018)", "[ASME]", 3.0, 1.25, 1.645,
        note="GCI with Fs=1.25 for three or more grids; validation band uses a coverage "
             "factor (commonly k=1.645 one-sided, 95%) -- confirm against the edition in force."),
    "aiaa-g077": Standard("aiaa-g077", "AIAA G-077-1998 (R2002)", "[AIAA]", 3.0, 1.25, 1.645,
        note="Credibility via verification + validation; Fs as tabulated by the NASA resource."),
    "nasa-grc": Standard("nasa-grc", "NASA GRC V&V Resource (spatial convergence)", "[NASA]",
                         3.0, 1.25, 1.645,
        note="Fs=3.0 two-grid (conservative, for reporting); Fs=1.25 three-or-more grids."),
    "celik-2008": Standard("celik-2008", "Celik et al. (2008) GCI procedure", "[ROACHE]",
                           3.0, 1.25, 1.645,
        note="Original three-grid Richardson/GCI formulation and asymptotic-range check."),
}


def factor_of_safety(std: Standard, n_levels: int) -> float:
    return std.fs_two_grid if n_levels < 3 else std.fs_many_grid


def gci(fine: float, middle: float, p: float, r: float, fs: float) -> float:
    """Grid Convergence Index on the fine grid [%]: Fs*|eps|/(r^p - 1), eps relative."""
    if fine == 0.0:
        raise ZeroDivisionError("GCI is undefined for a zero quantity of interest")
    denom = r ** p - 1.0
    if denom <= 0.0:
        return math.inf
    return fs * 100.0 * abs((fine - middle) / fine) / denom


def richardson(fine: float, middle: float, coarse: float, p: float, r: float) -> float:
    """Classic uniform-grid extrapolation (r^p f_fine - f_middle)/(r^p - 1)."""
    rp = r ** p
    return (rp * fine - middle) / (rp - 1.0)


def richardson_general(fine: float, middle: float, p: float, r32: float) -> float:
    """Extrapolated limit valid for uniform AND non-uniform refinement.

        f_ext = phi_fine + (phi_fine - phi_middle) / (r32^p - 1)

    Algebraically identical to the classic form when ratios agree, and it exposes the
    fine-grid error estimate directly as |f_ext - phi_fine|.
    """
    denom = r32 ** p - 1.0
    return math.nan if denom == 0.0 else fine + (fine - middle) / denom


def observed_order(fine: float, middle: float, coarse: float, r: float) -> float:
    """Observed order for uniform refinement.

    With eps_f = phi_fine - phi_middle and eps_c = phi_middle - phi_coarse, a sequence
    phi = S + C h^p gives |eps_c/eps_f| = r^p, so the COARSER pair belongs in the
    numerator -- inverting it is what makes p positive for a converging series.  nan when
    differences vanish or flip sign: exact agreement or oscillation are results to report.
    """
    eps_f, eps_c = fine - middle, middle - coarse
    if eps_f == 0.0 or eps_c == 0.0 or (eps_f * eps_c) < 0.0:
        return math.nan
    return math.log(abs(eps_c / eps_f)) / math.log(r)


def observed_order_general(fine: float, middle: float, coarse: float,
                           r21: float, r32: float) -> float:
    """Observed order for NON-UNIFORM refinement, derived rather than recalled.

    Modelling phi_i = S + C h_i^p, the ratio of successive differences is

        R = |eps32/eps21| = r21^-p (r32^-p - 1) / (r21^-p - 1)

    which has no closed form when r21 != r32, so we bisect on p.  When the ratios agree
    this collapses to observed_order(); the test suite asserts that equivalence.
    """
    eps_f, eps_c = fine - middle, middle - coarse
    if eps_f == 0.0 or eps_c == 0.0 or (eps_f * eps_c) < 0.0:
        return math.nan
    R = abs(eps_f / eps_c)
    l21, l32 = math.log(r21), math.log(r32)

    def residual(p: float) -> float:
        # expm1 keeps the ratio well-conditioned for small |p ln r|; at p = 0 the limit
        # of (r32^-p - 1)/(r21^-p - 1) is ln(r32)/ln(r21), which we supply explicitly so
        # bisection never meets a 0/0 on the bracket's midpoint.
        if p == 0.0:
            return l32 / l21 - R
        den = math.expm1(-p * l21)
        if den == 0.0:
            return math.nan
        return math.exp(-p * l21) * math.expm1(-p * l32) / den - R

    lo, hi = -50.0, 50.0                    # g falls from ln(r32)/ln(r21) at p=0 toward 0
    f_lo, f_hi = residual(lo), residual(hi)
    if math.isnan(f_lo) or math.isnan(f_hi) or f_lo * f_hi > 0:
        return math.nan
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        f_mid = residual(mid)
        if math.isnan(f_mid) or abs(hi - lo) < 1e-12:
            break
        if f_lo * f_mid <= 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return 0.5 * (lo + hi)


def asymptotic_ratio(gci_coarse: float, gci_fine: float, p: float, r: float = 2.0) -> float:
    """GCI_coarse / (r^p GCI_fine); unity means all levels are in the asymptotic range."""
    if not math.isfinite(gci_fine) or gci_fine == 0.0:
        return math.nan
    return gci_coarse / (r ** p * gci_fine)


def validation_band(u_val: float, u_num: float, k: float) -> float:
    """Combined uncertainty band [same units as the QoI]: k*sqrt(u_val^2 + u_num^2).

    ASME V&V 20 style: a comparison error inside this band is not evidence of model error.
    """
    return k * math.hypot(u_val, u_num)
