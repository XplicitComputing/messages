# How to test xc-testbed

## Prerequisites

| need | required for | notes |
|---|---|---|
| **nothing** | browser gameplay only | `web/index.html` is pure JavaScript; open it from `file://` |
| Python 3.10+ | kernel, events, session, CLI demo | stdlib beyond the two packages below |
| numpy | `xctb_physics.py` | imported by the kernel and the parity test |
| **protobuf** (Python runtime) | events, session, CLI demo | *not* optional if you run the Python side; see below |
| a WebGL browser | the test cell | Chrome/Firefox/Safari |
| node | parity + shader static tests | optional; those two steps are skipped without it |

### The protobuf runtime is a real prerequisite

`bindings/python/*_pb2.py` are **generated** code. They import `google.protobuf` at load time,
so they are not self-contained: shipping them does not ship the runtime.

    python3 -m pip install protobuf numpy

On macOS, system or Homebrew Python often refuses that with
`error: externally-managed-environment`. Use a virtual environment:

    python3 -m venv .venv && source .venv/bin/activate
    pip install protobuf numpy

If you skip this, `python3 xc-testbed.py` prints the fix instead of a traceback, and
`--doctor` tells you exactly what is missing. No protoc is needed either way: the bindings are
pre-generated (in the repo they are symlinks to the canonical copies; in this archive they are
real files so the tree stays relocatable).

### Preflight check

    python3 xc-testbed.py --doctor

Reports Python, numpy, protobuf runtime, node and the web assets, marking which of them each
capability actually needs.

## 1. Play the test cell (no server required)

Open `web/index.html` directly in a browser, or serve it:

    python3 xc-testbed.py --serve-web          # then open http://127.0.0.1:8790/index.html

Controls and what each one should produce:

| input | expected |
|---|---|
| (initial) | article falls from 28 m; altitude/speed/dynamic-pressure readouts update |
| `←` / `→` | lateral thrust; x position drifts, speed changes |
| `Space` | brake deploys: Cd 0.35 -> 1.25 and area 0.45 -> 1.6 m^2, deceleration becomes obvious, a **deployment** event appears |
| `G` | seeded gust; lateral velocity jumps by up to +/-9 m/s, a **gust** event appears |
| impact with ground | **impact** event whose speed equals the kernel's measured contact speed, plus debris |
| `R` | reset to the initial drop |

The physics panel runs at a fixed 240 Hz step independent of frame rate, so the simulated-time
readout should advance smoothly even if rendering is slow.

**Export session (.xcs)** downloads a JSON record of the boundary conditions produced. Binary
`.xcs` emission is deliberately on the Python side for now (see README).

## 2. Run the automated suite

    bash tests/run_tests.sh

Expected: every line `[PASS]`, ending in `xc-testbed: ALL TESTS PASSED`, exit code 0.
What each block proves:

- **physics** -- free fall matches the analytic solution once the scheme's known offset is
  removed (residual < 1e-9 m); runs are bit-reproducible; no body ends a step below ground and
  friction never adds tangential speed.
- **events** -- events survive protobuf serialisation round-trip; identical events produce
  byte-identical output (needed for provenance hashing); impact magnitude comes from the kernel.
- **session** -- snapshots are isolated from their source, tampering is detected, manifests are
  stable, and subsystem closure follows `System.children` without infinite recursion.
- **demo** -- end-to-end run; exits 0 with a resolvable reference, 3 (Warning) otherwise.
- **parity** -- the JavaScript kernel agrees with the Python one to ~1e-15 over 600 steps.
- **shader static checks** -- JS parses and the GLSL stays WebGL1-legal. These do NOT prove the
  shader renders correctly on real hardware; only opening it in a browser does that.

## 3. Command line demo

    python3 xc-testbed.py                              # 100 elements, exit 3 (Warning)
    python3 xc-testbed.py --elements 1000              # scale the release
    python3 xc-testbed.py --reference ref_geometry.xcg # exit 0 (Complete)
    python3 xc-testbed.py --benchmark                  # throughput sweep -> _runs/benchmark.json
    python3 make_benchmark_shots.py                    # one image per benchmark case

Exit codes follow the platform convention used across `apps/`: **0** Complete, **3** Warning,
anything else Error.

## Known limitations (please probe these)

- The WebGL path has never been run in a browser during development -- no GPU was available.
  Static checks cover syntax and spec compliance only. Visual correctness is unverified.
- `region_type` codes (`REGION_FACE = 2`, etc.) are an assumption pending confirmation against
  xcompute-server's canonical values; they are flagged in `xctb_events.py`.
- `ClientProvider` (xcompute-client file retrieval) raises `NotImplementedError` by design;
  its RPC surface is unconfirmed, so offline play is the only mode today.
- Export is JSON, not binary `.xcs`; converting it requires the Python side.