# xc-modelqa — model quality assurance over XC-Messages

**xc-modelqa** is a terminal utility that audits `System` definitions (`*.xcs`)
in the open [XC-Messages](https://xplicitcomputing.com/docs/tutor/xcmessages.html)
schema. It checks **structural integrity** (parallel variable arrays, duplicate
identifiers, command readiness), **reference resolution** (algorithms, property
keys, couplings, referenced files) and — its distinguishing feature — runs
**dimensional analysis over the whole system**, exploiting the unit string
literals the schema carries on every `Vector64`/`Vector32` and the
`length_units` enumerations carried by `Meta` and the geometry controls.

It solves no physics. It is the *model gate* of the XCOMPUTE toolchain:

```
CAD / mesher ──▶ xc-xfer (interchange) ──▶ xc-meshqa (mesh gate)
                                            │
                                            ▼
              xc-modelqa (this gate) ──▶ xcompute-server (solve) ──▶ xc-fieldlab (post)
```

## Positioning in the ecosystem

- **Orthogonal to solvers.** No FEM/CFD numerics — schema structure and unit
  algebra only. A system that fails this gate will misconfigure, hang, or
  silently produce wrong-unit results; catching it here is nearly free compared
  to debugging a failed run.
- **Complements xc-meshqa.** meshqa gates the *geometry* (`spatial.proto`);
  modelqa gates the *model* (`concept.proto`) — the one schema file no other
  bundled app validates. Together they form the complete pre-solve gate.
- **Pairs with xc-fieldlab** on the far side of the run: fieldlab reads results
  and reports in SI; modelqa writes nothing but reports (console, CSV, JSON).
- **Schema-first.** The package consumes only the proto schema and its
  generated Python bindings — no C++ build required for the main tool. A small
  C++ census app (`cpp/`) cross-checks the same file through the compiled
  `libxcmessages.a` bindings.

The dimensional-consistency angle is not decorative: the CAE V&V literature
repeatedly finds that simulation specification languages *support* units but
rarely *use* them to check specifications (e.g. Modelica unit-checking work,
DimSim for Simulink, automated dimensional analysis for PDEs). XC-Messages is
unusually well-annotated — every vector carries a `units` string and every
spatial control block carries `length_units` — so the annotation can finally be
put to work.

## Requirements

- Python 3.10+ (developed and tested on 3.13)
- A protobuf runtime compatible with the generated bindings (protoc 3.20.3 was
  used; the checked-in `bindings/python/` works with the installed runtime)
- For the optional C++ cross-check: g++, protoc, and a built messages repo
  (`lib/static/libxcmessages.a`)

## Quick start

```bash
# generate the reference data set (or point the commands at your own *.xcs)
python3 make_sample_data.py        # writes data/*.xcs, data/*.xcg

# system census: meta, scripts, models, variables, vector inventory, couplings
python3 xc-modelqa.py info data/clean_system.xcs --geometry data/clean_geometry.xcg

# full audit: structure + references + dimensional analysis + IEEE-754
python3 xc-modelqa.py check data/broken_system.xcs --check-files \
    --report report.json --csv report.csv

# geometry cross-check (length-unit consistency between system and mesh)
python3 xc-modelqa.py check data/length_mismatch.xcs --geometry data/mm_geometry.xcg

# self-test: builds a clean and a defective system in memory, runs the audit,
# verifies exact finding counts, prints PASS/FAIL for every check
python3 xc-modelqa.py demo

# tests (unit tests + data generation + demo + CLI exit codes + C++ cross-check)
bash tests/run_tests.sh
```

Exit codes mirror the platform `Status` semantics: **0** = Complete (clean),
**3** = Warning (soft issues only), **1** = Error (hard defects).

## Package layout

```
xc-modelqa.py          CLI entry point (python3, no install step)
make_sample_data.py    generates the demo/test data set
xcmq/                  the library package
  units.py             unit-string parser + dimensional algebra (SI base dims)
  system.py            System loader; census; vector inventory; length-unit resolution
  audit.py             all checks -> Finding list with stable codes M1xx..M5xx
  report.py            JSON provenance reports (platform Status codes)
  demo.py              in-memory clean/defective systems + exact-count verification
bindings/python/       generated python protobuf bindings (protoc 3.20.3)
schema/                the four .proto files + their README + LICENSE (kept
                       together, per the schema's license terms)
cpp/model_census.cpp   C++ census through libxcmessages.a (cross-check)
cpp/build.sh           builds model_census against the repo's static library
tests/test_modelqa.py  unit tests (python unittest)
tests/run_tests.sh     harness: data + unit tests + demo + CLI + C++ cross-check
data/                   sample systems and geometries (regenerable)
test_runs/             logs from a verified run of tests/run_tests.sh
```

## Check catalog

Severity: **E** = error (exit 1), **W** = warning (exit 3), **I** = info note.
Codes are stable; scripts may gate on them.

### M1xx — structure

| code | sev | check |
|------|-----|-------|
| M101 | E/W | `Variables` parallel arrays disagree: names vs values (E); names vs descriptions (W, descriptions may be omitted) |
| M102 | E/W | duplicate variable name within one type (E) or across types (W) in a script's `Variables` |
| M103 | E   | empty required identifier: script name or model name |
| M104 | E   | duplicate nonzero command `id` within a script's sequence |
| M105 | W   | `region_id` set without `region_type`, or vice versa |
| M106 | E/W | empty command function name: claims `args_are_set`/`is_ready` (E), else placeholder (W) |
| M107 | W   | `Function.argument_types` vs `argument_descriptions` (or optional pair) length mismatch |

### M2xx — references

| code | sev | check |
|------|-----|-------|
| M201 | W   | `Model.algorithms` name not bound to any command in the system (may be a server built-in) |
| M202 | E   | command function input property key bound neither in script variables nor command data (unbound input) |
| M203 | W   | function constant / to-be-defined key absent from script variables and command data (may be set at runtime) |
| M204 | W   | `Model.compatible_conditions` name not bound to any command in the system |
| M205 | E/W | coupling source/target system matches neither the system name nor a declared child (E when enabled, W when disabled) |
| M206 | E   | `Coupling.sampling_mode` outside 0–8 |
| M207 | W   | enabled coupling with neither `forward` nor `reverse` set |
| M208 | W   | enabled coupling with an empty source/target region name |
| M209 | W   | `referenced_files` entry not found on disk (only with `--check-files`; paths resolve relative to the `.xcs`) |
| M210 | I   | `Meta.properties` key matches no vector in the system (may resolve at runtime) |

### M3xx — dimensional analysis

| code | sev | check |
|------|-----|-------|
| M301 | E   | unparseable `units` string on a reachable vector |
| M302 | E   | same property key used with **different dimensions** in two places (e.g. `T` as K in one model, N in another) |
| M303 | I   | same property key, same dimensions, different unit spellings (aliasing, e.g. Pa vs N/m^2) |
| M304 | W   | length-unit mismatch between the system and a geometry control block (`--geometry`), or an assumed-SI system against a non-SI mesh |
| M305 | I   | no nonzero `length_units` found in meta; SI meters assumed (proto3 cannot distinguish unset from 0=mm) |

### M4xx — IEEE-754 sanity

| code | sev | check |
|------|-----|-------|
| M401 | E   | NaN/Inf in any reachable double: vector values, sparse-matrix values, system/meta transform matrices (aggregated per location) |

### M5xx — physical plausibility (advisory)

| code | sev | check |
|------|-----|-------|
| M501 | W   | negative value in a `physical_constants` vector whose key name implies non-negativity (`density`, `rho`, `viscosity`, `conductiv*`, `capacity`, `modulus`, `stiffness`, `mass`, `thickness`) |

## Conventions

### Spatial-physical consistency

* Length-unit resolution order (first hit wins): explicit
  `meta.length_units` when nonzero; else `meta.geometric_length_units` when
  nonzero; else **SI meters, flagged as an assumption** (M305). When a geometry
  is supplied via `--geometry`, every *nonzero* control-block declaration
  (`grid_control`, `mesh_control`, `tree_control`) must agree with the resolved
  system unit or M304 fires.

* Unit strings follow the same grammar as xc-fieldlab's `xclab.units` (SI base
  dimensions m, kg, s, K, A, mol, cd; decimal prefixes; derived names such as
  N, Pa, J, W, V, Hz, atm, psi, eV, ...). SI conventions are honored: `ms`
  parses as millisecond, `kg` as kilogram, `mm` as millimeter.

* The dimensional map groups every reachable vector by name. Reachable means:
  `script[i].command[j].function.data[k]`, `script[i].command[j].data.data[k]`,
  `model[m](.sub[...]).default_data.data[k]`, `physical_constants.data[k]`, and
  `meta.media[j].extras[k]`. Vectors with an empty `units` string are counted
  as *unannotated* (reported in the census) but excluded from collision checks.

### Status codes

Reports use the platform `Status` enumeration (common/status.h): a clean audit
is Complete (21), warnings-only is Warning (3), any hard defect is Error (1).
The CLI exit code mirrors it, so CI can gate on it:

```bash
python3 xc-modelqa.py check model.xcs --geometry mesh.xcg || exit $?
```

## C++ cross-check

`cpp/model_census.cpp` loads the same `.xcs` through the compiled C++ bindings
and prints the census (scripts, models, commands, variables, vector inventory,
couplings). `cpp/build.sh` generates headers from `schema/` and links either
the repo's `lib/static/libxcmessages.a` or the freshly generated objects. The
test harness runs it on `data/clean_system.xcs`; every census value it prints
matches the Python `info` output for the same file.

## Feedback for Xplicit (schema observations)

* **proto3 zero-ambiguity.** `length_units` 0 means both "mm" and "unset"
  everywhere it appears (`Meta`, `GridControl`, `MeshControl`, `TreeControl`).
  The resolution order above is the pragmatic workaround; an explicit
  `bool length_units_set` (or a reserved enum value) would remove the class of
  assumption entirely. Same observation as recorded in xc-fieldlab.
* **`Variables` descriptions.** If `*_descriptions` are guaranteed parallel to
  `*_names` by the config machinery, M101's warning branch could be promoted to
  an error; if they may be omitted, the current split is correct.
* **Documentation typo.** The README/docs show `msg.ParseFromIStream(&infile)`;
  the protobuf C++ API spells it `ParseFromIstream` (lowercase s). The C++
  example in `cpp/model_census.cpp` compiles against the real spelling.
* **Unit-string grammar.** No canonical grammar is published for the `units`
  literals. xc-fieldlab and xc-modelqa both implement the same practical
  grammar; publishing it (or a reference parser) would let every app share one
  definition of "parseable".

## License

BSD-3-Clause, matching the messages schema. The four `.proto` files are kept
with their README and LICENSE under `schema/`, as the schema's license terms
require. XCOMPUTE and Messages are trademarks of Xplicit Computing, Inc.
