# xc-converge

**The post-solve verification gate for XC-Messages projects.**

Every other app inspects what goes *into* a solve — geometry (`xc-meshqa`), model structure
(`xc-modelqa`), definition quality (`xc-copilot`). Nothing yet inspects what comes *out*.
xc-converge reads the XC files xcompute-server wrote, decides whether the numbers can be
trusted, and writes down why.

> **It solves no physics.** Reductions are NumPy-scale; heavy numerics stay with
> xcompute-server / xcompute-client. An external app is handed XC files to load, may alter
> them, and the client uploads the result back into the system whose state it updates
> (`executeExternal`, or an interpreted `reload system`). xc-converge only loads and saves
> those files — and by decision stays **read-only**, reporting divergence instead of
> rewriting anyone's data.

## Pipeline position

```
CAD -> xc-xfer -> xc-meshqa -> xc-modelqa / xc-copilot
                                        |
                                xcompute-server (solve)
                                        |
              XC files (.xcs/.xcg/.xco, per iteration series)
                                        |
                          fieldlab (post-processing)
                                        |
                                  xc-converge   <-- you are here
                                        |
                     evidence record + validation verdict
```

## Commands

| command | purpose |
|---|---|
| `inspect <project>` | systems, entity counts, surface area, characteristic length *h* and its provenance |
| `audit <project>` | units, topology integrity, property-key layout, provenance findings |
| `keys <project>` | inventory every property key with dimensional validation against the registry |
| `qoi <project>` | reduce a field to sum/mean/min/max/rms with dimensions tracked |
| `study --qoi KEY <runs...>` | convergence study: measures *h* per level, reduces one quantity, reports GCI verdicts |
| `validate --qoi KEY --reference ref.xco` | comparison error against an XC reference datum, with uncertainty band |
| `config [--file a.cfg \| --from-xc s.xcs] [--to-xc out.xcs]` | application parameters between `.cfg` and `Messages::Variables` |
| `evidence [project] [--verify study.json]` | list or verify evidence records that live inside the XC tree |

```bash
xc-converge study run_coarse/ run_mid/ run_fine/ \
    --qoi Temperature --domain surface --standard all --evidence

xc-converge validate --qoi Temperature --reference reference/Temperature.xco \
    --run run_fine/ --config app.cfg --study-json evidence.json
```

Exit codes: **0** Complete, **3** Warning, **1** Error.

## What the code knows about XC data (all verified against production files)

* **Length units are SI-first**: 0 m … 8 mi; `spatial.proto` now agrees across all four
  declarations. Zero is a real declaration (metres), never "unset". Two per system —
  `meta.length_units` and `meta.geometric_length_units` — are checked independently.
* **Vector64 payloads are interleaved.** `Data::write()` memcpy's an Eigen row-major matrix
  and historically left the flag false, so files advertised planes while storing triples.
  Decoded as interleaved, `Area|Normal` reproduces topology-derived area-weighted nodal
  normals with max |cos| = 1.0000 on every Demo4a part; that agreement is asserted in tests.
* **`Area|Normal` is a nodal area vector**: exterior nodes carry the effective median-dual
  area with the node at its centre, interior nodes zero. It is a *vector* sum, so on curved
  surfaces its magnitude underestimates dual area — hence lumped weights are the default
  quadrature (they sum exactly to total surface area).
* **Property keys** are `PROPERTY|MODIFIER|...`, also the `.xco` file name. Serialized names
  sometimes differ from C++ symbols (`MisesStress` → `VonMisesStress`, `SignedDistance` →
  `Distance`). Components follow `nDim ** dimExponent`.
* **A refinement family is not an iteration series.** Iterations advance time; levels change
  *h*. Levels are supplied explicitly and *h* measured from each level's topology.

## Finding codes

| range | domain | examples |
|---|---|---|
| U1xx | units & consistency | U103 child/parent scale conflict, U105 geometry-vs-data units, U106 legacy provenance, U108 known-wrong registry dimensions |
| T2xx | topology integrity | T201 measures absent, T202 unwelded surface, T204 out-of-range connectivity |
| Q3xx | property keys & extraction | Q301 weight invariant, Q304 interleaved flag unreliable, Q305 geometry cross-check |
| C4xx | convergence | C401 too few levels, C403 not asymptotic, C405 non-uniform ratios, C406 missing QoI |
| V5xx | validation | V502 no reference uncertainty, V503 error outside band, V504 passes |
| E6xx | evidence & provenance | E602 fallback state used, E603 iteration series found |

Files saved before the SI-first length-unit change are annotated and their scale findings
demoted to INFO: legacy provenance is expected, so the exit code stays reserved for real
problems in current data. Demo4a audits to **exit 0** for that reason.

## Evidence lives in the tree

A study writes where the project's file policy says it belongs: shared material at the
**common parent**, small intrinsic records inside each run.

```
<common-parent>/_converge_data/<study-id>/study.json   family record (shared)
                                  /            study.md    human report
                                              study.csv    one row per level
<each-level>/_converge_data/<study-id>/qoi.json        that run's reduction
```

The `_` prefix matches `_system_data` and `_geometry_data`, so `System::load` and
`importDirectory` skip these directories: the evidence travels with the project without ever
being mistaken for a system. Study identity is a **content hash** of the inputs, not a
timestamp — identical bytes reproduce the same record, any change creates a new one, and
`evidence --verify` re-hashes every input so a single flipped byte fails loudly (E605).

xc-converge writes new files only. It never rewrites a `.xcs`; those stay owned by
xcompute-server, and the test suite asserts that writing evidence leaves every XC input
byte-identical.

## Findings travel back into XC files

With `--annotate`, verdicts are written where xcompute already looks for them:

* **`Vector64.comment`** — what this quantity measured, its *h*, and the findings for it;
* **`System.notes`** — a self-contained family verdict, appended last, because
  `system.cpp` reads only `notes(notes_size() - 1)` on load.

`Message::Rule` is deliberately unused: it maps a property key to the *algorithm* that can
produce it, which is not the statement "this value converged and validated".

Annotation is **deterministic**. Our block is tagged `[xc-converge]`; a previous xc-converge
block is replaced rather than stacked, other applications' text is preserved untouched, and no
timestamp goes inline (timestamps live in the evidence record). So:

* re-running with identical findings reproduces byte-identical files — hashes do not move;
* changed findings produce a new hash, which is the point. Every stop on the chain contributes
  its own attributable change instead of incidental churn. Protobuf round-trips were verified
  byte-exact against 54 production Demo4a files, so serialization never adds noise.

```
annotation chain (each stop contributes its own hash):
  updated   1b4fda27a0..31d9bd5e7f  .../level_8/_geometry_data/0/Temperature.xco
  updated   2505ea2521..d47ee9510f  .../level_8/level_8.xcs
```

Everything stays offline: an external process calls the tool, saves its output, and loads the
results back. A gRPC control plane is anticipated but not assumed.

## Standards

`--standard X` selects one; `--standards all` compares them in a table.

| standard | Fs (2 grids) | Fs (3+ grids) | k (95% one-sided) |
|---|---|---|---|
| ASME V&V 20-2009 (R2018) | 3.0 | 1.25 | 1.645 |
| AIAA G-077-1998 (R2002) | 3.0 | 1.25 | 1.645 |
| NASA GRC V&V resource | 3.0 | 1.25 | 1.645 |
| Celik et al. (2008) | 3.0 | 1.25 | 1.645 |

Non-uniform refinement is supported by a derived general-order formulation, not a recalled
formula; `f_ext = phi_fine + (phi_fine - phi_middle)/(r^p - 1)` covers uniform and non-uniform
cases with one expression.

## Build & test

```bash
python bindings/build.py          # protoc -> bindings/python (+ schema manifest)
bash tests/run_tests.sh           # hermetic: no server, no network, no external data
XC_CONVERGE_INTEGRATE=1 XC_CONVERGE_PROJECT=/path/to/project bash tests/run_tests.sh
```

Runtime: Python 3.10+, protobuf, numpy. Schemas in `schema/` travel with their README and
LICENSE as the XC-Messages license requires.

## Verification record

M2/M3 are checked against analytic truth, not plausibility: a synthetic three-level family
carrying phi = 1 + x² over the unit square (exact integral 4/3) recovers **p = 2.00**,
extrapolates to 1.33333333, reports a GCI that conservatively bounds the residual error, and
confirms the asymptotic range at 0.9996. `tests/make_family.py` builds it; the suite asserts
all of it, along with non-uniform order recovery (p = 3 exactly), validation pass/fail/
indicative paths, and `.cfg` ↔ `Messages::Variables` round-trip fidelity.

## Roadmap

| milestone | deliverable | status |
|---|---|---|
| M0–M1 | scaffold, file model, units, topology integrity, property-key validation | done |
| M2 | refinement families, measured *h*, server-consistent quadrature, order + GCI verdicts | done (v0.4.0) |
| M3 | XC-native validation: reference datums, uncertainty via Variables/.cfg, comparison bands | done (v0.4.0) |
| M4 | evidence record inside the XC tree: JSON + Markdown + CSV, content-addressed study id, SHA-256 provenance with tamper detection | done (v0.5.0) |
| M5 | hypervisor registration, screenshots, docs | planned |

Mode C (DAQ / xcompute-edge ingestion) remains out of scope by decision: real-world data is
standardised into XC form before it reaches this app.
