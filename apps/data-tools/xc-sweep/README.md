# xc-sweep

**The ensemble orchestrator for XC-Messages projects.**

Every other app inspects one artifact at a time — geometry (`xc-meshqa`), model structure
(`xc-modelqa`), post-solve credibility (`xc-converge`). Nothing yet *multiplies* solves.
xc-sweep turns one baseline system plus a parameter table into many server runs, reduces the
results to sensitivities and distributions, and writes down why — adaptively: each sweep refines
the sampling plan from the previous sweep's evidence until the active set is stable.

> **It solves no physics.** Reductions are NumPy-scale at most; heavy numerics stay with
> xcompute-server / xcompute-client. The filesystem contract *is* the integration: xc-sweep
> writes variant systems in xcompute-compatible layout, the server loads them by cue and writes
> results back into each run's `_system_data/`. A gRPC control plane is anticipated but not assumed.

## Pipeline position

```
CAD -> xc-xfer -> xc-meshqa -> xc-modelqa / xc-copilot
                                     |
                       xcompute-server (baseline + entry-point datasets)
                                     |
   _studies/<name>/study.cfg  <-- xc-sweep plans & materializes here   <-- you are here
                                     |
              server queue executes runs/sXXXXX_rYYYYY systems on cue
                                     |
                harvest -> Morris/CDF -> update sampling plan (next sweep)
                                     |
        identity/status/manifest evidence  -->  xc-ledger credibility dossier
```

Complements, never overlaps: xc-converge varies *mesh refinement* for one QoI of one run;
xc-sweep varies *design parameters* across many runs of one baseline system.

## Commands

| command | purpose |
|---|---|
| `new <study-dir> --base <xcs>` | scaffold a study directory with validated `study.cfg` |
| `plan` | expand the Morris design + materialize variants (resume-aware; sweep ≥2 refines from prior evidence) |
| `harvest` | reduce server-written `_system_data` into `qoi.jsonl` + statuses (SI-normalized, stale-study gate) |
| `analyze` | Morris μ\*/σ + empirical CDF → `results.json`; convergence criteria flip `status.converged` |
| `report` | markdown dossier: run table, sensitivity rankings, quantiles |
| `evidence` | write the xc-ledger gate report (`_study_data/gate_report.json`) — platform envelope + verbatim findings |
| `verify` | re-hash every identity input; a single flipped byte fails loudly (S601) |
| `status` | print `status.cfg` for humans/CI/server display |

```bash
python3 xc-sweep.py plan _studies/my-study          # exit codes: 0 Complete, 3 Warning, else Error
bash tests/run_tests.sh                             # hermetic suite (no server, no network)
python3 make_sample_data.py --project <demo> --study visc-scan-001 --simulate --sweeps 2
```

## The adaptive study loop

**Study** ⊃ **Sweep(s)** ⊃ **Run(s)**. Sweep 1 screens the full range (Morris elementary effects,
N = r·(k+1)); each later sweep draws trajectory bases from EE-weighted refinement windows computed
off the latest analyzed sweep — budget concentrates where effects were large. Convergence wakes at
≥2 analyzed sweeps: active-set stability across `stable_sweeps` consecutive sweeps plus optional
relative QoI-spread tolerance. Estimator ladder per spec §7: Morris+CDF now; Sobol′ when screening
narrows factors and budget allows; adjoint gradients the moment a server writes an assembled
Jacobian into `Record64.matrix` (schema-native — no proto change needed). Gradients are optional
enrichment, never a requirement.

## On-disk contract (full spec: `docs/SPEC-v1.0.md`)

```
<project>/_studies/<name>/          `_` prefix ⇒ directory scans skip it; explicit cue-loads fine
├── study.cfg                       human intent → Messages::Variables (flat dotted keys, no sections)
├── runs/sXXXXX_rYYYYY/             variant.xcs (+ deterministic .json mirror) + server-written _system_data/
└── _study_data/                    identity.cfg · status.cfg · sweep_XXXXX/{manifest.cfg, qoi.jsonl, results.json}
```

Ownership of bytes: the server owns baselines and `_system_data`; xc-sweep owns `study.cfg` (human),
everything under `_study_data`, and `runs/*/variant.*`. Baseline systems are **never mutated** —
studies are discovered by scanning `_studies/*/study.cfg` + reading `status.cfg`. Determinism rule:
identical inputs ⇒ byte-identical generated files; only `status.updated` carries wall clock, and it
never feeds a hash. Study identity is a content hash (SHA-256 of study.cfg ‖ baseline ‖ geometry
digests), so any changed input creates a new record instead of silently reusing one.

## What the code knows about XC data (all verified against production Demo4a files)

* **Cross-validation gate:** official `concept_pb2` parsing agrees with the surgical TLV decoder on
  **47/47** production `.xcs` files, and deterministic serialization reproduces every one
  **byte-exact** — both override lanes inherit that preservation guarantee.
* **`Meta.series` is the data-directory name** (`"_system_data"` / `"_geometry_data"`), not an
  ensemble label; study grouping lives in manifests only.
* **Legacy length units have a concrete shape:** `meta.length_units`(40) = mm present while
  `geometric_length_units`(41) absent → proto3 default m. Expected on pre-spec-change files:
  demoted to INFO so known-legacy trees audit exit 0 (xc-converge precedent).
* **`local_transform` is stored packed** despite its non-packed declaration — the wire layer keys
  on field numbers only and never assumes schema wire types.
* **Property keys carry `|`**, which cfg key charsets cannot express — QoI results therefore live
  in per-sweep JSONL helpers while manifests stay pipe-free cfg.
* **Units are dimensional facts:** `KinematicViscosity` is m²/s (kinematic ν); dynamic viscosity μ
  lives in `Viscosity|Reference` as kg/(m·s). Unknown unit strings keep raw values + S404 — never guessed.

## Finding codes

| range | domain | examples |
|-------|--------|----------|
| S1xx | study spec & entry points | S102 base missing, S105 required key absent / parameter not in baseline variables |
| S2xx | sampling plan validity | S201 bounds inverted, S203 runs below Morris minimum, S204 window widened (INFO) |
| S3xx | materialization | S301 override type mismatch, S302 unresolvable ref preserved verbatim (INFO), S304 target deferred |
| S4xx | harvest completeness | S401 no server results yet, S403 QoI key absent, S404 unknown units — raw kept (INFO) |
| S5xx | statistical validity | S501 too few runs for σ interpretation |
| S6xx | evidence & provenance | S601 digest mismatch on verify, S602 identity drift |

Exit codes: **0** Complete, **3** Warning, **1** Error — platform Status semantics (clean = 21).

## Build & test

```bash
python3 bindings/build.py          # protoc → bindings/python (+ deterministic BUILD_MANIFEST.cfg)
bash tests/run_tests.sh            # hermetic: no server, no network; Demo4a tests skip if absent
XC_SWEEP_DEMO4A=/path/to/Demo4a bash tests/run_tests.sh   # integration hook against a real tree
```

Runtime: Python 3.10+, protobuf (bindings generated locally; schema/ travels with its README and
LICENSE as the XC-Messages license requires). `schema/` files are verified in-suite against their
GitHub git-blob identities — provenance, not trust.

## Verification record (analytic truth, not plausibility)

* **Linear exactness:** Morris EEs recover coefficients of f = x₁+2x₂ exactly (μ\* = {1.0, 2.0} to 1e-12).
* **End-to-end chains:** TQoI=3·TestConst → harvested means bit-exact, analyze μ\*=3.0±1e-9, σ<1e-9;
  script.variables path with TQoI=3v+1 on [0.5,2] m/s → μ\*=4.5=3·(hi−lo) exactly.
* **Ishigami family:** x₂ dominates μ\* across every seed/r tested (known a=7 structure); σ(x₁) carries
  the interaction flag; x1/x3 ordering is seed-sensitive through b·x₃⁴·sin(x₁) — documented, not asserted.
* **Demo hand-check by calculus:** on SyntheticQoI(ν)=5√(1e-5/ν), sweep-1 μ\*=1.247 vs |dR/du|≈1.36 at
  mid-range — the estimator validates independently of its own tests.
* **Determinism:** double-build reproduces every generated file byte-exact; cross-project variants identical.
* **Tamper probe:** one flipped geometry byte → S601 ERROR, exit 1; restored → clean.

## Roadmap

| milestone | deliverable | status |
|---|---|---|
| M0–M1 | scaffold, cfg codec conformance, wire layer (byte-exact gate), plan/materialize/harvest/analyze | done (v0.1–0.2) |
| M2 | schema vendoring + bindings, pb2 cross-validation (47/47), script.variables override path | done (v0.3.0-pre) |
| M3 | adaptive loop: refinement windows, convergence criteria, two-sweep demo on Demo4a | done (v0.3.0) |
| M4 | evidence dossier hardening + xc-ledger handoff (`evidence` → gate_report.json, ledger envelope verified against its README) | done (v0.4.0) |
| M5 | hypervisor registration polish: category **`data-tools`** decided; screenshots via the shared termshot kit (PNGs generated inside a messages checkout) | packaging done — awaiting PR + screenshot generation in-repo |

Mode C (DAQ / xcompute-edge ingestion) remains out of scope by decision, mirroring xc-converge:
real-world data is standardized into XC form before it reaches this app.
