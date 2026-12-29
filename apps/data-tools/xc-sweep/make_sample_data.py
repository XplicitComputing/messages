#!/usr/bin/env python3
"""Build an illustrative xc-sweep study tree on a real project (Demo4a-shaped).

Sweeps the Air kinematic viscosity ν [m²/s] of one baseline system through a PROPER Morris
design (k=1, r trajectories ⇒ N = r·(k+1) evaluations), then — with --simulate — stands in a
synthetic server that writes analytic-truth results so harvest/analyze/report run end-to-end.
With --sweeps N the full ADAPTIVE loop runs: each sweep after the first draws its trajectory
bases from EE-weighted refinement windows (M3, spec §7), and analyze flips status.converged
once the active set is stable across `stable_sweeps` consecutive sweeps.

The synthetic QoI is pipeline mechanics, NOT physics:  SyntheticQoI(ν) = 5·sqrt(1e-5/ν) [-]
(monotone decreasing; single value per run ⇒ harvested mean equals the closed form exactly).
Real validation of the estimators lives in tests/test_m*.py against analytic families.

Usage:  python3 make_sample_data.py --project ../Demo4a/Demo4a --study visc-scan-001 \
            [--simulate] [--r 3] [--sweeps 2]
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sweep import config, identity, vectorio
from sweep.cli import main as cli_main


STUDY_CFG = """\
# xc-sweep sample study: Air kinematic-viscosity scan on the nano-valve plunger system.
# Fixture data — regenerating this script overwrites its own study directory by design.
study.name={name}
study.base=../../demo4/Actuator/nano_valve_plunger_1_stl/nano_valve_plunger_1_stl.xcs
qoi.keys=SyntheticQoI               # synthetic pipeline-mechanics QoI (see --simulate); real studies name property keys here
override.target=physical_constants
param.KinematicViscosity.min=1.0e-05      # m²/s  (kinematic ν; SI global)
param.KinematicViscosity.max=2.0e-05      # m²/s
sampling.method=morris
sampling.runs={n_runs}              # == r*(k+1): exactly the Morris minimum (S203 stays quiet)
sampling.trajectories={r}
sampling.converge.stable_sweeps=2   # M3: active set stable across 2 consecutive sweeps ⇒ converged
study.max_sweeps=4
driver.backend=fs
"""

NU_MIN, NU_MAX = 1.0e-05, 2.0e-05      # m²/s — kinematic viscosity bounds of the scan


def synthetic_response(nu: float) -> float:
    """SyntheticQoI(ν) = 5·sqrt(1e-5/ν) [-] — monotone decreasing; analytic truth for tests."""
    return 5.0 * (NU_MIN / nu) ** 0.5


def _latest_sweep_dir(study_dir: Path):
    data = study_dir / "_study_data"
    sweeps = sorted(p for p in data.glob("sweep_*") if p.is_dir()) if data.exists() else []
    return sweeps[-1] if sweeps else None


def simulate_latest_server(study_dir: Path) -> int:
    """Stand in for xcompute-server: write analytic results for every non-complete run."""
    sweep_dir = _latest_sweep_dir(study_dir)
    if sweep_dir is None or not (sweep_dir / "manifest.cfg").exists():
        return 0
    manifest = config.load_cfg(sweep_dir / "manifest.cfg")
    run_ids = sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2})
    n = 0
    for rid in run_ids:
        if manifest.get(f"run.{rid}.status") == "complete":
            continue                                   # resume-aware: never overwrite server truth
        nu = float(manifest[f"run.{rid}.delta.KinematicViscosity"])          # m²/s
        out_dir = study_dir / "runs" / rid / "_system_data" / "0"
        out_dir.mkdir(parents=True, exist_ok=True)
        vectorio.write_xco(out_dir / "SyntheticQoI.xco", "SyntheticQoI", [synthetic_response(nu)], units="")
        n += 1
    return n


def build_study(project_root, study_name: str, simulate: bool = False, r: int = 3, sweeps: int = 1) -> int:
    project = Path(project_root).resolve()
    study_dir = project / "_studies" / study_name

    if study_dir.exists():                       # fixture regeneration is destructive BY DESIGN — say so loudly
        print(f"removing previous sample study: {study_dir}")
        shutil.rmtree(study_dir)                 # baseline tree untouched (D2); only our own generated dir goes

    study_dir.mkdir(parents=True)
    n_runs = r * 2                               # k=1 ⇒ N = r·(k+1) = 2r — the Morris minimum exactly
    (study_dir / "study.cfg").write_text(STUDY_CFG.format(name=study_name, r=r, n_runs=n_runs))

    ident = identity.ensure(study_dir, app_version="sample")
    print(f"identity: study.id={ident['study.id']}  legacy_units={ident['units.legacy']}")

    rc = 0
    for sw in range(1, sweeps + 1):              # the adaptive loop: plan → (server) → harvest → analyze
        print(f"\n--- sweep {sw} ---")
        rc = cli_main(["plan", str(study_dir)])
        if rc != 0:
            return rc
        if simulate:
            n = simulate_latest_server(study_dir)
            print(f"simulated server: wrote SyntheticQoI results for {n} runs (analytic truth)")
        rc = cli_main(["harvest", str(study_dir)])
        if rc != 0:
            return rc
        rc = max(rc, cli_main(["analyze", str(study_dir)]))

    print()
    cli_main(["report", str(study_dir)])
    cli_main(["status", str(study_dir)])
    return rc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--study", default="visc-scan-001")
    ap.add_argument("--simulate", action="store_true", help="write synthetic analytic results (stands in for the server)")
    ap.add_argument("--r", type=int, default=3, help="Morris trajectories (N = r·(k+1) evaluations per sweep)")
    ap.add_argument("--sweeps", type=int, default=1, help="adaptive sweeps to run (≥2 exercises refinement + convergence)")
    args = ap.parse_args()
    return build_study(args.project, args.study, simulate=args.simulate, r=args.r, sweeps=args.sweeps)


if __name__ == "__main__":
    sys.exit(main())
