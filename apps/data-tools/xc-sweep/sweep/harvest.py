"""Harvest: read server-written _system_data, reduce QoIs to SI, update manifest + status (§4.4).

Charset reality check that shaped this module (erratum candidate v1.0.2): property keys carry
'|' (PROPERTY|MODIFIER), which the cfg key regex [A-Za-z_][\w.\-/]* cannot express — so QoI
results live in a per-sweep JSONL helper (D3's "only if required" clause), while the manifest
stays pipe-free cfg.  Deltas remain in the manifest because parameter names are Variables-style
keys; plan validates them against the charset and refuses unsafely-named parameters (S105).

v1 reduction rules (documented, conservative):
  * every *.xco under runs/<id>/_system_data/** is decoded; vectors whose name matches a QoI key pool together
  * components == 1 → arithmetic mean of pooled values (min/max/rms ride along in results.json)
  * components >  1 → S403 WARN, reduction deferred (multi-component rules belong with fieldlab M2+)
  * units normalized via the explicit SI registry; unknown unit strings keep raw values + S404 INFO
Stale-study rule: identity.verify failures (S601) abort harvest — a changed baseline means the
materialized variants no longer describe it; re-plan instead of harvesting stale evidence.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import config, identity, vectorio
from .codes import finding


def _sweep_dirs(study_dir: Path):
    d = study_dir / "_study_data"
    return sorted(p for p in d.glob("sweep_*") if p.is_dir()) if d.exists() else []


def harvest_study(study_dir, sweep: str | None = None):
    """Returns (findings, exit_code).  Writes qoi.jsonl + manifest statuses + status.cfg."""
    study_dir = Path(study_dir)
    findings = []

    # provenance gate — never harvest a stale study (§4.2 / S601 philosophy)
    id_path = study_dir / "_study_data" / "identity.cfg"
    if not id_path.exists():
        print("no identity.cfg — run plan first")
        return [finding("S105", "identity missing; run plan before harvest")], 1
    ident = config.load_cfg(id_path)
    stale = identity.verify(study_dir, ident)
    if stale:
        for f in stale:
            print(" ", f)
        return stale + [finding("S602", "harvest aborted — study inputs changed since materialization")], 1

    cfg = config.load_cfg(study_dir / "study.cfg")
    qoi_keys = [k.strip() for k in str(cfg.get("qoi.keys", "")).split(";") if k.strip()]
    if not qoi_keys:
        findings.append(finding("S403", "study.cfg declares no qoi.keys — nothing to reduce"))

    sweeps = _sweep_dirs(study_dir)
    if not sweeps:
        print("no sweeps planned yet")
        return findings + [finding("S105", "no sweep manifests found")], 1
    sweep_dir = (study_dir / "_study_data" / sweep) if sweep else sweeps[-1]
    manifest_path = sweep_dir / "manifest.cfg"
    if not manifest_path.exists():
        return findings + [finding("S105", f"missing {manifest_path}")], 1

    manifest = config.load_cfg(manifest_path)
    run_ids = sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2})

    qoi_rows, n_complete = [], 0
    for rid in run_ids:
        status = manifest.get(f"run.{rid}.status", "planned")
        rel = manifest.get(f"run.{rid}.dir")
        if status == "complete":                       # resume-aware: already harvested
            n_complete += 1
            continue
        run_dir = study_dir / rel if rel else None
        sd = (run_dir / "_system_data") if run_dir else None
        xcos = sorted(sd.rglob("*.xco")) if sd and sd.exists() else []
        if not xcos:
            findings.append(finding("S401", f"{rid}: no server results under _system_data — left pending"))
            continue

        pooled: dict[str, list[float]] = {k: [] for k in qoi_keys}
        units_seen: dict[str, str] = {}
        multi_component = False
        for xp in xcos:
            try:
                v = vectorio.read_xco(xp)
            except Exception as e:                     # unreadable payload — record, don't crash the sweep
                findings.append(finding("S401", f"{rid}: undecodable {xp.name} ({e})"))
                continue
            if v.name in pooled:
                if v.components > 1:
                    multi_component = True
                    continue                          # reduction deferred (documented rule)
                pooled[v.name].extend(v.values)       # dimensionless until normalized below
                units_seen.setdefault(v.name, v.units)

        qoi_out, unit_out = {}, {}
        for k in qoi_keys:
            vals = pooled.get(k, [])
            if not vals:
                findings.append(finding("S403", f"{rid}: QoI '{k}' absent from results"))
                continue
            raw_mean = sum(vals) / len(vals)          # arithmetic mean of pooled values [same units as source]
            si_val, factor = vectorio.to_si(raw_mean, units_seen.get(k, ""))
            if si_val is None:
                findings.append(finding("S404", f"{rid}: '{k}' units '{units_seen.get(k)}' unknown — raw value kept"))
                qoi_out[k], unit_out[k] = raw_mean, units_seen.get(k, "")
            else:
                qoi_out[k], unit_out[k] = si_val, "SI" if factor == 1.0 else f"{units_seen.get(k)}→SI(×{factor})"
        if multi_component:
            findings.append(finding("S403", f"{rid}: multi-component QoI vectors present — reduction deferred"))

        manifest[f"run.{rid}.status"] = "complete" if qoi_out else status
        n_complete += 1 if qoi_out else 0
        qoi_rows.append({"run": rid, "qoi": qoi_out, "units": unit_out})

    # deterministic JSONL helper (D3's required-case clause): sorted runs, exact float repr
    qoi_path = sweep_dir / "qoi.jsonl"
    with open(qoi_path, "w") as f:
        for row in sorted(qoi_rows, key=lambda r: r["run"]):
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")

    config.save_cfg(manifest_path, dict(sorted(manifest.items())))

    # status.cfg — sweeps increments only when every run of the sweep is terminal (documented rule)
    statuses = [manifest.get(f"run.{rid}.status", "planned") for rid in run_ids]
    all_terminal = all(s in ("complete", "failed") for s in statuses) and bool(statuses)
    status_path = study_dir / "_study_data" / "status.cfg"
    st = config.load_cfg(status_path) if status_path.exists() else {}
    import time
    st.update({
        "status.runs.total": len(run_ids),
        "status.runs.complete": sum(1 for s in statuses if s == "complete"),
        "status.runs.failed": sum(1 for s in statuses if s == "failed"),
        "status.runs.pending": sum(1 for s in statuses if s not in ("complete", "failed")),
        "status.converged": "true" if st.get("status.converged") in (True, "true") else "false",   # lowercase literals
        "status.updated": int(time.time()),           # the ONE mutable field (§3) — never feeds a hash
    })
    if all_terminal:
        st["status.sweeps"] = max(int(st.get("status.sweeps", 0)), int(sweep_dir.name.split("_")[1]))
    config.save_cfg(status_path, st)

    print(f"harvested {sweep_dir.name}: {n_complete}/{len(run_ids)} runs complete → {qoi_path.relative_to(study_dir)}")
    return findings, __import__("sweep.codes", fromlist=["aggregate_exit"]).aggregate_exit(findings)
