# xc-forge — the XC-Messages app factory

Describe an app, generate it against the schema, gate it through
deterministic acceptance checks, and install it into `apps/` where the AHI
hyperspace hypervisor discovers it automatically. Any OpenAI-compatible LLM
server may enrich generation with creative slots — tagline, overview, extra
unit tests — but **the model proposes; the blueprint disposes**.

xc-forge is the meta-app of the XCOMPUTE toolchain: every other app in the
deck (xc-xfer, xc-fieldlab, xc-meshqa, …) obeys one contract, and this factory
conserves that contract while multiplying apps:

```
your spec ──▶ xc-forge generate ──▶ build/<name>/  (staged)
                                      │
                     acceptance gates │ structure · syntax · coherence
                       (deterministic)│ unittests · hypervisor echo
                                      ▼
              xc-forge install ──▶ apps/<category>/<name>/
                                      │
                                      ▼
                        AHI hyperspace hypervisor discovers it
```

## The conserved flow

One quantity is conserved across every stage transition: the **app contract**
(name ↔ directory ↔ entry script ↔ package ↔ README title must all agree; the
required layout must be present). Specs are validated at the door, gates re-
verify at install *and* after landing (with rollback on any red), and a
`forge_manifest.json` ledger records spec, LLM pass, gate verdicts, and install
time — provenance travels with the app.

Exit codes follow the platform Status semantics shared by every AHI app:
**0 Complete** (green) · **3 Warning** (amber) · anything else **Error** (red).
LLM content is advisory: a rejected proposal can only raise a warning, never
fail a gate the deterministic layer passed.

## Quick start

```bash
# 1. describe the app you want (flags, or run bare for an interactive wizard)
python3 xc-forge.py new --name xc-thermo --category analysis \
    --tagline "thermophysical field reduction over XC-Messages"

# 2. forge it: blueprint first; LLM slots if a server answers (else offline note)
python3 xc-forge.py generate specs/xc-thermo.toml            # house default :8888
python3 xc-forge.py generate specs/xc-thermo.toml --no-llm   # skip the model pass

# 3. re-run the acceptance gates on the staged tree (any time)
python3 xc-forge.py test build/xc-thermo

# 4. promote into apps/<category>/<name>/ — requires green gates at both doors
python3 xc-forge.py install build/xc-thermo --apps-root /path/to/messages/apps

# the whole flow, offline-safe, inside test_runs/
python3 xc-forge.py demo --no-llm
```

The hypervisor needs no changes: discovery is by convention (any directory
under `apps/<category>/` carrying a README.md or entry script), and unknown
apps fall back to `python3 <entry>` — every generated app's bare invocation
runs a self-check, so its deck tile launches meaningfully out of the box.

## Commands

| command | meaning |
|---|---|
| `new` | write an app spec (TOML/JSON); flags or interactive wizard |
| `generate` | stage + gate one app from a spec; LLM slots optional |
| `test` | re-run the acceptance gates on any staged/installed app dir |
| `install` | promote a gated app into `apps/<category>/<name>/` (manifest is the ticket) |
| `demo` | end-to-end forge→gate→install→discover→run inside `test_runs/` |
| `doctor` | environment report; also runs on bare invocation |

## LLM configuration (any OpenAI-compatible server)

- `--server-url URL` — endpoint; bare `host:port` accepted (http assumed).
  Default: the house server at `127.0.0.1:8888` (llama.cpp `llama-server`,
  unsloth studio's local API, or any `/v1/chat/completions` implementation).
- `--model NAME` — pin a loaded model id; an unpinned-but-absent model fails
  up front with the server's available list.
- `--api-key KEY` / `$OPENAI_API_KEY` — Bearer token for servers that require one.
- **Graceful degradation.** A missing server, or an auth wall at the default
  endpoint with no key configured anywhere, degrades to blueprint-only mode
  with a recorded note. A *rejected* explicit key is a configuration error and
  fails up front (xc-copilot precedent).
- **Single-slot machines.** When the local model slot is busy, chat calls time
  out at the client's bound and generation proceeds offline — bounded, never
  hung. Use `--no-llm` to skip the probe entirely.

Proposed slots are validated before they touch a file: tagline ≤ 240 chars
(the deck card limit), overview ≤ 1500 chars, extra tests must compile as
unittest methods and survive the full suite — a proposal that turns the suite
red is rolled back automatically (file deleted, gate re-run, rejection recorded).

## Acceptance gates

| gate | proves |
|---|---|
| `structure` | required layout present: entry script, package, vendored schema + bindings, tests |
| `syntax` | every first-party `.py` compiles (vendored generated code is upstream's charge) |
| `coherence` | namespace agreement — the dimensional analysis of identifiers |
| `unittests` | the staged app's own suite passes in a subprocess (skips count as passes) |
| `hypervisor_echo` | the deck would show and launch it: card title/tagline parse, entry resolves |

## What a generated app contains

```
<name>/
├── README.md            # hypervisor parses its first heading into the deck card
├── <name>.py            # entry: info / stats / demo + spec stubs; bare run self-checks
├── <pkg>/               # package layer (bindings shim, house pattern)
│   ├── __init__.py
│   └── core.py          # Vector64 I/O via lazy protobuf import; pure-python reductions
├── make_sample_data.py  # sample .xco fixtures (SI units per house policy)
├── tests/               # unittest suite + run_tests.sh harness (+ test_proposals.py if adopted)
├── schema/              # the four canonical XC-Messages protos, BSD 3-Clause
├── bindings/            # pre-generated python bindings + canonical build.py (protoc regen)
└── forge_manifest.json  # the conserved ledger: spec → LLM pass → gates → install
```

Message I/O requires `pip install protobuf`; pure-python analysis paths and
tests degrade gracefully without it. Regenerate bindings after schema changes:
`python3 bindings/build.py` (needs protoc).

## Safety notes

- Adopted LLM test proposals **execute** during gating (`xc-forge test`, the
  unittests gate, and the generated app's harness). Review output from
  untrusted model servers before installing — the gates catch breakage, not
  intent.
- `install` refuses without a manifest ticket and green gates at both doors;
  post-install red rolls the tree back out entirely (no half-apps in `apps/`).
- Like every app here, xc-forge runs commands with your user privileges —
  point it at trusted checkouts only.

## Tests

```bash
bash tests/run_tests.sh   # [1/2] unit suite (mock-LLM integration) · [2/2] CLI demo e2e
```

The LLM layer is exercised against a local mock OpenAI-compatible server —
canned payloads, stalls, auth walls — so the suite runs deterministically with
no model and no contention for a single-slot backend.
