# xc-sweep example: sweep applied to the Demo4a filesystem (M1 artifact, regenerated 2026-12-24)

Study `visc-scan-001` — Air kinematic-viscosity scan on the nano-valve plunger baseline.
study.id = `ab194740dd84c478` · Morris design r=3, k=1 ⇒ N = r·(k+1) = 6 evaluations on an 8-level grid.
QoI is **synthetic pipeline mechanics** (SyntheticQoI(ν) = 5·√(1e-5/ν) [-], written by `--simulate` standing in for
xcompute-server); real validation lives in tests/test_m1.py against the Ishigami family and a linear exactness chain.

```text
Demo4a/Demo4a/                                     project root — baseline bytes NEVER mutated (D2)
│
├── Demo4a.xcs / .json                             root system · series="_system_data" · Air constants inherited by every leaf
│
├── demo4/
│   ├── Actuator/
│   │   ├── Bearings/nano_valve_plunger_bearing_{1..4}_stl/    4 parts, untouched (.xcg ≈ 4.8 MB each)
│   │   └── nano_valve_plunger_1_stl/           ◄── STUDY BASELINE — plunger · 179,964 nodes
│   │       ├── nano_valve_plunger_1.xcg        shared geometry (5.4 MB) — LINKED by variants, never copied (D5)
│   │       ├── _geometry_data/0/Area|Normal.xco   nodal area vectors [m²] · 8 B × 3 comp × 179,964 nodes exactly
│   │       └── _system_data/0/                  empty — solver: NONE (demo QoIs are synthetic analytic truth)
│   ├── Armature/                                 untouched hierarchy (5 parts)
│   └── Body/                                     untouched hierarchy (3 parts)
│
└── _studies/                                      D1: '_' prefix ⇒ importDirectory skips as subsystems; explicit cue-load OK (V1)
    └── visc-scan-001/                            STUDY — Air kinematic viscosity ν scan [m²/s], Morris design r=3, k=1 ⇒ N=6
        ├── study.cfg                             intent → Variables (§4.1); qoi.keys=SyntheticQoI (pipeline-mechanics demo)
        │
        ├── runs/                                 materialized variants — server loads by explicit cue, writes results back
        ├── s00001_r00001/                  ν = 1.428571e-05 m²/s · SyntheticQoI = 4.18330 [-] · status=complete
        │   ├── variant.xcs                   1.8 KB — baseline + §4.5 edits; TestConst-style patch on KinematicViscosity
        │   ├── variant.json                   2.1 KB — deterministic mirror (Q8)
        │   └── _system_data/0/SyntheticQoI.xco   simulated-server result (single value ⇒ harvested mean bit-exact)
        ├── s00001_r00002/                  ν = 1.571429e-05 m²/s · SyntheticQoI = 3.98862 [-] · status=complete
        │   ├── variant.xcs                   1.8 KB — baseline + §4.5 edits; TestConst-style patch on KinematicViscosity
        │   ├── variant.json                   2.1 KB — deterministic mirror (Q8)
        │   └── _system_data/0/SyntheticQoI.xco   simulated-server result (single value ⇒ harvested mean bit-exact)
        ├── s00001_r00003/                  ν = 2.000000e-05 m²/s · SyntheticQoI = 3.53553 [-] · status=complete
        │   ├── variant.xcs                   1.8 KB — baseline + §4.5 edits; TestConst-style patch on KinematicViscosity
        │   ├── variant.json                   2.0 KB — deterministic mirror (Q8)
        │   └── _system_data/0/SyntheticQoI.xco   simulated-server result (single value ⇒ harvested mean bit-exact)
        ├── s00001_r00004/                  ν = 1.857143e-05 m²/s · SyntheticQoI = 3.66900 [-] · status=complete
        │   ├── variant.xcs                   1.8 KB — baseline + §4.5 edits; TestConst-style patch on KinematicViscosity
        │   ├── variant.json                   2.1 KB — deterministic mirror (Q8)
        │   └── _system_data/0/SyntheticQoI.xco   simulated-server result (single value ⇒ harvested mean bit-exact)
        ├── s00001_r00005/                  ν = 1.285714e-05 m²/s · SyntheticQoI = 4.40959 [-] · status=complete
        │   ├── variant.xcs                   1.8 KB — baseline + §4.5 edits; TestConst-style patch on KinematicViscosity
        │   ├── variant.json                   2.1 KB — deterministic mirror (Q8)
        │   └── _system_data/0/SyntheticQoI.xco   simulated-server result (single value ⇒ harvested mean bit-exact)
        └── s00001_r00006/                  ν = 1.142857e-05 m²/s · SyntheticQoI = 4.67707 [-] · status=complete
            ├── variant.xcs                   1.8 KB — baseline + §4.5 edits; TestConst-style patch on KinematicViscosity
            ├── variant.json                   2.1 KB — deterministic mirror (Q8)
            └── _system_data/0/SyntheticQoI.xco   simulated-server result (single value ⇒ harvested mean bit-exact)
        │
        └── _study_data/                          generated campaign state — deterministic except status.updated (§3)
            ├── identity.cfg                      study.id=ab194740dd84c478 · legacy_units=true (§6 INFO demotion, exit stays 0)
            ├── report.md                         human dossier: run table + Morris μ*/σ + CDF quantiles
            └── sweep_00001/
                ├── manifest.cfg                   run table §4.4 + ee.traj/step/factor design metadata (resume-aware)
                ├── qoi.jsonl                      per-run QoI results — JSONL helper: property keys carry '|' which cfg keys cannot express
                └── results.json                   Morris μ*/σ, active set, CDF summaries (deterministic, sort_keys)
```

## Verification record (M1)

* **Suite:** 29/29 OK — M0 regression 16/16 + M1 13/13 (`tests/test_m0.py`, `tests/test_m1.py`).
* **Linear exactness:** EEs recover coefficients of f = x₁+2x₂ exactly (μ\* = {1.0, 2.0} to 1e-12) — consecutive-pairing estimator proven against hand-computable truth.
* **End-to-end chain:** TQoI = 3·TestConst tree → harvested means bit-exact; analyze returns μ\* = 3.0 (±1e-9), σ < 1e-9, active set correct.
* **Demo hand-check:** μ\*(KinematicViscosity) = 1.3898 matches |dR/du| ≈ 1.36 of R(u)=5/√(1+u) at mid-range — the estimator validates by calculus, not just by tests.
* **Ishigami (calibration printed in suite):** x2 dominates μ\* across all seeds/r tested (known a=7 structure); σ(x₁) carries the interaction flag; x1/x3 ordering is seed-sensitive through the b·x₃⁴·sin(x₁) term — documented property, not asserted.
* **Determinism:** cross-project byte-identical variants/manifests from identical inputs; resume re-plan materializes 0 and leaves manifest bytes unchanged (after fixing `manifest.sweep` zero-pad drift — cfg codec type-infers "00001"→int).
* **Finding paths live:** S302 INFO ×6 (dangling STL refs preserved verbatim, exit stays 0); S401/S403/S404 asserted in suite.

## Bugs caught during M0/M1 development (record kept honest)

| bug | caught by | fix |
|---|---|---|
| wt2 length-varint framing off-by-one desyncing nested parses | 21-file no-op gate | val_start set after framing bytes |
| Record64 double-descent + unwrapped field-12 TLV | isolation probe per edit op | descend-once structure; wrap rebuilt payload |
| EE pairing vs trajectory *base* (contaminates later EEs) | code review before tests | consecutive-row pairing in morris.py + analyze |
| `manifest.sweep=00001` → int drift on reload | resume-idempotency test | unpadded cfg value; padded forms live in names |
| delta values written as 1-element lists | end-to-end float() assertion | scalar writes (repr-exact) |
| identity.ensure wrote before mkdir | first plan run | mkdir parents in ensure() |


---

## M3 addendum (2026-12-24): the adaptive arc, live on Demo4a

The study was re-run with `--sweeps 2 --simulate`, exercising the full loop end-to-end:

* **Sweep 1** (full-range screening): μ\*(KinematicViscosity) = 1.247, σ = 0.542; convergence dormant (1 analyzed sweep).
* **Sweep 2** (refinement from sweep-1 evidence): window provenance recorded in the manifest —
  `manifest.focus.KinematicViscosity=0.142857…;1.0` (unit space); μ\* = 1.162, σ = 0.216;
  **status.converged=true** — active set stable across two consecutive sweeps (§7 criteria awake at ≥2).
* `_study_data/` now holds `sweep_00001/` + `sweep_00002/` (each: manifest.cfg, qoi.jsonl, results.json)
  plus the refreshed `report.md`; identity/status follow the determinism rules (§3).

**Statistical honesty note:** at r=3 (N=6), refinement windows interpolate between *observed* base
positions — they cannot extrapolate beyond them, so directional skew at tiny budgets is noise-dominated.
Directional behavior is locked by hand-computed unit tests (`test_m3.TestRefinementWindows`); raise `r`
as budget allows for sharper windows. This is documented in the e2e test docstring, not hidden.

**Suite record:** 52/52 green (m0:16 · m1:13 · m2:10 · m3:13) via `bash tests/run_tests.sh`.
