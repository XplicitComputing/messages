# xc-sweep — Specification v1.0 (FROZEN)

**Status:** frozen 2026-12-24, pending M0 implementation.
**Author:** ProtoAI (Xplicit Computing scientific reasoning assistant), with decisions confirmed by the platform owner.
**Home (eventual):** `apps/data-tools/xc-sweep` in github.com/XplicitComputing/messages — auto-registers in the AHI Hyperspace deck via its category directory.

> Rule of thumb governing this document: *establish things that are known before trying to resolve the unknown.*
> §12 separates **Established** (verified against schema, production Demo4a files, and xc-converge precedent)
> from **Deferred** (unknowns, each with an explicit trigger for resolution).

---

## 0. Provenance of decisions

| ID | Decision | Confirmed by |
|----|----------|--------------|
| D1 | Study roots live under project-level `_studies/` (`_` prefix ⇒ `importDirectory` never mistakes them for subsystems) | owner |
| D2 | Baseline `.xcs` is **never mutated** — no annotation blocks. Server discovers studies by scanning `_studies/*/study.cfg` + reading `status.cfg`, and displays state to users | owner |
| D3 | All-cfg storage contract (`.cfg` ↔ `Messages::Variables`). JSONL/CSV only as optional app-local export helpers, never as storage | owner ("as much as you can with *.cfg") |
| D4 | Run ids are sweep-scoped sequential: `sXXXXX_rYYYYY`, five digits each. Content digests live in manifests; dedup becomes planner *policy*, not identity | owner |
| D5 | Server tolerates out-of-tree relative references in `System.referenced_files` (geometry linked, never copied) | owner ("it should tolerate it") |
| D6 | No `Messages::Study` proto for now — all-cfg may prove sufficient; revisit only on an interop failure | owner ("define later") |
| V1 | Explicit cue-load of systems under `_`-prefixed ancestors **works** (scan-skip and explicit-load are distinct server code paths) | owner confirmed |
| Q8 | Variant systems emit a deterministic `.json` mirror alongside `variant.xcs` (platform always pairs them; client display may expect it) | owner ("yes") |
| SB | Scope boundary: one study binds to exactly **one** baseline system in v1; multi-system/coupled sweeps deferred | owner ("correct") |

Corrections carried from earlier drafts (superseded by verified evidence):
- `Meta.series` is the *data-directory name* (`"_system_data"` / `"_geometry_data"`, observed in Demo4a), **not** an ensemble label. Variants keep their own `_system_data` series; study grouping lives only in manifests.
- The xc-converge cfg codec silently skips `[section]` headers (key regex requires `key=value`). **No ini sections** — namespaced dotted keys are the section mechanism, which also satisfies the unique-key requirement.
- JSONL manifests were dropped: converge's `format_cfg` writes floats via `repr()`, giving exact double round-trip in cfg text.

---

## 1. Purpose & ecosystem position

xc-sweep is the **ensemble orchestrator**: it multiplies solves and turns them into evidence,
sensitivity rankings, and surrogate-ready data. It solves no physics — xcompute-server does all heavy work.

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

## 2. Concept: the adaptive study loop

Three nouns (names reflect intent):

- **Study** — one adaptive campaign rooted at `_studies/<name>/`, bound to one baseline system.
- **Sweep** — one plan → materialize → execute → harvest pass; ids `sXXXXX`.
- **Run** — one parameter point = one variant system = one server job; ids `rYYYYY`.

```
entry-point data ──> PLAN ──> MATERIALIZE ──> [server queue executes on cue] ──> HARVEST
                          │            │                                          │
                          │     runs/sXXXXX_rYYYYY/variant.xcs              _system_data/*.xco
                          ▼            (xcompute-compatible layout)               │
                sampling policy <── UPDATE sensitivities & plan <── REDUCE QoIs ──┘
                          │
                 converged? ── no ─> next sweep        yes ─> evidence dossier
```

Two pluggable interfaces from day one:
- `StudyDriver` — `FsDriver` (v1, filesystem contract below); `GrpcDriver` reserved (manifests double as future RPC payloads).
- `SensitivityEstimator` — Morris + empirical CDF in v1; Sobol and AdjointGradient slot in behind the same interface. Gradients are **optional enrichment, never a requirement** (non-FEM methods lack an assembled Jacobian).

## 3. On-disk contract (Established)

```
Demo4a/                                # project root — baseline bytes NEVER mutated (D2)
├── Demo4a.xcs / .json                 # server-owned hierarchy, untouched
├── demo4/…                            # shared geometry (.xcg) stays in place
│
└── _studies/                          # D1: skipped by directory scans; explicit loads fine (V1)
    └── visc-scan-001/                 # STUDY root = one adaptive campaign
        ├── study.cfg                  # human intent -> Messages::Variables (§4.1)
        ├── runs/                      # materialized variant systems, loaded by explicit cue
        │   ├── s00001_r00001/         # D4: sequential ids, 5 digits each
        │   │   ├── variant.xcs        # authoritative System (binary protobuf) (§4.5)
        │   │   ├── variant.json       # deterministic mirror (Q8) — derived view, never edited
        │   │   └── _system_data/      # SERVER writes results here on cue (its native convention)
        │   └── s00001_r00032/…
        └── _study_data/               # generated campaign state — deterministic, timestamp-free
            ├── identity.cfg           # content-hash study id + input digests (§4.2)
            ├── status.cfg             # the ONE mutable file: display state for server (§4.3)
            └── sweep_00001/manifest.cfg   # run table for one sweep (§4.4)
```

**Path-frame discipline** (three frames, stated once, never mixed):
1. Paths inside `study.cfg` are relative to the **study root** (the directory containing it).
2. `run.<id>.dir` in manifests is relative to the **study root**.
3. `referenced_files` inside a `variant.xcs` are relative to the **variant system's own directory** — the server resolves them exactly as it does for baseline systems (Demo4a evidence: bare names resolve against the system dir).

Example from `_studies/visc-scan-001/runs/s00001_r00001/` back to shared geometry at project root:
`../../../../demo4/Actuator/nano_valve_plunger_1_stl/nano_valve_plunger_1.xcg`

**Ownership of bytes:** server owns baseline systems and everything under any `_system_data`;
xc-sweep owns `study.cfg` (human-edited), everything under `_study_data`, and `runs/*/variant.*`.
xc-sweep never writes dot-prefixed backups or dated snapshots (platform conventions observed in Demo4a).

**Determinism rules:** identical inputs ⇒ byte-identical generated files (`identity.cfg`, manifests,
variants, mirrors). Only `status.cfg` carries a wall-clock field (`status.updated`) — it is state for
display, never an input to any hash. Re-running `plan` on unchanged spec reproduces the same bytes;
changed findings produce new digests, which is the point (converge philosophy: every stop contributes
an attributable change instead of incidental churn).

## 4. File formats & key tables (Established)

All storage files are flat `<key>=<value>` cfg per the verified codec (§5). Keys are globally unique
within each file; dotted prefixes namespace them. Unknown keys ⇒ W-finding S1xx and ignored (forward compatibility).

### 4.1 `study.cfg` — human intent → `Messages::Variables`

| key | type | meaning |
|-----|------|---------|
| `study.name` | string | unique within `_studies/`; matches directory name |
| `study.base` | path | baseline system `.xcs`, relative to study root (e.g. `../../demo4/Actuator/nano_valve_plunger_1_stl/nano_valve_plunger_1_stl.xcs`) |
| `study.entry` | pathlist | optional `;`-separated entry-point run dirs/projects used for normalization & unit sanity before sweep 1 |
| `qoi.keys` | pklist | `;`-separated serialized property keys to reduce from results (`PROPERTY\|MODIFIER`) |
| `override.target` | enum | `script.variables` \| `physical_constants` — one per study in v1 (SB) |
| `param.<name>.min` / `.max` | literal-inferred | sweep bounds; `<name>` = variable key or constants PK depending on target |
| `sampling.method` | enum | `morris` (v1); `sobol`, `adjoint` reserved (§7) |
| `sampling.runs` | int32 | runs per sweep; below `r·(k+1)` ⇒ S5xx validity finding |
| `sampling.trajectories` | int32 | Morris trajectories *r* (default 6, min 4) |
| `sampling.converge.stable_sweeps` | int32 | consecutive sweeps with unchanged active set ⇒ converged (default 2) |
| `sampling.converge.spread_tol` | double | optional relative QoI-spread tolerance; absent = criterion inactive |
| `study.max_sweeps` | int32 | hard cap (default 8) |
| `driver.backend` | enum | `fs` (v1); `grpc` reserved |

### 4.2 `_study_data/identity.cfg` — content-addressed identity (deterministic)

```
study.id=sha256(canonical study.cfg ‖ baseline .xcs bytes ‖ sorted geometry digests)[:16]
spec.version=1.0
app.version=<semver>
digest.baseline=<sha256 of baseline .xcs>
digest.geometry.<i>=<sha256 per existing referenced geometry file>
units.length_system=<enum value + name, e.g. "2 (mm)">     # meta.length_units, read independently
units.geom_length=<enum value + name>                       # meta.geometric_length_units
units.legacy=true|false                                     # §6 demotion rule applied?
```

`verify` re-hashes every input; a single flipped byte fails loudly (S6xx — converge E605 analog).

### 4.3 `_study_data/status.cfg` — display state for server discovery (D2)

```
status.sweeps=<int completed>          status.runs.total=…   status.runs.complete=…
status.runs.failed=…                   status.runs.pending=…
status.converged=true|false            status.updated=<unix seconds — only mutable timestamp in contract>
```

### 4.4 `_study_data/sweep_XXXXX/manifest.cfg` — one sweep's run table (rewritten at harvest; rows sorted by id)

```
manifest.sweep=00001
run.<id>.dir=runs/<id>                          # <id> = sXXXXX_rYYYYY
run.<id>.status=planned|materialized|complete|failed|reused
run.<id>.delta.<key>=<value>                    # override as written into the variant
run.<id>.variant_sha=<sha256 of variant.xcs bytes>
run.<id>.qoi.<PK>=<double>                      # SI-normalized reduction, present after harvest
run.<id>.reuse_of=<id>                          # reserved (v2 dedup policy under D4)
```

Resume semantics: `plan`/`harvest` skip runs with `status=complete`; an interrupted study continues by
simply re-running the commands. Cross-sweep reuse of identical parameter points is a *planner policy*
(`reuse_of`), recorded but not required in v1.

### 4.5 Variant materialization rules (frozen)

Given baseline `System` and one sampled delta:

1. Parse baseline `.xcs` as protobuf; re-serialize with canonical settings (converge verified byte-exact round-trips on 54 production files — safe).
2. Set `meta.name = <run id>`, `meta.directory` accordingly; clear session-scoped values (`uid`, parent uid) — the server assigns them on load. Keep `meta.series = "_system_data"` (server writes results there); reset `iteration` to 0.
3. Apply overrides per `override.target`:
   - `script.variables`: merge into the correct Script bucket following converge's `system_variables()` order semantics (script → before → after); delta value type must match the existing variable's type bucket, else S3xx finding and run marked failed.
   - `physical_constants`: locate the `Record64.data` entry by property-key name; set values; units string untouched (recorded in identity).
4. Rewrite `referenced_files`: entries that resolve against the baseline directory become relative paths from the variant directory to the *same on-disk file* (geometry linked, never copied — D5); unresolvable entries are preserved verbatim with an INFO finding (Demo4a itself lists a source STL that is absent from the tree — precedent: preserve, don't prune).
5. Everything else byte-identical to baseline (minimal diff ⇒ reviewable variants).
6. Write `variant.xcs` (authoritative) + `variant.json` mirror (Q8): UTF-8, `sort_keys=True`, compact separators, floats via `repr()` — deterministic bytes; camelCase field naming follows the platform mirror shape observed in Demo4a (`meta.name`, `referencedFiles`, `physicalConstants…`). The mirror is a derived view: on any conflict, `.xcs` wins.
7. Never write dot-prefixed backups or dated snapshots from xc-sweep.

## 5. cfg codec conformance (Established — verified against `xc-converge/converge/config.py`)

- Line regex: `^\s*([A-Za-z_][\w.\-/]*)\s*=\s*(.*?)\s*$` — dotted/dashed/slash keys legal; non-matching lines (including `[section]` headers) are skipped.
- Whole-line comments start with `#` or `;`. Inline comments only when whitespace-preceded and the value is unquoted (paths may contain `#`/`;`).
- Type inference follows the literal, as an engineer expects:

  | literal | type | Variables bucket |
  |---------|------|------------------|
  | `true` / `false` | bool | `bool_names/values` |
  | `42`, `-7` | int32 | `int_*` |
  | `3.14`, `1e-3` | double | `double_*` |
  | anything else | string | `string_*` |

- `format_cfg` writes floats via `repr()` ⇒ **exact double round-trip** in cfg text (this is why JSONL storage was eliminated).
- xc-sweep vendors this codec convention (same rules, same fidelity guarantees) so every file it writes is readable by the server's existing `config.hpp/config.cpp` machinery — directly serving D2 discovery/display without new parsing on the C++ side.

## 6. Units & legacy-data handling (Established)

- Global physical quantities in SI; user-defined local length units per system at runtime.
- Read `meta.length_units` and `meta.geometric_length_units` **independently** (converge U-series precedent). Demo4a leaves declare mm geometry with a 0.001 global transform to metre bounds — the known-wrong legacy declaration (spec change) is *expected*, not an error.
- Legacy-scale findings demote to INFO; **Demo4a-shaped fixtures must audit exit 0** (converge's verified behavior). Exit codes stay reserved for real problems in current data.
- QoI analysis normalizes to SI via the effective scale (declared units × transform); declared values recorded in `identity.cfg`; normalized values written to manifests with units documented in the report.

## 7. Sensitivity methods (v1 Established; ladder Deferred with triggers)

**v1 — Morris screening + empirical CDF.**
- Elementary effects on *r* trajectories over each factor's `[min, max]` grid; report μ\* (absolute mean EE → activity ranking) and σ (spread → nonlinearity/interaction flag). Active set = top-*m* factors by μ\*, *m* documented in the report.
- Per-QoI empirical CDF with quantiles q05/q25/q50/q75/q95 recorded per sweep; Pareto front when multiple QoIs are specified.
- Validity guard: `sampling.runs < r·(k+1)` ⇒ S5xx warning (σ interpretation degrades).

**Deferred ladder — each with an explicit trigger:**

| method | trigger to implement | contract hook |
|--------|----------------------|---------------|
| Sobol′ variance indices (Saltelli sampling) | Morris stage complete AND budget allows ≫ *k* runs; factors narrowed by screening | same estimator interface; manifests already carry per-run deltas + QoIs |
| Adjoint / derivative-based local sensitivities | server writes an assembled Jacobian into a run's `Record64.matrix` (`SparseMatrix` — schema-native, no proto change needed) | exact dQoI/dθ at one adjoint solve regardless of *k*; graceful degradation to FD/screening when absent |
| Bayesian / expected-improvement sampling policy | adaptive loop proven with heuristic densification; user demand for optimization-grade guidance | planner interface only — storage contract unchanged |

Method provenance (which estimator, assumptions, sample sizes) is recorded in the report so xc-ledger can cite it as credibility evidence — risk-informed style (ASME VVUQ40 / AIAA G-077 family), without hard-coded clause numbers we have not verified.

## 8. Finding codes & exit semantics (Established)

Exit: **0** Complete, **3** Warning, **1** Error — platform convention (Status enum; clean = 21).

| range | domain | examples |
|-------|--------|----------|
| S1xx | study spec & entry points | unknown key ignored; base missing/unreadable; entry point absent |
| S2xx | sampling plan validity | bounds inverted; degenerate factor (min==max); runs below Morris minimum |
| S3xx | materialization | override type mismatch; geometry ref unresolvable (INFO if preserved verbatim); variant write failure |
| S4xx | harvest completeness | `_system_data` missing/empty; stale outputs; QoI key absent from results |
| S5xx | statistical validity | too few runs for σ interpretation; non-monotone CDF anomaly flags |
| S6xx | evidence & provenance | digest mismatch on verify (single flipped byte fails); identity drift after spec edit |

## 9. CLI surface (Established)

| command | purpose |
|---------|---------|
| `new <study-dir> --base <xcs>` | scaffold a study.cfg with validated keys |
| `plan` | expand sampling → manifest rows (`planned`) + materialize variants (+ mirrors); skip complete runs |
| `harvest` | read server-written `_system_data`, reduce QoIs (SI-normalized), update manifests/status; verify digests |
| `analyze` | Morris μ\*/σ, CDF quantiles, Pareto front → per-sweep summary + active-set tracking |
| `report` | human dossier: `study-report.md` (+ optional csv export helper) — documentation artifact, not storage |
| `verify` | re-hash every input against identity.cfg; tamper detection (S6xx) |
| `status` | print status.cfg for humans/CI |
| `demo` | hermetic analytic-truth run on a Demo4a-shaped tree (§10) |

## 10. Testing & verification strategy (Established — converge's culture: analytic truth, not plausibility)

- Hermetic suite (`tests/run_tests.sh`): no server, no network, no external data; runs after `bindings/build.py`.
- `make_sample_data.py` builds (a) a Demo4a-shaped mini-tree (nested systems, linked geometry refs, legacy mm declarations with 0.001 transform, empty `_system_data`) and (b) an analytic-truth family — Ishigami-type QoI function with *known* active set and known variance decomposition.
- Asserted exactly: Morris recovers the known active set; CDF quantiles match empirical values; variant re-serialization is byte-exact on untouched fields; reference rewriting resolves on disk; legacy-unit demotion keeps exit 0 (Demo4a requirement); resume skips complete runs; `verify` catches a single flipped input byte.
- Integration hook (opt-in, converge-style env vars): run against a real project tree when available.

## 11. Established vs Deferred (the governing principle, made structural)

**Established — built on verified facts:** filesystem contract; all-cfg storage with exact float fidelity; sequential run ids + digest-based provenance; single-baseline-system studies; geometry linking via `referenced_files`; `.json` mirrors; Morris+CDF v1; legacy-unit INFO demotion; explicit-load-under-`_` (owner-confirmed); discovery-by-scan replacing baseline annotation.

**Deferred — unknowns, each with a trigger:** gRPC driver (trigger: remote/multi-user queue need; manifests already double as payloads); Sobol (post-screening budget); adjoint gradients (server-side `Record64.matrix` availability); multi-system/coupled studies (queue semantics for coupled runs defined); `Messages::Study` proto (only if cfg interop fails — D6); cross-sweep dedup policy (observed repeated samples in practice).

## Appendix A — M0 scaffold plan

```
apps/data-tools/xc-sweep/
├── xc-sweep.py                  # thin CLI entry (converge pattern)
├── sweep/
│   ├── cli.py                   # command dispatch, exit codes 0/3/1
│   ├── config.py                # vendored cfg codec conformance (§5 rules verbatim)
│   ├── identity.py              # content-hash ids, digest registry, verify
│   ├── materialize.py           # variant.xcs/.json generation per §4.5
│   ├── harvest.py               # _system_data discovery, QoI reduction (SI-normalized)
│   ├── morris.py  cdfstats.py   # v1 estimators behind SensitivityEstimator interface
│   ├── codes.py                 # S1xx–S6xx finding registry
│   └── report.py                # markdown dossier + optional csv helper
├── schema/                      # the four *.proto + README + LICENSE (XC-Messages license requires travel)
├── bindings/build.py            # protoc -> bindings/python (+ schema manifest), converge pattern
├── tests/run_tests.sh           # hermetic suite (§10)
├── make_sample_data.py          # Demo4a-shaped tree + Ishigami analytic family
└── README.md                    # pipeline position, commands, finding codes (converge-style)
```

## Appendix B — Demo4a evidence notes (grounding observations)

- `meta.series = "_system_data"` on solve systems; geometry systems report `data series '_geometry_data'` in sysInfo.
- Leaf parts declare mm (`lengthUnits: 2`) with `globalTransform = diag(0.001, 0.001, 0.001, 1)` to metre bounds — the known-wrong legacy geometric declaration (spec change); converge audits Demo4a exit 0 by demoting these to INFO.
- `physicalConstants` ("Air": MolarMass, Temperature|Reference, SpecificHeat|Ratio, ThermalConductivity, KinematicViscosity, SutherlandTemperature, Viscosity|Reference, Permittivity — each with unit strings) inherited identically from root to every leaf.
- `referencedFiles` are bare names resolved against the system directory; Demo4a lists a source STL (`Nano-Valve-Plunger-1.STL`) that is absent from the tree → preserve-unresolvable-refs rule (§4.5 step 4) has production precedent.
- Hierarchy via `children` (names) + session uids; `_system_data/0/` directories exist but are empty (geometry-only baseline); `solver: NONE`, `0 params`.
- Platform backup conventions observed: dot-prefixed hidden copies and dated snapshots (`wed_sep_16_21_46_33_2026.*`) — xc-sweep never writes these.
- Every `.xcs` is paired with a camelCase `.json` mirror (basis for Q8).

**Erratum v1.0.1 (M0 verification, 2026-12-24):**
- `KinematicViscosity` carries units **m^2/s** (kinematic ν = 1.33e-05 for air); dynamic viscosity μ lives in
  `Viscosity|Reference` as kg/(m·s) = 1.72e-05. Dimensional analysis caught the mislabel before any sweep ran.
- Concrete shape of the legacy declaration: `meta.length_units`(40) = 2 (mm) **is present** in production binaries
  while `geometric_length_units`(41) is **absent** → proto3 default 0 = m. §6's INFO-demotion rule applies as written.
- `local_transform` is stored *packed* (wt2) despite its non-packed proto declaration — the wire layer keys on field
  numbers only and never assumes schema wire types (verified by the 21-file byte-exact no-op gate).

**Erratum v1.0.2 (M1/M2 implementation record, 2026-12-24):**
- §4.4 addenda: per-sweep `qoi.jsonl` + `results.json` helpers under `_study_data/sweep_XXXXX/`. Rationale: property
  keys carry `|`, which the cfg key charset `[A-Za-z_][\w.\-/]*` cannot express — D3's "only if required" clause is
  now demonstrably required. Manifests stay pipe-free cfg.
- §4.4 addendum: design-metadata keys `run.<id>.ee.traj/.step/.factor` enable resume-robust elementary-effect
  reconstruction from the manifest alone (no design regeneration needed after a restart).
- Convention: `manifest.sweep` values are UNPADDED integers in cfg — the codec type-infers "00001"→int 1, which would
  drift bytes on every resume; padded forms live only in directory/run-id names.
- §8 addendum codes: S105 (required key missing/empty — ERROR), S304 (unsupported override target — WARN; retired for
  `script.variables`, implemented at M2), S404 (unknown unit string — INFO, raw value preserved, never guessed).
- Appendix A status: schema vendored into `schema/` — six files verified against their GitHub git-blob identities
  (vector 30f51d79…, spatial 418dd780…, meta e9b89889…, concept d7675720…, LICENSE 74abcecc…, README 031d7799…);
  `bindings/build.py` generates Python bindings + a deterministic BUILD_MANIFEST.cfg (protoc 3.20.3 ↔ runtime 7.36.2)
  and refuses to build without the license-required README/LICENSE travel files.
- §4.5 addendum: `override.target=script.variables` implemented via official bindings with fail-fast pre-validation
  (unknown parameter → S105 abort BEFORE any materialization — no partial sweeps; type-bucket mismatch → S301) and a
  byte-preservation guarantee established by the cross-validation gate: official deterministic serialization reproduces
  all 47 Demo4a production files byte-exact, with 47/47 semantic agreement against the TLV decoder (test_m2).
- Suite status: test_m0 16 + test_m1 13 + test_m2 10 = **39/39 green**.

**Erratum v1.0.3 (M4, 2026-12-24):**
- New command `evidence <study_dir>` writes `_study_data/gate_report.json` — the xc-ledger handoff:
  platform envelope (`tool`, `version`, `status{code,name}`, `timestamp`, `inputs`) + verbatim S-code
  findings + `study_summary` (identity, estimator provenance, per-sweep counts, convergence state).
  Ledger ingests via `record --gate`; correlation keys are basename+size; sha256 digests cross-check
  against identity.cfg. Contract verified against xc-ledger's README, not assumed.
- Status enum: Complete=21 verified against the ledger README ("a clean run is recorded as Complete
  (21)"); Warning/Error JSON codes follow exit semantics (3/1) pending platform-enum confirmation —
  flagged in code (`dossier._STATUS_MAP`), not hidden.
- Determinism exception: `timestamp` is the report's event mark (same role as `status.updated`); every
  other field is byte-stable for identical inputs and test-locked (test_m4).
- Suite status: m0–m4 = **57/57 green**.
