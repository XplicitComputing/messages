# xc-copilot — LLM-assisted setup & review of CAE systems over XC-Messages

**xc-copilot** is a terminal app that helps an engineer *set up* and *review*
CAE simulations and digital twins expressed in the open
[XC-Messages](https://xplicitcomputing.com/docs/tutor/xcmessages.html) schema.
It speaks to any OpenAI-compatible chat endpoint — the reference backend is
llama.cpp's `llama-server` running GGUF models (unsloth quantizations
included); unsloth studio's local server works too, via its Bearer token
(`--api-key` / `$OPENAI_API_KEY`) — and degrades gracefully to
deterministic-only mode when no model is available. Runtime parameters
(server URL, model, API key) live on the command line or in a `copilot.toml`
config file; a bad key or model id fails up front, before any work starts.

A `Messages::System` (the XC-Messages domain abstraction) carries two kinds of
material: its **content** (meta, models, script variables, conditions,
couplings, physical constants) and its **references** (external files, chiefly
`*.xcg` geometries). xc-copilot folds both into a compact *system brief* — the
context from which the LLM (a) proposes values for fields the definition is
missing and (b) asks the engineer for what it cannot infer. A digital twin is
just a project of coupled systems; review resolves couplings across the whole
project.

It solves no physics. It is the *definition gate* of the XCOMPUTE toolchain:

```
CAD / mesher ──▶ xc-xfer ──▶ xc-meshqa (mesh gate) ──▶ xc-copilot (this gate: system definition) ──▶ xcompute-server (solve)
```

## Positioning in the ecosystem

- **Schema-first.** Consumes only the proto schema and its generated Python
  bindings — no C++ build, no server dependency.
- **The model proposes, the schema disposes.** Every LLM output is validated
  against the system's own brief (known field paths) and a dimensional
  plausibility gate before it touches a `System` message; unit slips
  (e.g. density in g/cm\^3 instead of kg/m\^3) are rejected with a reason.
- **Deterministic gates carry the exit code.** LLM findings are advisory and
  capped at *warning*, so a hallucination can never fail a gate that the
  deterministic layer passed.
- **Spatial-physical consistency** follows the house policy shared with
  xc-meshqa: systems work in SI by default (undeclared length units resolve
  to meters); geometries carry their own local length units — user-specified
  at runtime or declared in the file's control block — which are transformed
  from local to global SI space at the boundary; an *explicit* system unit
  contradicted by an *explicit* geometry unit is an error.

## Requirements

- Python 3.10+ (developed and tested on 3.13), NumPy, protobuf
  (`copilot.toml` support needs 3.11+ for `tomllib`; the app runs without it)
- XC-Messages proto bindings — pre-generated under `bindings/python/`.
  Regenerate with `python bindings/build.py` if the schema changes.
- Optional: a llama.cpp `llama-server` (or any OpenAI-compatible endpoint,
  e.g. unsloth studio's local server) with a model for the LLM pass.
  Servers that require a Bearer token take `--api-key KEY` or
  `$OPENAI_API_KEY`; bare `host:port` URLs are accepted (http assumed).

## Quick start

```bash
python make_sample_data.py        # writes data/*.xcg and data/*.xcs fixtures

# print the LLM context (content + references) for a system
python xc-copilot.py brief data/plate_flow_partial.xcs

# populate missing fields: LLM proposes, engineer answers what it cannot infer
python xc-copilot.py setup data/plate_flow_partial.xcs \
    --brief "air at sea level, 10 m/s freestream" --interactive

# audit one system, or a whole project directory (a digital twin)
python xc-copilot.py review data/plate_flow_complete.xcs
python xc-copilot.py review data/twin_project

# end-to-end verification against the local LLM server (see below)
python3 xc-copilot.py demo --api-key <ENTER API KEY>
```

### Running with a local LLM server

The default endpoint is `http://127.0.0.1:8888` — where unsloth studio's
local API server listens. Any OpenAI-compatible endpoint works:

```bash
python3 xc-copilot.py demo --api-key <ENTER API KEY>          # default :8888
python3 xc-copilot.py demo --server-url localhost:9999        # elsewhere
```

- `--server-url` accepts a bare `host:port`; an `http://` prefix is added.
- The Bearer token comes from `--api-key`, or `$OPENAI_API_KEY` when the flag
  is omitted. Servers that require no key work without either.
- **Up-front checks.** Before any work starts, the app verifies the server
  accepts the key and (if `--model NAME` is pinned) that the model is loaded;
  a bad key or unknown model fails immediately with an actionable message
  instead of dying mid-run. A *missing* server still degrades gracefully to
  deterministic-only mode.
- The same flags apply to every subcommand (`brief`, `setup`, `review`,
  `demo`). Example — completing a partial system with the server's model:

  ```bash
  python3 xc-copilot.py setup data/plate_flow_partial.xcs \
      --api-key <ENTER API KEY> \
      --brief "air at sea level, 10 m/s freestream over a 1 m plate"
  ```

### Configuration file (`copilot.toml`)

Runtime parameters can live in a config file instead of the command line.
The first found wins: `--config PATH`, `$XCOPILOT_CONFIG`, `./copilot.toml`,
`~/.copilot.toml`. CLI flags override the file; the file overrides built-in
defaults.

```toml
# copilot.toml -- xc-copilot runtime configuration
[server]
url = "http://127.0.0.1:8888"     # OpenAI-compatible endpoint
model = "unsloth/Qwen3-4B-GGUF"   # model id as loaded by the server
api_key = "sk-..."                # Bearer token (empty -> $OPENAI_API_KEY)

[llama]
threads = 4                       # CPU threads for --llama-cli
```

With this file in place, `python xc-copilot.py setup ...` needs no server
flags at all.

LLM backend selection:

| flag | effect |
|------|--------|
| `--server-url URL [--model NAME]` | use a running OpenAI-compatible server (default `http://127.0.0.1:8888`; bare `host:port` accepted) |
| `--api-key KEY` | Bearer token for authenticated servers such as unsloth studio (default: `copilot.toml`, else `$OPENAI_API_KEY`) |
| `--config PATH` | runtime config file (default: `$XCOPILOT_CONFIG`, `./copilot.toml`, `~/.copilot.toml`; first found wins) |
| `--spawn-server MODEL.gguf` | start a `llama-server` for the duration of the command |
| `--llama-cli MODEL.gguf` | drive inference through `llama-cli` directly (no HTTP); used automatically when no server is reachable |
| `--llama-threads N` | CPU threads for `llama-cli` (default 4; fewer threads stretch a per-process CPU-time budget) |
| `--offline` | deterministic features only; never contact an LLM |

Exit codes mirror the platform `Status` semantics (shared with xc-meshqa):

| exit | status   | meaning |
|------|----------|---------|
| 0    | Complete | no findings, or info only |
| 3    | Warning  | warnings present (e.g. unresolved setup questions), no errors |
| 1    | Error    | at least one error-severity finding |

## How it works

### Context (`xccopilot/context.py`)

`build_brief()` folds a `System`'s content and its referenced files into a
`SystemBrief`: models, script variables (name/value/description triples),
conditions, couplings, physical constants, plus a *geometry census* per
referenced `*.xcg` — node/element counts, region ids, bounds in local units
**and** SI meters, and the resolved length-unit source. Systems work in SI by
default: an undeclared system unit resolves to meters. Geometries carry their
own local units — user-specified at runtime or declared in the file's control
block — transformed from local to global SI space (`bounds_local` →
`bounds_si`) at this boundary; an undeclared geometry defaults to meters and
is flagged in its census notes. Resolution order, for system and geometry
alike: explicit argument > declaration on the message (meta / control block)
> SI meters.

### Setup (`xccopilot/populate.py`)

1. `plan_setup()` lists every gap: valueless variables, models without dofs,
   undeclared units — and asks the LLM to fill what its brief justifies.
2. The model replies with JSON `{fills, questions, notes}`; fills are
   validated (known path + plausibility band), questions become an
   interactive prompt (`--interactive`) or a TODO list.
3. `apply_plan()` writes the accepted values into a copy of the `System` and
   returns an audit log of every change.
4. The completed `*.xcs` is written next to the input (or `--out F`), and its
   setup record — fills, questions, answers, TODOs, audit log — travels
   alongside it as `<name>.json` (override: `--json-out PATH`).

**Placeholder policy.** Proto3 repeated fields cannot mark an individual slot
as missing, so valueless parameters are expressible only as ragged arrays —
and filling one by index would shift every later slot. The completed file is
therefore rewritten with aligned arrays in which still-unfilled slots carry
explicit placeholders: `NaN` for doubles, `""` for strings, `false` for bools,
`0` for ints. A NaN double reads as *unfilled* on the next pass, which keeps
setup idempotent and review honest (`D5-unfilled-variable`).

### Review (`xccopilot/review.py`)

Two layers:

- **Deterministic checks** (always run) — schema-provable defects that carry
  the exit code:

| check | severity | meaning |
|-------|----------|---------|
| D1-no-name | Error | no `meta.name`; couplings cannot reference the system |
| D1-units-undeclared | Warning | length units undeclared; SI assumed (proto3 zero-enum policy) |
| D2-missing-reference | Error | referenced file not found |
| D2-bad-geometry | Error | referenced `*.xcg` empty or unparseable |
| D3-unit-mismatch | Error | system and geometry resolve to different length units |
| D4-model-no-dofs / D4-no-models | Warning | nothing for the solver to advance |
| D5-ragged-variables | Error | parallel name/value arrays misaligned |
| D5-duplicate-names | Error | same variable name twice |
| D5-unfilled-variable | Warning | NaN placeholder: value still missing |
| D5-non-finite | Error | non-finite (non-NaN) value in a double variable |
| D6-condition-no-function | Warning | condition with no bound function |
| D7-coupling-no-dofs | Warning | coupling transfers no dofs |
| D7-dangling-coupling | Error | coupling endpoint not in the project |
| D8-implausible-constant | Warning | physical constant outside its dimensional band |
| D9-dangling-child | Error | child system not in the project |

- **LLM semantic review** (when a server is available) reads the same brief a
  human reviewer would and reports physical-plausibility findings — regime vs
  model choice, uncovered regions, wrong coupling dofs. Advisory only: capped
  at *warning*.

## Testing

```bash
tests/run_tests.sh                 # unit tests + offline demo (hermetic)
LLAMA_SERVER_URL=http://127.0.0.1:8080 tests/run_tests.sh   # + LLM pass
```

- `tests/test_copilot.py` — 66 hermetic checks: JSON extraction, plausibility
  gate, server compatibility (fake llama-server and unsloth-studio-style
  endpoints: scheme normalization, Bearer auth, loading-vs-ready health),
  brief construction (exact geometry census values), setup plan/apply
  (placeholder policy, order preservation, unit-slip rejection, idempotency),
  every deterministic review check against fixtures of known outcome, CLI
  smoke tests with exit-code assertions.
- `demo.py` — end-to-end verification: regenerates fixtures, asserts exact
  values at each stage; the LLM section runs when a server is reachable and
  asserts only model-independent invariants (valid paths, plausible magnitudes,
  aligned output, no error-severity findings).

## Package layout

```
xc-copilot.py            CLI entry point
xccopilot/               package: context, populate, review, llm, report, schema_doc
bindings/build.py        regenerate the Python bindings from ../schema/*.proto
bindings/python/         generated *_pb2.py (committed for convenience)
make_sample_data.py      reference fixture set with known review outcomes
demo.py                  end-to-end verification
tests/                   hermetic unit tests + run_tests.sh
data/                    sample systems & geometries (regenerate any time)
test_runs/               captured runs: offline and LLM-backed, for review
```

## Notes & limitations

- One solver per system is the house convention; variables are read from and
  written to the first `Script.variables`.
- Couplings reference systems by `meta.name` (the persistent identifier); a
  project directory must therefore contain uniquely named systems.
- The plausibility bands in `schema_doc.py` are deliberately wide — they catch
  unit slips, not physics errors; that is the LLM's job.
- **Empty model replies.** Some servers return an empty completion when
  prompt + `max_tokens` exceeds the context window (or a model simply answers
  nothing on the first try). The client retries up to two more times, halving
  the answer budget each attempt (3000 → 1500 → 750), so an overflowing
  request can still fit. If every attempt is empty, the error says so —
  increase your server's context size (`-c` / `n_ctx`) or use a smaller model.
