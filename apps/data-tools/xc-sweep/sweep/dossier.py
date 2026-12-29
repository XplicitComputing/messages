"""Gate evidence report for xc-ledger ingestion (M4 — the pipeline tail, spec §1).

xc-ledger's `record --gate <json>` ingests reports sharing the platform envelope
(tool, version, status{code,name}, timestamp, inputs) and carries verdicts VERBATIM;
correlation to its own artifacts is by basename+size (reports written on other hosts carry
those hosts' paths).  This module writes exactly that shape from a study tree — no softening:
failed counts and warnings ride along as-is, because "a dossier that softened a warning would
be worthless" (xc-ledger README).

Determinism note (§3 culture): every field except `timestamp` is byte-stable for identical
inputs, so the report can be hashed and filed; the timestamp marks the evidence event — the
same role status.updated plays in the study tree.  Status enum: Complete=21 verified against
xc-ledger's README ("a clean run is recorded as Complete (21)"); Warning/Error codes follow
exit semantics (3/1) pending platform-enum confirmation — flagged here, not hidden.

Usage from the CLI:   python3 xc-sweep.py evidence <study_dir>
Then in ledger:       python3 xc-ledger.py record <baseline.xcs> ... --gate <this report>.json
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import config, identity
from .codes import aggregate_exit, finding

# Platform Status enumeration mapping (exit semantics → JSON status block).
_STATUS_MAP = {0: {"code": 21, "name": "Complete"},      # 21 verified vs xc-ledger README
               3: {"code": 3,  "name": "Warning"},       # exit-semantics codes pending enum confirmation
               1: {"code": 1,  "name": "Error"}}

_LEVEL_MAP = {"ERROR": "error", "WARN": "warning", "INFO": "note"}   # xc-ledger's finding vocabulary


def _input_entry(path: Path) -> dict:
    """Basename+size are the correlation keys ledger uses; sha256 rides along as provenance."""
    st = path.stat()
    return {"name": path.name, "path": str(path), "size": st.st_size,
            "sha256": identity.sha256_file(path)}


def build_gate_report(study_dir) -> tuple[dict, list]:
    """Assemble the envelope report + findings for one study tree.  Raises on missing identity."""
    from .__init__ import __version__

    study_dir = Path(study_dir)
    id_path = study_dir / "_study_data" / "identity.cfg"
    if not id_path.exists():
        raise FileNotFoundError("no identity — run plan before evidence (S105)")
    ident = config.load_cfg(id_path)
    cfg = config.load_cfg(study_dir / "study.cfg")

    findings = []
    # provenance gate: re-hash every recorded input so a stale study cannot emit clean evidence
    findings += identity.verify(study_dir, ident)

    base_rel = cfg.get("study.base")
    inputs = []
    if base_rel:
        baseline = (study_dir / str(base_rel)).resolve()
        if baseline.exists():
            inputs.append(_input_entry(baseline))
        else:
            findings.append(finding("S102", f"baseline missing at evidence time: {baseline}"))
    study_cfg_path = study_dir / "study.cfg"
    if study_cfg_path.exists():
        inputs.append(_input_entry(study_cfg_path))

    # sweep state — verbatim counts, no softening
    data_dir = study_dir / "_study_data"
    sweeps = sorted(p for p in data_dir.glob("sweep_*") if p.is_dir()) if data_dir.exists() else []
    per_sweep, runs_total = [], 0
    status_counts = {"complete": 0, "failed": 0, "pending": 0}
    active_sets = []
    for sd in sweeps:
        mp = sd / "manifest.cfg"
        if not mp.exists():
            continue
        manifest = config.load_cfg(mp)
        rids = sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2})
        counts = {"complete": 0, "failed": 0, "pending": 0}
        for rid in rids:
            s = manifest.get(f"run.{rid}.status", "planned")
            key = "complete" if s == "complete" else ("failed" if s == "failed" else "pending")
            counts[key] += 1
        runs_total += len(rids)
        for k in status_counts:
            status_counts[k] += counts[k]
        entry = {"sweep": sd.name.split("_")[1], "runs": len(rids), **counts}
        rp = sd / "results.json"
        if rp.exists():
            res = json.loads(rp.read_text())
            entry["active_set"] = res.get("active_set", [])
            active_sets.append(entry["active_set"])
            morris = {name: round(m["mu_star"], 6) for name, m in sorted(
                (v["name"], v) for v in res.get("morris", {}).values())} if res.get("morris") else {}
            entry["mu_star"] = morris
        per_sweep.append(entry)

    st_path = data_dir / "status.cfg"
    st = config.load_cfg(st_path) if st_path.exists() else {}
    converged = st.get("status.converged") in (True, "true")     # codec-inferred bool or literal string

    exit_code = aggregate_exit(findings)
    report = {
        "tool": "xc-sweep",
        "version": __version__,
        "status": dict(_STATUS_MAP.get(exit_code, _STATUS_MAP[1])),
        "timestamp": int(time.time()),                            # the ONE mutable field — never feeds a hash
        "inputs": inputs,                                         # basename+size = ledger correlation keys
        "findings": [{"code": f.code, "level": _LEVEL_MAP.get(f.severity, "note"), "message": f.message}
                     for f in findings],                          # verbatim S-codes — no softening
        "study_summary": {
            "study_id": ident.get("study.id"),
            "spec_version": str(ident.get("spec.version", "1.0")),
            "estimator": {"method": "morris + empirical CDF (v1 ladder, spec §7)",
                          "grid": "L=max(8,k+2r) levels, jump Δ=1/(L-1), boundary reflection",
                          "seed_source": "sha256(study.id:sweep) — content-derived, deterministic"},
            "sweeps_analyzed": len(active_sets),
            "runs_total": runs_total, **{f"runs_{k}": v for k, v in status_counts.items()},
            "converged": converged,
            "active_set_stable": bool(active_sets) and all(a == active_sets[-1] for a in active_sets),
            "per_sweep": per_sweep,
        },
    }
    return report, findings


def write_gate_report(study_dir) -> tuple[Path, list, int]:
    """Write _study_data/gate_report.json (deterministic except timestamp); return (path, findings, exit)."""
    study_dir = Path(study_dir)
    try:
        report, findings = build_gate_report(study_dir)
    except FileNotFoundError as e:
        f = finding("S105", str(e))
        return None, [f], aggregate_exit([f])

    out = study_dir / "_study_data" / "gate_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # sorted keys + fixed separators: byte-stable for identical inputs (timestamp excepted by design)
    out.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    return out, findings, aggregate_exit(findings)
