# xc-fatigue

Fatigue & damage reduction from time-history fields -- the post-solve,
pre-certification gate for XC-Messages data.

`xc-fatigue` solves no physics. `xcompute-server` does the heavy work;
this tool rainflow-counts a stress history, corrects for mean stress,
applies an explicit S-N curve, and accumulates Miner damage -- then
reports whether the block passes, warns, or fails.

## Commands

```bash
python3 xc-fatigue.py info data/history.xco
python3 xc-fatigue.py rainflow data/history.xco [--tolerance Pa] [--residual half|full|discard]
python3 xc-fatigue.py damage data/history.xco --curve sn.xco --su 900MPa
python3 xc-fatigue.py assess data/history.xco --curve sn.xco --su 900MPa \
    --json report.json --csv spectrum.csv --md report.md --out damage.xco
python3 xc-fatigue.py hotspots mesh.xcg --histories ./histories/ --curve sn.xco [--meta meta.xcm]
```

Bare invocation runs a self-check (bindings import + counting sanity).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Complete: damage below `--warn-damage` (default 0.7) |
| 3 | Warning: damage at/above warn, below `--limit` (default 1.0) |
| 1 | Error: damage at/above limit, unassessable cycles, or any hard defect |

## Design notes

- **SI everywhere.** Histories are converted to Pa on load; unit strings
  are parsed against an explicit table and dimensional slips (`ms` as
  metre-seconds, a time axis fed as stress) are rejected, never guessed.
- **No default material data.** The S-N curve is always an explicit
  `components=2`, interleaved `[N, S]` `.xco`. No extrapolation by
  default: stresses outside the table are reported unassessable.
- **Zones are derived, not stored.** `Elements.element_ids` is the
  parallel region-identifier array, so hot-spot zones come from grouping
  on it -- no second copy to go out of sync. Explicit zone expressions
  live in `Messages::Meta` (`repeated Visual media`, each carrying a
  `Zone region`) and override the derivation via `--meta`.
- **Inputs are never rewritten.** Reports carry SHA-256 digests of every
  input, so evidence travels with the result (see `xc-ledger`).

## Build & test

```bash
python3 bindings/build.py          # regenerate vendored Python bindings
tests/run_tests.sh                 # hermetic: no server, no network
python3 demo.py                    # end-to-end fixture check
python3 make_screenshots.py        # deck screenshots (termshot)
```

Runtime needs only Python 3.10+, `protobuf`, and NumPy.
