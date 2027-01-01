# xc-ledger — provenance and credibility evidence for XC-Messages runs

Every other app in this repository improves a model, a mesh or a picture of one.
**xc-ledger records what was actually computed**, so that a result can be traced
back to the files, revisions and acceptance criteria that produced it — months
later, on another machine, by someone who was not in the room.

It is deliberately orthogonal: no solver numerics, no mesh metrics, no rendering.
It reads the artifacts xcompute-server and xcompute-client already produce and
writes evidence about them.

```bash
python3 make_sample_data.py                                            # build the demo project

# assemble a record, folding in gate verdicts from other apps
python3 xc-ledger.py record data/aero_bench.xcs data/cube_hex.xcg \
        --gate ../../mesh-check/xc-meshqa/<report>.json --out ledger.json

# what drifted? (byte-level vs model-level)
python3 xc-ledger.py verify ledger.json

# render the credibility dossier: Markdown to diff, PDF to distribute
python3 xc-ledger.py dossier ledger.json --pdf dossier.pdf
```

## Why two digests per artifact

| digest | question it answers | changes when |
|---|---|---|
| `sha256` (bytes) | *is this the same file?* | anything at all, including a re-save |
| `semantic_sha256` | *is this the same model?* | engineering content changes |

The semantic digest excludes fields the schema itself marks ephemeral — read from
the proto comments rather than hard-coded, so it survives schema edits. In practice:

* `Meta.uid`, `Coupling.source_uid/target_uid`, `Command.id` — session handles and
  runtime counters ("valid only within a given session").
* `Meta.created/saved/modified`, `Meta.iteration` — wall clock and progress.
* `Meta.children` (a uid list) and `Meta.media` (server-populated visuals).

So `verify` can say *"the file changed but the model is identical"* — a re-save, an
iteration counter, a fresh timestamp — versus *"the model changed"*, which is the
conversation that actually needs a review.

## Identity: names persist, uids do not

The schema is explicit about this and xc-ledger follows it exactly:

* `Meta.name` "persists between sessions", but only within its parent directory →
  the durable key is **(directory, name)**.
* `Meta.uid` is a 64-bit hash of the hosting server's identity and location, a local
  counter and timestamp bits — robust across an *active* session, meaningless after.
  It is recorded as a handle (`uid_session_handle`, hex) and never used as a key.
* Lineage follows `System.children` (names), because `concept.proto` says so; the uid
  list in `Meta.children` is treated as volatile for exactly that reason.

A session registry watches for one handle worn by two names — a counter reuse or a
server-hash collision — and reports it (`L103`) instead of guessing which system won.

## Quantities of interest come from the model, not from typing

Acceptance criteria already live in the schema: `Record64.requirements` states them
and `Model.rules` / `mutex_stack` say how each property key is produced. xc-ledger
lifts both into a QoI list rather than asking an engineer to re-declare them.

One caution, taken from the schema's own comment on `Rule.op`: the field carries
*either* a comparator (≤ 8) *or* a queue priority above that. Anything larger is
reported as ambiguous (`L301`) rather than silently read as a comparison.

## Configuration: the platform `*.cfg` dialect

Flat `key=value`, no section dividers, no spaces beside the separator — and because
sections are gone, hierarchy lives in dotted keys. `concept.proto` already declares
`Variables` "compatible with xcompute *.cfg files via machinery defined in
config.hpp/config.cpp", so a cfg file and a `Variables` message are two views of one
namespace (`xcl.cfg.to_variables` / `from_variables`).

```ini
# data/xc-ledger.cfg
inputs=data/aero_bench.xcs
ledger.out=demo_ledger.json
report.format=json
gate.mesh.required=true
```

Command-line flags always win over file values. Dialect violations are reported, not
fatal: a space beside `=` (`C101`/`C102`) or a duplicate key (`C110`) still parses.
Reading is byte-stable — comments and ordering survive a read-modify-write cycle,
because an evidence tool has no business restyling someone's configuration.

## Exit codes and findings

Exit codes match every other AHI app: **0 Complete** (green in xc-hypervisor),
**3 Warning**, anything else Error. The JSON keeps the full platform enumeration,
where a clean run is recorded as `Complete (21)`.

| code | level | meaning |
|---|---|---|
| `L101` | error | artifact not found |
| `L102` | warning | `.xco` read via fallback type; extension ambiguous |
| `L103` | warning | one session uid shared by two system names |
| `L104` | error | a recorded artifact has gone missing (`verify`) |
| `L201` | note | length units absent — assumed SI, recorded as an assumption |
| `L202` | warning | `referenced_files` entry missing on disk (not reproducible) |
| `L203` | warning | drift detected (`verify`), byte-level or model-level |
| `L301` | note | `Rule.op` above 8 — read as queue priority, not comparator |
| `L302` | note | no Rule-derived QoIs; credibility evidence must be supplied |
| `L303` | note | an attached gate report matches no artifact in this record |

## Gate evidence from other apps

xc-modelqa and xc-meshqa already write the same envelope (`tool`, `version`,
`status{code,name}`, `timestamp`, `inputs`), so `record --gate <json>` ingests either
and carries the verdict through **verbatim** — a dossier that softened a mesh warning
would be worthless. Reports are correlated to this record's artifacts by *basename and
size*, because a report written on another host carries that host's absolute paths, and
those tools digest with SHA-1 where xc-ledger uses SHA-256. A gate that matches nothing
is reported (`L303`) rather than dropped: an audit for someone else's geometry is exactly
the mistake worth surfacing.

## The dossier

`dossier` renders the record as a credibility evidence matrix framed on **AIAA G-077** —
verification asks whether the equations are solved right, validation whether the right
equations are solved — with ASME V&V 40's risk-informed shape: each activity carries
evidence or an explicit gap.

| status | meaning |
|---|---|
| `evidenced` | the record or a gate report actually shows this |
| `partial` | criteria exist, but nothing compares them to anything yet |
| `gap` | XC-Messages carries no data for it — stated plainly |

Gaps are the point. Solution verification, for instance, is always a gap until solver
residuals or a grid study are attached: the schema records iteration counters, not
convergence history, and a dossier that implied otherwise would be trusted wrongly.
`dossier` therefore exits **3** whenever any row is a gap — an incomplete evidence pack
should not look green in the deck.

The PDF is emitted by `xcl/pdf.py`, a dependency-free writer built for one unusual
requirement: *the same record must produce the same bytes*, or the file cannot be hashed,
filed or signed. Dates come from the ledger's timestamp rather than the wall clock, the
file identifier derives from the body instead of randomising, streams stay uncompressed
(a zlib version difference would otherwise change output between machines), and only the
standard-14 fonts are used so nothing needs embedding.

## Report shape

The JSON follows xc-modelqa's envelope (`tool`, `version`, `status{code,name}`,
`timestamp`, `inputs`) so one reader can consume any app's output, and adds
`systems`, `qois` and `findings`. Both forms exist now: Markdown for review and diffing, PDF for distribution. The PDF is
deterministic by construction (see above), so a dossier can be hashed, filed and signed.

## Layout

```
xc-ledger.py          CLI: record | verify
xcl/cfg.py            *.cfg dialect + Variables bridge
xcl/schema.py         binding resolution; extension → message (.xcs/.xcg/.xco)
xcl/identity.py       digests, volatile-field derivation, name/uid identity, uid registry
xcl/ledger.py         record assembly, QoI extraction, findings, report envelope
xcl/gates.py          ingest xc-modelqa / xc-meshqa reports as evidence nodes
xcl/dossier.py        credibility matrix -> Markdown and PDF
xcl/pdf.py            deterministic, dependency-free PDF writer
make_sample_data.py   demo project with real Rule messages
tests/                unittest suite (run: python3 -m unittest discover tests)
schema/               vendored schema — protos link to the repo root; LICENSE + README copied
bindings/python/      links to the canonical generated modules (see bindings/link_apps.py)
```

## Notes for Xplicit

* `apps/games/xc-testbed/schema/*.proto` and `bindings/python/*_pb2.py` are real
  copies, not links — `python3 bindings/link_apps.py --check` reports 8 faults.
  Running with `--copy` semantics or re-linking would clear them.
* The docs' `msg.ParseFromIStream(...)` should read `ParseFromIstream`.
* A schema-level `provenance` message (explicit presence for units, a durable run id)
  would remove the need for xc-ledger to infer assumptions at all. Raised here as a
  proposal, not a complaint — the current schema supports everything above already.

BSD-3-Clause, as the parent repository and its vendored schema require.
