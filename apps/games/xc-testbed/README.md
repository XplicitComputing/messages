# xc-testbed

Play a virtual XC invention, then promote the same files to a real numerical study.

The app is built on one observation about `concept.proto`: it already contains what an
interactive test environment needs. `System.conditions` is a `repeated Command`, and
`Command` carries `region_type` / `region_id`, so an in-game event *is* a boundary condition
applied to a region -- no new mechanism required. Likewise `System.local_transform /
local_rate / local_accel` are already rigid-body state slots, and `System.physical_constants`
is a `Record64` that can carry gravity and air density with SI unit strings.

The consequence: **the played session and the study definition are the same artifact.** Run it
with pseudo-physics for fun; flip promotion on and those identical bytes drive xcompute-server
through the user's local xcompute-client. Nothing is translated between the two modes.

## Modules

| file | role |
|---|---|
| `xctb_bindings.py` | locates the canonical bindings (repo symlink invariant) |
| `xctb_physics.py` | deterministic SoA kernel: gravity, aero loads, ground contact, 240 Hz fixed step |
| `xctb_events.py` | events -> `concept.proto` Commands with SI data; builds/promotes a `System` |
| `xctb_session.py` | isolated, content-hashed session snapshots; subsystem closure resolution |
| `xc-testbed.py` | entry point: simulate -> detect impact -> emit boundary conditions -> snapshot |

## Running

    python3 xc-testbed.py                          # 100 elements; 0 Complete / 3 Warning / else Error
    python3 xc-testbed.py --elements 1000          # scale the release
    python3 xc-testbed.py --reference path.xcg     # resolve a geometry reference too
    python3 xc-testbed.py --benchmark              # sweep element counts, report throughput
    bash tests/run_tests.sh                        # full suite

Exit codes follow the platform Status convention used across `apps/`: **0** Complete,
**3** Warning (e.g. a declared reference could not be resolved), anything else Error.

## Design notes worth knowing

- The kernel is deterministic by construction: fixed step, no wall-clock, seeded randomness.
  A session's trace can therefore become the driver for a real study and still reproduce.
- Tests assert *exact* invariants rather than fuzzy tolerances. Free fall under semi-implicit
  Euler has a known offset from the analytic solution (`0.5*a*dt*t`); removing it leaves a
  residual below 1e-9 m, which is a far stronger check than "close enough".
- Session snapshots are copies with SHA-256 provenance and read-only files, so playing never
  mutates the live server's session. Tampering with a snapshot is detected by `verify()`.
- Rendering: measurements show numpy per-triangle rasterization at ~1 fps for 4k triangles,
  while pixel/sample-parallel work (SDF ray marching) reaches 36-133 fps. The plan is WebGL
  fragment-shader ray marching against `Topology.implicit_shape`, which the schema already
  describes as SDF primitives. Note the in-repo JavaScript gencode is CommonJS, so browser use
  needs bundling or protobufjs-light -- unverified at time of writing.

## Scaling

**Gameplay scale target.** The game is not meant to simulate a million volume elements. It works
on **face elements and their associated nodes**, or -- as a future upgrade -- on implicit shapes
described by an SDF/operator pipeline (`Topology.implicit_shape` already carries such a tree).
The element sweep below is therefore a stress test of the kernel, not the intended play
configuration; read the large rows as headroom, not as a target.

`--benchmark` sweeps 10 / 100 / 1k / 10k / 100k / 1M elements and writes `_runs/benchmark.json`.
`make_benchmark_shots.py` renders one image per case into `previews/benchmark/`; see that
directory's PROVENANCE.md for why those use projected billboards rather than the SDF marcher.
Measured on the development host: throughput plateaus near **6.5-6.8 million body-steps/s** from
10k elements upward (memory-bandwidth bound), with a ~90 us floor at small counts where numpy
call overhead dominates rather than physics. Ten thousand elements is the largest size that keeps
4 substeps of 240 Hz physics inside a 60 fps frame; beyond that the kernel still runs, just not
in real time.

State fill is vectorised (`make_specimens` / `build_world`), and boundary-condition construction
costs O(impacts), not O(elements) -- so scaling the release does not scale the protobuf work.
One known cost at 1M elements: peak RSS (~320 MB) far exceeds the state itself (~84 MB) because
`step()` allocates temporaries each call. Preallocated scratch buffers would fix that; not done yet.

## Web gameplay (offline)

`web/index.html` is a self-contained test cell: open it directly (`file://`) or serve it from
the hypervisor deck. No server, no RPC.

    python3 xc-testbed.py --serve-web     # optional convenience; plain file:// also works

Controls: arrows apply lateral thrust, `Space` deploys a brake (changes Cd and reference area,
which records a deployment event), `G` fires a seeded gust, `R` resets. Impacts record an
event with the speed measured by the kernel at contact.

Why a ray marcher rather than a triangle rasteriser: measurements in the project bundle put
numpy per-triangle rasterisation at ~1 fps for 4k triangles while pixel-parallel sphere tracing
reached 36-133 fps on CPU alone; on a GPU the same shader is cheap. It also matches the schema,
where `Topology.implicit_shape` already holds SDF primitives.

Two properties matter for later promotion:

* **Kernel parity.** `web/physics.js` mirrors `xctb_physics.py`, and
  `web/tests/parity_test.py` runs an identical scenario through both engines, agreeing to
  ~2e-16 relative (a few ULP -- summation order only). The physics played in the browser is
  therefore the physics that would be studied.
* **Determinism.** Debris and gusts come from a seeded PRNG, so a session replays exactly.

Export currently writes JSON. Binary `.xcs` emission stays on the Python side
(`xctb_events.promote`) so one implementation owns the wire format; in-browser protobuf would
need bundling or protobufjs-light, since the repo's JS gencode is CommonJS.

## Not yet wired

`ClientProvider` (xcompute-client backed file retrieval) is a deliberate stub: its RPC surface
has not been confirmed, and the contract is fixed as `fetch(name) -> bytes`, so wiring it up
touches one class only.
