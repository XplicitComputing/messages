# xc-ledger v0.1.0 — test bundle

Provenance and credibility evidence for XC-Messages runs, packaged so it can be exercised
without a full checkout of the messages repository.

Source: `github.com/XplicitComputing/messages` @ `8453490` (2026-12-17).

## What is in here

```
concept.proto meta.proto spatial.proto vector.proto   canonical schema (real copies)
bindings/python/*_pb2.py                              generated modules (protoc 3.20.3)
apps/evidence/xc-ledger/                              the app: CLI, xcl/ library, tests, data
fixtures/apps/...                                     repo artifacts the test suite reads
test_runs/                                            reference outputs to compare against
```

In the repository the app's `schema/*.proto` and `bindings/python/*_pb2.py` are
**symlinks** to the canonical files (`bindings/link_apps.py` maintains them). Here they
are materialised as real copies so the bundle survives zip, Windows checkouts and archive
round-trips. Nothing else differs.

## Requirements

* Python 3.10+ (developed on 3.13)
* a protobuf runtime able to import gencode from protoc 3.20.x (tested on 7.36.2)
* nothing else — the PDF writer is dependency-free by design

PyMuPDF was used only to validate rendered output during development; it is not needed.

## Run it

```bash
./smoke_test.sh                     # unit tests, CLI round trip, determinism, drift
```

or step by step:

```bash
cd apps/evidence/xc-ledger

python3 -m unittest discover tests                 # expect 42 tests, OK

# record a run, folding in a mesh-gate verdict produced earlier by xc-meshqa
python3 xc-ledger.py record data/aero_bench.xcs data/cube_hex.xcg \
        --gate test_runs/mesh_gate_demo.json --out /tmp/ledger.json      # exit 0

# nothing changed -> clean
python3 xc-ledger.py verify /tmp/ledger.json                            # exit 0

# render the dossier (Markdown always; PDF on request)
python3 xc-ledger.py dossier /tmp/ledger.json --pdf /tmp/dossier.pdf    # exit 3, by design
```

## Reading the results

| exit | meaning |
|---|---|
| 0 | Complete — nothing to flag |
| 3 | Warning — findings present, **or** the dossier has open evidence gaps |
| 1 | Error — a recorded artifact is missing or unreadable |

`dossier` exits 3 whenever any row of the credibility matrix is a `gap`. That is the tool
working as intended: an incomplete evidence pack should not look green. With the bundled
fixtures expect `evidenced=2, partial=1, gap=3` — solution verification has no data because
XC-Messages records iteration counters, not convergence history.

## The determinism check worth running

The PDF writer takes its timestamp from the ledger record, never the wall clock, so the same
record must always produce the same bytes:

```bash
cd apps/evidence/xc-ledger
python3 xc-ledger.py dossier test_runs/dossier_record.json --pdf /tmp/again.pdf
sha256sum /tmp/again.pdf test_runs/dossier.pdf        # identical digests = deterministic
```

If those differ, something is reading the clock and the output cannot be signed.

## The two-digest idea in one command

The point of the tool is telling a re-save from a redesign. Record the fixture, then rewrite
it with only session state changed (a fresh uid handle and an iteration counter):

```bash
cd apps/evidence/xc-ledger
python3 xc-ledger.py record data/aero_bench.xcs --out /tmp/base.json > /dev/null

cp data/aero_bench.xcs /tmp/keep.xcs
python3 - <<'PY'
import sys; sys.path.insert(0, ".")
from xcl import schema
m = schema.load("data/aero_bench.xcs").msg
m.meta.uid = 0x5EED1; m.meta.iteration = 7            # session state, not engineering
open("data/aero_bench.xcs", "wb").write(m.SerializeToString())
PY
python3 xc-ledger.py verify /tmp/base.json            # expect: model identical

cp /tmp/keep.xcs data/aero_bench.xcs                  # put the fixture back
```

Now change a physical constant instead and `verify` will say **model changed** — the
conversation that actually needs review.

## Licence

BSD-3-Clause, as the parent repository and its vendored schema require. `LICENSE` at the
bundle root covers the `.proto` files; `SCHEMA-README.md` travels with them because the
schema's own terms ask for it.