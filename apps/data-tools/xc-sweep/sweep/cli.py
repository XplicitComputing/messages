"""CLI dispatch — new · plan · harvest · analyze · report · evidence · status · verify.

Exit semantics: 0 Complete, 3 Warning, else Error (spec §8; Status enum, clean = 21).
Determinism rule (§3): every random choice derives from the content-addressed study id —
never wall clock, never Python's salted hash().  Identical inputs ⇒ identical designs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from . import adaptive, config, dossier, identity, materialize, morris
from .codes import aggregate_exit, finding

_CFG_KEY = re.compile(r"^[A-Za-z_][\w.\-/]*$")     # the codec's key charset — deltas must fit it


def _study_cfg(study_dir: Path):
    """Load study.cfg with S104 observability for skipped lines; None + findings on hard errors."""
    cfg_path = study_dir / "study.cfg"
    if not cfg_path.exists():
        return None, [finding("S105", f"no study.cfg at {cfg_path}")]
    params, skipped = config.parse_cfg_report(cfg_path.read_text())
    findings = [finding("S104", f"skipped line: {s.strip()[:60]}") for s in skipped if s.strip()]
    return params, findings


def _factors(params):
    """Ordered factor list [(name, min, max)] — sorted names keep plan/analyze index-aligned."""
    names = sorted({k.split(".")[1] for k in params if k.startswith("param.") and k.endswith(".min")})
    out = []
    for n in names:
        lo, hi = params.get(f"param.{n}.min"), params.get(f"param.{n}.max")
        if lo is None or hi is None:
            out.append((n, None, None))
        else:
            out.append((n, float(lo), float(hi)))
    return out


# ---- M0 commands --------------------------------------------------------------------

STUDY_CFG_TEMPLATE = """\
# xc-sweep study definition -> Messages::Variables (flat dotted keys; NO ini sections — spec §4.1/§5)
study.name={name}
study.base={base}                  # baseline system .xcs, relative to this file's directory
#study.entry=                      # optional ';'-separated entry-point datasets for normalization
qoi.keys=                          # ';'-separated serialized property keys (PROPERTY|MODIFIER)
override.target=physical_constants # or: script.variables (M2 — needs a solved-project fixture)
#param.<name>.min=                 # sweep bounds; <name> = constants PK or variable key
#param.<name>.max=
sampling.method=morris             # v1: morris (+cdf); reserved: sobol, adjoint
sampling.runs=32                   # advisory; design generates r*(k+1) (S203 otherwise)
sampling.trajectories=6            # Morris r (min 4 recommended)
#sampling.converge.stable_sweeps=2
#sampling.converge.spread_tol=     # absent = criterion inactive
study.max_sweeps=8
driver.backend=fs                  # v1 only; grpc reserved
"""


def cmd_new(args) -> int:
    study_dir = Path(args.study_dir)
    base = (study_dir / args.base).resolve() if not Path(args.base).is_absolute() else Path(args.base)
    findings = []
    if not base.exists():
        findings.append(finding("S102", f"baseline system missing: {base}"))
        for f in findings:
            print(f)
        return aggregate_exit(findings)

    study_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = study_dir / "study.cfg"
    if cfg_path.exists() and not args.force:
        print(f"refusing to overwrite existing {cfg_path} (use --force)")
        return 1
    rel_base = _relativize(base, study_dir)
    cfg_path.write_text(STUDY_CFG_TEMPLATE.format(name=study_dir.name, base=rel_base))
    print(f"wrote {cfg_path}")
    for f in findings:
        print(f)
    return aggregate_exit(findings)


def cmd_status(args) -> int:
    p = Path(args.study_dir) / "_study_data" / "status.cfg"
    if not p.exists():
        print(f"no status at {p} — has this study been planned?")
        return 1
    print(p.read_text(), end="")
    return 0


def cmd_verify(args) -> int:
    study_dir = Path(args.study_dir)
    id_path = study_dir / "_study_data" / "identity.cfg"
    if not id_path.exists():
        print(f"no identity at {id_path}")
        return 1
    ident = config.load_cfg(id_path)
    findings = identity.verify(study_dir, ident)
    for f in findings:
        print(f)
    if not findings:
        print(f"identity verified: study.id={ident.get('study.id')} — all digests match")
    return aggregate_exit(findings)


# ---- M1 commands --------------------------------------------------------------------

def cmd_plan(args) -> int:
    from .__init__ import __version__
    study_dir = Path(args.study_dir).resolve()
    params, findings = _study_cfg(study_dir)
    if params is None:
        for f in findings:
            print(f)
        return 1

    # identity first — the design seed derives from it (§4.2/§3 determinism)
    try:
        ident = identity.ensure(study_dir, __version__, force=args.reidentity)
    except (FileNotFoundError, ValueError) as e:
        code = "S105" if "study.base" in str(e) else "S102"
        findings.append(finding(code, str(e)))
        for f in findings:
            print(f)
        return aggregate_exit(findings)

    stale = identity.verify(study_dir, ident)
    if stale:
        for f in stale + [finding("S602", "plan aborted — inputs changed since last identity")]:
            print(f)
        return 1

    target = str(params.get("override.target", "physical_constants"))
    if target not in ("physical_constants", "script.variables"):
        findings.append(finding("S304", f"override.target={target} deferred — supported: physical_constants, script.variables (M2)"))
        for f in findings:
            print(f)
        return aggregate_exit(findings)

    factors = _factors(params)
    if not factors:
        findings.append(finding("S105", "no param.<name>.min/.max pairs declared — nothing to sweep"))
    hard = []
    for n, lo, hi in factors:
        if lo is None or hi is None:
            hard.append(finding("S105", f"param.{n}: min/max incomplete"))
        elif lo > hi:
            hard.append(finding("S201", f"param.{n}: bounds inverted ({lo} > {hi})"))
        elif lo == hi:
            findings.append(finding("S202", f"param.{n}: degenerate factor (min==max={lo}) — kept, contributes ~zero EEs"))
    if hard:
        for f in findings + hard:
            print(f)
        return aggregate_exit(findings + hard)

    # sweep number & resume semantics (documented v1 rule): latest sweep resumes while any run is
    # non-terminal; a fully terminal sweep means the next plan invocation starts a new one.
    data_dir = study_dir / "_study_data"
    sweeps = sorted(p for p in data_dir.glob("sweep_*") if p.is_dir()) if data_dir.exists() else []
    resume_manifest, sweep_num = None, 1
    if sweeps:
        last = sweeps[-1]
        mp = last / "manifest.cfg"
        if mp.exists():
            m0 = config.load_cfg(mp)
            statuses = [v for k, v in m0.items() if k.endswith(".status")]
            sweep_num = int(last.name.split("_")[1])
            if statuses and not all(s in ("complete", "failed") for s in statuses):
                resume_manifest = (last, m0)          # resume this sweep
            else:
                sweep_num += 1                        # fully terminal ⇒ the next plan starts a NEW sweep

    r = int(params.get("sampling.trajectories", 6))
    advisory = params.get("sampling.runs")
    bounds = [(n, lo, hi) for n, lo, hi in factors]
    k = len(bounds)
    seed = int(hashlib.sha256(f"{ident['study.id']}:{sweep_num:05d}".encode()).hexdigest()[:8], 16)

    # M3 adaptive loop: sweep ≥2 draws trajectory BASES from EE-weighted windows computed off the
    # latest analyzed sweep (single-source reconstruction shared with analyze — no twin statistics).
    focus, focus_notes = None, []
    prior_analyzed = [p for p in sweeps if (p / "results.json").exists()]
    if k and prior_analyzed:
        last = prior_analyzed[-1]
        m_last = config.load_cfg(last / "manifest.cfg")
        q_rows = {}
        for line in (last / "qoi.jsonl").read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                q_rows[row["run"]] = row.get("qoi", {})
        bounds_map = {n: (lo, hi) for n, lo, hi in factors if lo is not None}
        ees_tuples = adaptive.reconstruct_ees(m_last, q_rows, [n for n, _, _ in factors], bounds_map)
        min_width = 2.0 / morris.grid_levels(k, r)          # never narrower than two grid steps
        focus, focus_notes = adaptive.refinement_windows(ees_tuples, min_width, k)
        findings += [finding("S204", note) for note in focus_notes]

    design = morris.design(bounds, r, seed, focus=focus) if k else []

    n_design = r * (k + 1)
    if advisory is not None and int(advisory) < n_design:
        findings.append(finding("S203", f"sampling.runs={advisory} below Morris minimum r*(k+1)={n_design} — design count wins in v1"))

    baseline = (study_dir / str(params["study.base"])).resolve()

    if target == "script.variables":
        # fail-fast pre-validation BEFORE any run materializes — no partial sweeps (§plan discipline)
        probe_vals = {n: lo for n, lo, _ in factors}  # codec-inferred types ride on the bounds literals
        vfindings = materialize.validate_script_overrides(baseline, probe_vals)
        hard_v = [f for f in vfindings if f.severity == "ERROR"]
        findings += vfindings
        if hard_v:
            for f in findings:
                print(" ", f)
            return aggregate_exit(findings)

    project = study_dir.parents[1]                    # D1 layout: <project>/_studies/<name>
    if study_dir.parent.name != "_studies":
        print(f"note: study root is not under a '_studies' directory (D1 convention) — proceeding")

    sweep_dir = resume_manifest[0] if resume_manifest else data_dir / f"sweep_{sweep_num:05d}"
    sweep_dir.mkdir(parents=True, exist_ok=True)
    # NB: unpadded on purpose — the cfg codec type-infers "00001" to int 1 on reload, which
    # would drift the key's bytes every resume.  Padded forms live in dir/run-id names (strings).
    manifest = dict(resume_manifest[1]) if resume_manifest else {"manifest.sweep": str(sweep_num)}

    if focus is not None:                                   # unit-space window provenance (§4.4 style)
        for (n, _, _), (lo_u, hi_u) in zip(factors, focus):
            manifest[f"manifest.focus.{n}"] = f"{lo_u};{hi_u}"

    n_new = n_reused = 0
    for i, row in enumerate(design):
        rid = f"s{sweep_num:05d}_r{i+1:05d}"
        run_dir = study_dir / "runs" / rid
        existing_status = manifest.get(f"run.{rid}.status")
        if existing_status in ("materialized", "complete") and (run_dir / "variant.xcs").exists():
            n_reused += 1                             # resume-aware: keep the row as-is
            continue

        overrides = {n: [x] for (n, _, _), x in zip(bounds, row["x"])}   # full physical vector per evaluation point
        for n in overrides:                           # delta keys must fit the cfg charset (§5) — refuse otherwise
            if not _CFG_KEY.match(n):
                findings.append(finding("S105", f"parameter name '{n}' is not cfg-key-safe (charset [A-Za-z_][\\w.\\-/]*)"))
        rewrites = materialize.geometry_rewrites(baseline, run_dir)
        rel = f"_studies/{study_dir.name}/runs/{rid}"
        if target == "script.variables":
            scalar_overrides = {n: x for (n, _, _), x in zip(bounds, row["x"])}   # codec-typed scalars
            xcs, mirror, fs = materialize.build_variant_script(
                baseline, rid, rel, overrides=scalar_overrides, ref_rewrites=rewrites, probe_root=project)
        else:
            xcs, mirror, fs = materialize.build_variant(
                baseline, rid, rel, ref_rewrites=rewrites, const_overrides=overrides, probe_root=project)
        findings += fs
        (run_dir / "_system_data" / "0").mkdir(parents=True, exist_ok=True)   # server writes results here on cue
        (run_dir / "variant.xcs").write_bytes(xcs)
        (run_dir / "variant.json").write_bytes(mirror)

        manifest[f"run.{rid}.dir"] = f"runs/{rid}"
        manifest[f"run.{rid}.status"] = "materialized"
        for (n, _, _), xv in zip(bounds, row["x"]):
            manifest[f"run.{rid}.delta.{n}"] = xv     # SCALAR float → repr-exact cfg double (§5 fidelity)
        manifest[f"run.{rid}.variant_sha"] = identity.sha256_bytes(xcs)
        manifest[f"run.{rid}.ee.traj"] = row["traj"]  # design metadata for analyze (erratum v1.0.2 candidate)
        manifest[f"run.{rid}.ee.step"] = row["step"]
        manifest[f"run.{rid}.ee.factor"] = row["factor"]
        n_new += 1

    config.save_cfg(sweep_dir / "manifest.cfg", dict(sorted(manifest.items())))

    import time
    status_path = data_dir / "status.cfg"
    st = config.load_cfg(status_path) if status_path.exists() else {}
    statuses = [v for kk, v in manifest.items() if kk.endswith(".status")]
    n_runs = len({kk.split(".", 2)[1] for kk in manifest if kk.startswith("run.") and kk.count(".") >= 2})
    st.update({
        "status.sweeps": int(st.get("status.sweeps", 0)),
        "status.runs.total": n_runs,
        "status.runs.complete": sum(1 for s in statuses if s == "complete"),
        "status.runs.failed": sum(1 for s in statuses if s == "failed"),
        "status.runs.pending": sum(1 for s in statuses if s not in ("complete", "failed")),
        "status.converged": "true" if st.get("status.converged") in (True, "true") else "false",   # lowercase literals — codec-inferred bools
        "status.updated": int(time.time()),
    })
    config.save_cfg(status_path, st)

    print(f"plan: sweep {sweep_num:05d} — {n_new} materialized, {n_reused} reused, design N={len(design)} (r={r}, k={k}), seed from study.id")
    for f in findings:
        print(" ", f)
    return aggregate_exit(findings)


def cmd_harvest(args) -> int:
    from . import harvest
    findings, rc = harvest.harvest_study(Path(args.study_dir).resolve(), sweep=args.sweep)
    for f in findings:
        print(" ", f)
    return rc


def cmd_analyze(args) -> int:
    study_dir = Path(args.study_dir).resolve()
    params, _ = _study_cfg(study_dir)
    factors = [n for n, _, _ in _factors(params or {})]          # sorted-name order == plan's index alignment

    data_dir = study_dir / "_study_data"
    sweeps = sorted(p for p in data_dir.glob("sweep_*") if p.is_dir())
    if not sweeps:
        print("nothing to analyze — run plan first")
        return 1
    sweep_dir = (data_dir / args.sweep) if args.sweep else sweeps[-1]
    manifest_path = sweep_dir / "manifest.cfg"
    qoi_path = sweep_dir / "qoi.jsonl"
    if not manifest_path.exists() or not qoi_path.exists():
        print(f"{sweep_dir.name}: missing manifest or qoi.jsonl — harvest first")
        return 1

    manifest = config.load_cfg(manifest_path)
    qoi_rows = {}
    for line in qoi_path.read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            qoi_rows[row["run"]] = row.get("qoi", {})

    run_ids = sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2})
    bounds = {n: (lo, hi) for n, lo, hi in _factors(params or {})}

    qoi_keys = sorted({k for row in qoi_rows.values() for k in row})   # CDF section below keys off these

    # Morris EEs via the single-source reconstruction shared with refinement windows
    # (adaptive.reconstruct_ees: consecutive pairing, resume-robust from manifest + qoi.jsonl).
    ees = adaptive.reconstruct_ees(manifest, qoi_rows, factors, bounds)

    results = {"sweep": sweep_dir.name.split("_")[1], "morris": {}, "cdf": {}}
    import math as _math
    for fi, sample_pairs in sorted(ees.items()):
        if not sample_pairs or fi >= len(factors):
            continue
        samples = [ee for ee, _pos in sample_pairs]                   # (EE value, base position) pairs
        n = len(samples)
        mu = sum(abs(s) for s in samples) / n
        mean = sum(samples) / n
        var = sum((s - mean) ** 2 for s in samples) / (n - 1) if n > 1 else 0.0
        results["morris"][f"f{fi}"] = {"name": factors[fi], "mu_star": mu, "sigma": _math.sqrt(var), "n_ee": n}

    for pk in qoi_keys:
        vals = [row[pk] for row in qoi_rows.values() if pk in row]
        if vals:
            from . import cdfstats
            results["cdf"][pk] = cdfstats.summarize(vals)

    ranked = sorted(results["morris"], key=lambda fkey: -results["morris"][fkey]["mu_star"])
    m = max(1, _math.ceil(len(factors) / 2)) if factors else 0
    results["active_set"] = [results["morris"][fkey]["name"] for fkey in ranked[:m]]

    (sweep_dir / "results.json").write_text(json.dumps(results, sort_keys=True, indent=None, separators=(",", ":")))
    print(f"analyze {sweep_dir.name}: active set = {results['active_set']}")
    for fkey in ranked:
        mrow = results["morris"][fkey]
        print(f"  μ*({mrow['name']}) = {mrow['mu_star']:.6g}   σ = {mrow['sigma']:.6g}   (n={mrow['n_ee']} EEs)")
    for pk, stats in results["cdf"].items():
        print(f"  CDF({pk}): q05={stats['q05']:.6g} q50={stats['q50']:.6g} q95={stats['q95']:.6g} n={stats['n']}")

    # Convergence criteria (M3): trailing consecutive sweeps with an unchanged active set, plus the
    # optional relative QoI-spread tolerance.  The verdict lands in status.cfg for server display (D2).
    histories = []
    for pth in sweeps:
        rp = pth / "results.json"
        if not rp.exists():
            continue
        res = json.loads(rp.read_text())
        spreads = {}
        qp = pth / "qoi.jsonl"
        if qp.exists():
            per_qoi = {}
            for line in qp.read_text().splitlines():
                if line.strip():
                    row = json.loads(line)
                    for pk, v in row.get("qoi", {}).items():
                        per_qoi.setdefault(pk, []).append(v)
            spreads = {pk: adaptive.relative_spread(vs) for pk, vs in sorted(per_qoi.items())}
        histories.append({"active_set": res.get("active_set", []), "spreads": spreads})

    stable_needed = int((params or {}).get("sampling.converge.stable_sweeps", 2))
    tol_raw = (params or {}).get("sampling.converge.spread_tol")
    spread_tol = float(tol_raw) if tol_raw is not None else None      # absent key ⇒ criterion inactive (§4.1)
    converged, note = adaptive.convergence_check(histories, stable_needed, spread_tol)

    import time as _time
    status_path = study_dir / "_study_data" / "status.cfg"
    st = config.load_cfg(status_path) if status_path.exists() else {}
    st["status.converged"] = "true" if converged else "false"         # lowercase literals — codec-inferred bools
    st["status.updated"] = int(_time.time())                          # the ONE mutable field (§3)
    config.save_cfg(status_path, st)

    print(f"convergence: {note}")
    return 0


def cmd_report(args) -> int:
    study_dir = Path(args.study_dir).resolve()
    data_dir = study_dir / "_study_data"
    id_path = data_dir / "identity.cfg"
    if not id_path.exists():
        print("no identity — nothing to report")
        return 1
    ident = config.load_cfg(id_path)
    params, _ = _study_cfg(study_dir)
    sweeps = sorted(p for p in data_dir.glob("sweep_*") if p.is_dir())

    lines = [f"# xc-sweep study report — {ident.get('study.name', study_dir.name)}", ""]
    lines += [f"* study.id: `{ident.get('study.id')}` (content-addressed, spec §4.2)",
              f"* baseline digest: `{str(ident.get('digest.baseline'))[:16]}…`",
              f"* declared units: system={ident.get('units.length_system')} geometry={ident.get('units.geom_length')} legacy={ident.get('units.legacy')}", ""]
    for sweep_dir in sweeps:
        mp = sweep_dir / "manifest.cfg"
        if not mp.exists():
            continue
        manifest = config.load_cfg(mp)
        rp = sweep_dir / "results.json"
        results = json.loads(rp.read_text()) if rp.exists() else None
        lines.append(f"## Sweep {sweep_dir.name.split('_')[1]}")
        run_ids = sorted({k.split('.', 2)[1] for k in manifest if k.startswith('run.') and k.count('.') >= 2})
        lines += ["", "| run | status | Δ params | QoI values |", "|---|---|---|---|"]
        qoi_rows = {}
        qp = sweep_dir / "qoi.jsonl"
        if qp.exists():
            for line in qp.read_text().splitlines():
                if line.strip():
                    row = json.loads(line)
                    qoi_rows[row["run"]] = row.get("qoi", {})
        for rid in run_ids:
            deltas = {k.split(".", 3)[3]: v for k, v in manifest.items()
                      if k.startswith(f"run.{rid}.delta.")}
            qoistr = ", ".join(f"{pk}={v:.6g}" for pk, v in sorted(qoi_rows.get(rid, {}).items())) or "—"
            dststr = ", ".join(f"{k}={v:g}" for k, v in sorted(deltas.items()))
            lines.append(f"| {rid} | {manifest.get(f'run.{rid}.status', '?')} | {dststr} | {qoistr} |")
        if results:
            morris_rows = results.get("morris", {})
            if morris_rows:
                lines += ["", "**Morris screening (μ\\* activity, σ interaction flag):**", "",
                          "| factor | μ\\* | σ | n(EE) |", "|---|---|---|---|"]
                for fkey in sorted(morris_rows, key=lambda fk: -morris_rows[fk]["mu_star"]):
                    mr = morris_rows[fkey]
                    lines.append(f"| {mr['name']} | {mr['mu_star']:.6g} | {mr['sigma']:.6g} | {mr['n_ee']} |")
                lines += ["", f"Active set: `{results.get('active_set')}`"]
            cdf = results.get("cdf", {})
            if cdf:
                lines += ["", "**Empirical CDF summaries (SI-normalized):**", ""]
                for pk, st in sorted(cdf.items()):
                    lines.append(f"* `{pk}` — n={st['n']} mean={st['mean']:.6g} q05={st['q05']:.6g} q50={st['q50']:.6g} q95={st['q95']:.6g}")
        lines.append("")
    lines += ["---", "*Conventions: Morris grid L=max(8,k+2r), Δ=1/(L−1), boundary reflection; seed = sha256(study.id:sweep) — deterministic (§3). "
              "Reduction v1 = arithmetic mean of pooled single-component values; units via explicit SI registry (S404 on unknown).*"]

    out = data_dir / "report.md"
    out.write_text("\n".join(lines))
    print(f"wrote {out}")
    return 0


def cmd_evidence(args) -> int:
    """Write the xc-ledger gate report for a study (M4 handoff — envelope + verbatim findings)."""
    out, findings, rc = dossier.write_gate_report(Path(args.study_dir).resolve())
    for f in findings:
        print(" ", f)
    if out is not None:
        print(f"wrote {out}  →  ingest with: xc-ledger.py record <baseline.xcs> … --gate {out.name}")
    return rc


def _relativize(target: Path, start: Path) -> str:
    import os
    try:
        return os.path.relpath(target, start).replace(os.sep, "/")
    except ValueError:
        return str(target)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="xc-sweep", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)

    p_new = sub.add_parser("new", help="scaffold a study directory with study.cfg")
    p_new.add_argument("study_dir")
    p_new.add_argument("--base", required=True)
    p_new.add_argument("--force", action="store_true")
    p_new.set_defaults(func=cmd_new)

    p_plan = sub.add_parser("plan", help="expand Morris design + materialize variants (resume-aware)")
    p_plan.add_argument("study_dir")
    p_plan.add_argument("--reidentity", action="store_true", help="force identity recomputation")
    p_plan.set_defaults(func=cmd_plan)

    p_harvest = sub.add_parser("harvest", help="reduce server-written _system_data into qoi.jsonl + statuses")
    p_harvest.add_argument("study_dir")
    p_harvest.add_argument("--sweep", default=None)
    p_harvest.set_defaults(func=cmd_harvest)

    p_analyze = sub.add_parser("analyze", help="Morris μ*/σ + empirical CDF → results.json")
    p_analyze.add_argument("study_dir")
    p_analyze.add_argument("--sweep", default=None)
    p_analyze.set_defaults(func=cmd_analyze)

    p_report = sub.add_parser("report", help="markdown dossier from identity + sweeps")
    p_report.add_argument("study_dir")
    p_report.set_defaults(func=cmd_report)

    p_ev = sub.add_parser("evidence", help="write xc-ledger gate report (envelope + verbatim findings)")
    p_ev.add_argument("study_dir")
    p_ev.set_defaults(func=cmd_evidence)

    p_status = sub.add_parser("status", help="print status.cfg for humans/CI")
    p_status.add_argument("study_dir")
    p_status.set_defaults(func=cmd_status)

    p_verify = sub.add_parser("verify", help="re-hash identity inputs; tamper detection (S6xx)")
    p_verify.add_argument("study_dir")
    p_verify.set_defaults(func=cmd_verify)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
