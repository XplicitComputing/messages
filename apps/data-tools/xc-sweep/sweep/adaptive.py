"""Adaptive study loop (spec §7 ladder, M3): refinement windows + convergence criteria.

The loop: sweep 1 screens the full range with Morris; each subsequent sweep draws trajectory
BASES from EE-weighted windows computed from the latest analyzed sweep — budget concentrates
where elementary effects were large.  Convergence wakes at ≥2 analyzed sweeps: active-set
stability across `stable_sweeps` consecutive sweeps, plus optional relative QoI-spread tolerance.

EE reconstruction lives HERE (single source of truth) and is shared by analyze + refinement —
classical consecutive pairing within trajectories, du recovered from manifest deltas + bounds,
base positions in unit space for weighting.  No duplicated statistics anywhere (§regularity).
"""
from __future__ import annotations


def reconstruct_ees(manifest: dict, qoi_rows: dict, factors: list[str], bounds: dict):
    """{factor_index: [(ee_value, base_u_position), ...]} from manifest + harvested QoIs alone.

    Robust to resume (no design regeneration needed — spec erratum v1.0.2 ee.* keys).  Pairs of
    consecutive rows within a trajectory differ in exactly one factor; the EE is attributed to
    that step, weighted later by |EE| at its BASE position (unit-cube coordinates).
    """
    qoi_keys = sorted({k for row in qoi_rows.values() for k in row})
    if not qoi_keys:
        return {}

    by_traj: dict[int, list[str]] = {}
    # SET comprehension — each run contributes ~8 manifest keys; without dedup every rid repeats
    # per key and same-rid pairs yield du=0 (the M1→M2 twin-drift bug this refactor exists to prevent).
    for rid in sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2}):
        traj = manifest.get(f"run.{rid}.ee.traj")
        if traj is not None:
            by_traj.setdefault(int(traj), []).append(rid)

    ees: dict[int, list] = {}
    for traj in sorted(by_traj):
        rids = sorted(by_traj[traj], key=lambda rid: int(manifest.get(f"run.{rid}.ee.step", -99)))
        prev_rid = None
        for rid in rids:
            fi = int(manifest.get(f"run.{rid}.ee.factor", -1))
            if prev_rid is not None and 0 <= fi < len(factors):
                name = factors[fi]
                lo_hi = bounds.get(name)
                x_prev = manifest.get(f"run.{prev_rid}.delta.{name}")
                x_cur = manifest.get(f"run.{rid}.delta.{name}")
                q_prev = qoi_rows.get(prev_rid, {}).get(qoi_keys[0])
                q_cur = qoi_rows.get(rid, {}).get(qoi_keys[0])
                if lo_hi and x_prev is not None and x_cur is not None and q_prev is not None and q_cur is not None:
                    lo, hi = lo_hi
                    if hi != lo:
                        du = (float(x_cur) - float(x_prev)) / (hi - lo)     # unit-cube jump [–]
                        if du == 0.0:                                       # degenerate step — skip, never divide by zero
                            continue                                        # (same guard as morris.elementary_effects)
                        base_u = (float(x_prev) - lo) / (hi - lo)           # EE's starting position, unit space
                        ees.setdefault(fi, []).append(((q_cur - q_prev) / du, base_u))
            prev_rid = rid
    return ees


def _weighted_quantile(pairs, tau: float) -> float:
    """Quantile of positions weighted by |EE| — pairs [(position, weight), ...], ascending sort."""
    if not pairs:
        raise ValueError("empty sample")
    s = sorted(pairs, key=lambda pw: pw[0])
    total = sum(w for _, w in s)
    if total <= 0.0:
        return s[len(s) // 2][0]                     # zero-weight fallback: median position (documented)
    target = tau * total
    cum = 0.0
    for pos, w in s:
        cum += w
        if cum >= target:
            return pos
    return s[-1][0]


def refinement_windows(ees: dict, min_width: float, n_factors: int):
    """Per-factor EE-weighted base windows [u_lo, u_hi] ⊂ [0,1] for the next sweep.

    Window = weighted 10th–90th percentile of |EE|-weighted base positions; guarded to at least
    `min_width` (unit space) so refinement never collapses a factor onto one grid point — that
    would silently turn screening into a single-point probe.  Returns (windows, notes): windows is
    FULL-LENGTH aligned to factor indices (factors without evidence keep the full range —
    conservative); notes flag any widening (S204 INFO upstream).
    """
    windows = [(0.0, 1.0)] * n_factors               # conservative default: no evidence ⇒ no narrowing
    notes = []
    for fi in sorted(ees):
        if not (0 <= fi < n_factors):
            continue
        samples = ees[fi]
        if not samples:
            continue                                 # keep full range for this factor
        pairs = [(pos, abs(ee)) for ee, pos in samples]
        lo = _weighted_quantile(pairs, 0.10)
        hi = _weighted_quantile(pairs, 0.90)
        if hi < lo:
            lo, hi = hi, lo                          # defensive ordering
        width = hi - lo
        if width < min_width:                        # degenerate-window guard (S205 when it fires)
            center = 0.5 * (lo + hi)
            lo = max(0.0, center - 0.5 * min_width)
            hi = min(1.0, lo + min_width)
            lo = max(0.0, hi - min_width)
            notes.append(f"factor {fi}: refinement window widened to minimum width {min_width:.4f}")
        windows[fi] = (lo, hi)
    return windows, notes


def relative_spread(values) -> float | None:
    """(max−min)/|mean| for one QoI sample; None when the mean vanishes (degenerate — caller notes)."""
    if not values:
        return None
    mean = sum(values) / len(values)
    if abs(mean) < 1e-300:
        return None
    return (max(values) - min(values)) / abs(mean)


def convergence_check(histories, stable_sweeps_needed: int = 2, spread_tol=None):
    """histories: [{active_set: [names], spreads: {pk: rel_spread|None}}] oldest → newest.

    Returns (converged: bool, note: str).  Active-set stability counts trailing consecutive sweeps
    whose sorted active set equals the latest; spread criterion applies only when a tolerance is
    given (absent key = inactive criterion, spec §4.1).
    """
    if len(histories) < max(2, stable_sweeps_needed):
        return False, f"active-set stability needs ≥{max(2, stable_sweeps_needed)} analyzed sweeps — dormant ({len(histories)} so far)"

    latest = tuple(sorted(histories[-1]["active_set"]))
    run = 1                                          # the latest sweep itself always counts
    for h in reversed(histories[:-1]):               # walk backwards over ALL predecessors
        if tuple(sorted(h["active_set"])) == latest:
            run += 1
        else:
            break
    stable_ok = run >= stable_sweeps_needed

    spread_ok, spread_note = True, ""
    if spread_tol is not None:
        bad = [pk for pk, s in histories[-1]["spreads"].items() if s is not None and s > spread_tol]
        degenerate = [pk for pk, s in histories[-1]["spreads"].items() if s is None]
        spread_ok = not bad
        spread_note = f"; spread {'OK' if spread_ok else 'EXCEEDED tol=' + str(spread_tol) + ' by ' + ','.join(bad)}"
        if degenerate:
            spread_note += f" (degenerate mean for {','.join(degenerate)} — criterion skipped there)"

    converged = bool(stable_ok and spread_ok)
    note = (f"active set stable across {run} sweep(s) ({'≥' if stable_ok else '<'}{stable_sweeps_needed})"
            + spread_note + f" ⇒ {'CONVERGED' if converged else 'continue'}")
    return converged, note
