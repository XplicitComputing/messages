# xc-crosstalk

**The coupling integrity gate for XC-Messages project trees.**

`xc-crosstalk` loads an XCS/JSON project tree, checks every declared `Coupling`
against the real zones of its source and target systems, scores interface
readiness 0–100, and guides you to **view, make, and edit** couplings within and
across systems' regions. It solves no physics: heavy mapping work stays with
xcompute-server; this app only reads, reduces, and — on explicit request — edits
XC files.

```bash
python3 xc-crosstalk.py info   data/FSI_Demo
python3 xc-crosstalk.py check  data/FSI_Demo --standard strict
python3 xc-crosstalk.py show   data/FSI_Demo wall-heat
python3 xc-crosstalk.py add    data/FSI_Demo --guided        # wizard: pick systems, zones, mode, dofs
python3 xc-crosstalk.py edit   data/FSI_Demo radiation --mode nearest --yes
```

Exit codes follow the AHI convention: **0** Complete, **3** Warning, **1** Error.

## Why it exists

XCOMPUTE's own coupling tutorial warns that *"coupling stability depends heavily on
mesh quality at the interface."* Until now nothing measured that before a solve:
`xc-modelqa` range-checks `sampling_mode` and region names; `xc-meshqa` gates one
geometry in isolation. `xc-crosstalk` is the only pre-solve gate that reads
`concept.proto` **and** `spatial.proto` together — it resolves each coupling's zones
against the actual `.xcg` topologies and reports overlap, gap, element-size ratio,
property-key compatibility, unit agreement, and ownership placement.

## Commands

| command | purpose |
|---|---|
| `info <project>` | census: systems, topologies, couplings |
| `list <project>` | all couplings with readiness scores |
| `show <project> <coupling>` | detail view: resolved zones, metrics, findings |
| `regions <project> <system>` | resolvable zones (dimensionality, id, element count) |
| `check <project>` | run the I8xx rule engine; `--json/--csv/--md` reports |
| `score <project> [coupling]` | readiness 0–100 + verdict band |
| `add <project>` | create a coupling — guided wizard or full flags |
| `edit <project> <coupling>` | change mode/zones/dofs/flags, with diff preview |
| `enable` / `disable` / `remove` | toggle or delete (previous file kept as fallback) |
| `annotate <project>` | write deterministic `[xc-crosstalk]` readiness blocks into `System.notes` |
| `evidence <project> [--verify]` | `_crosstalk_data/<study-id>/check.{json,csv,md}` with SHA-256 provenance |

## Rule catalog (I8xx)

| code | check |
|---|---|
| I801 | dangling system/region reference; snapshot-only resolution |
| I802 | zone dimensionality vs sampling mode |
| I803 | zero projected-footprint overlap |
| I804 | interface gap beyond the mode's tolerance (zero / small) |
| I805 | element-size ratio `h_s/h_t` outside band |
| I806 | `1:1` count mismatch; ill-conditioned least-squares fit |
| I807 | coupled property key missing from a side's declarations |
| I808 | same base quantity declared as derivative on one side, plain value on the other |
| I809 | mode ↔ physics pairing advisory (e.g. view-factor without Temperature/HeatFlux) |
| I810 | `sampling_mode` outside both vocabularies; value 8 (`contact`) is documentation-only |
| I811 | coincident view-factor surfaces — self-view/obstruction suspicion |
| I812 | mean element-measure ratio implying implausible flux scaling |
| I813 | geometric length-unit disagreement between the two systems |
| I814 | session-only uid used as persistent identity |
| I815 | inter-system coupling declared on a child instead of the common parent |

Every finding carries a recommendation — the guidance half of the app.

## Editing safety

Writes follow `Data::save()`: the current `.xcs`/`.json` is renamed aside as a
fallback (`.<Name>.xcs`) before the new file lands atomically (temp + rename), and
both representations are re-serialized from the modified message so the JSON twin
and the binary never drift. Read-only commands never touch input files (asserted
byte-identical in tests).

## Build & test

```bash
python3 bindings/build.py        # protoc -> bindings/python/*_pb2.py (build-time only)
python3 make_sample_data.py      # demo tree: FSI twin pair + gapped thermal link + broken ghost-link
sh tests/run_tests.sh            # hermetic unittest suite, analytic-truth assertions
sh cpp/build.sh                  # C++ cross-check census against libprotobuf
```

Runtime needs Python 3.10+, `protobuf`, and `numpy`. The four `.proto` files live in
`schema/` with their README/LICENSE companions as the XC-Messages license requires;
`MANIFEST.sha256` pins them.
