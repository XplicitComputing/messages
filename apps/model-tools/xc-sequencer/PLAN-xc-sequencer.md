# xc-sequencer — Conceptualization & Plan

*An app to create, connect, edit, and visualize instruction sequences as connected graphs,
built from algorithms (verbs) bound to objects (nouns), over the open XC-Messages schema.*

Prepared by ProtoAI · grounded in a live clone of `XplicitComputing/messages` @ `d346b37`
and an installed `xcserver` build. **Rev 3** — M0–M3 implemented and verified.

---

## 0. Evidence base (measured, not assumed)

| source | finding |
|---|---|
| `concept.proto:50-76` | `Function` = *algorithm not yet bound*: `argument_types`, `inputs/outputs/constants/to_be_defined` (property-key ports), cpu/gpu flags. |
| `concept.proto:91-92, 111` | `Command.before/after` are **repeated Command**; `Script.sequence` is the spine — *the graph already exists in the schema*. |
| real dump (`xc-viz/data/demo_system/.demo_system.json`) | 96 commands, nesting depth ≤ 6, all ids distinct; argument-type vocabulary small and closed: TriangulationData(56), MeshGeometry(34), GridGeometry(21), GridControl(7), System(s)(11), MeshControl(5), PropertyKey(1). |
| same dump, property keys | `Distance` is **produced by 4 commands**; derived keys appear (`AnyProperty → AnyProperty\|Gradient`). |
| same dump, repetition | algorithms repeat as separate copies (`relocate_all` ×3 …); **zero reused non-trivial subtree shapes** — real files are trees. |
| round-trip probe | untouched messages re-serialize byte-for-byte (verified on both fixtures). |

---

## 1. Zeroth principles

1. **The graph already exists.** `before`/`after` *are* edges; `Script.sequence` is the spine;
   `Function.inputs/outputs` are typed ports keyed by property-key strings. Derive a view — never invent
   a competing data model.
2. **No schema changes.** Everything derives from the four canonical protos, so `.xcs` stays interoperable.
3. **Two edge classes, never conflated.** *Control* edges are stored (sequence order + before/after
   composition); *dataflow* edges are derived from PK matching. Rendering them alike would launder inference
   into fact.
4. **Conservation law = surgical edits.** An untouched command re-serializes identically; nodes *borrow*
   their `Command` from the live message rather than copying it (§2).
5. **`Command.id` is not a persistent key** (`concept.proto:83`: valid only within one server session).
   Node identity is structural — `script[0].sequence[3].before[1]`.
6. **Dimensional analysis rides on edges.** Every PK carries a unit string; modifier stages imply dimension
   transforms (ICCFD11-2022-0802 §4.1). Reserved for M5.
7. **Ambiguity is surfaced, not guessed.** Measured multi-producer keys (`Distance` ×4) make auto-wiring
   policy-driven and auditable.
8. **Execution order is computable**, so it need not be inferred (§2).

---

## 2. Execution semantics & the duality

Author-confirmed: `before`/`after` are optional solver sequences that make the pipeline recursive or
iterative at a high level, typically called once before and/or after the sequence at hand.

```
exec(S) = exec(S.before) ++ S.sequence ++ exec(S.after)
exec(C) = exec(C.before) ++ C.body     ++ exec(C.after)      # recursing on both
```

Recursion therefore yields a **total order computable statically** — which is why ordering findings are
evidence rather than inference. All of this lives behind one pure function (`execution_order()`), so a future
correction is a one-line change.

Three consequences, each verified against the fixture:

1. **Iteration needs no cycles.** Stored structure stays acyclic while execution repeats; repeated algorithm
   names are *expected*, never defects (G502 offers grouping instead).
2. **Loop-carried flow must be annotated, not failed.** `equalization_loop` consumes `Displacement|Magnitude`
   produced by its own descendant `force_equilibrium`, with `exec_count=500` on the producer — that is iteration.
   Detection uses stored counters, never name heuristics. Gates consult *candidate* relations (`ports.candidate_pairs`),
   because forward-only resolution would silently drop exactly this structure before any gate saw it.
3. **Cost overlays come free.** `exec_count`/`simd_size` are stored (counts up to 1842 in the fixture).

### Two edit semantics discovered by testing (M3)

- **Containment is nesting.** Removing a command removes its entire composed subsequence — deleting the root of
  the fixture deletes all 96 nodes. The CLI refuses unless `--yes`; the editor must do the same.
- **Ancestors change when children do.** One insert altered exactly 2 commands (`create_mesh`,
  `equalization_loop` — the ancestor chain to the insertion point) and left **94 of 96 byte-identical**.

---

## 3. App layout (house-conforming; xc-forge structure + coherence gates pass)

```
apps/workflow/xc-sequencer/
  README.md                     # first heading parsed into the hypervisor deck card
  xc-sequencer.py               # entry point; exit 0 Complete / 3 Warning / other Error
  make_sample_data.py           # deterministic fixtures, incl. one per dimensional gate code
  make_screenshots.py           # screenshots drawn by the app's own renderer — never re-implemented
  xcseq/
    __init__.py                 # public API + load/save/build_graph/severities_by_path
    model.py                    # Node/Edge/Graph, structural identity
    project.py                  # P: System → Graph ; execution_order() (the single semantic home)
    ports.py                    # PK parse/format, resolution policy, candidate pairs
    dims.py                     # G3xx unit algebra along keys; STAGE_UNITS convention table
    units.py                    # vendored parser (current 0-8 length enum)
    edit.py                     # surgical mutations: add/nest/remove/declare_port/bind_region
    gates.py                    # G-codes; deterministic; carries the exit status
    layout.py                   # tidy-tree placement + overview folding
    render_svg.py               # headless SVG (also serves the browser via data-* attributes)
    server.py  web/index.html   # loopback viewer: JSON API + single dark panel
  schema/{LICENSE, *.proto}     # license terms travel with the protos
  bindings/build.py             # canonical builder shim; python bindings via symlink (d346b37 convention)
  data/meshgen_stress.json      # standing stress fixture (96 nodes)
  tests/{test_sequencer.py, run_tests.sh}
```

---

## 4. Verbs

| command | meaning |
|---|---|
| `info` | census: nodes, edges by class, depth, algorithm vocabulary |
| `check` | G-code gates; exit status carries the verdict |
| `order` | computed execution order — report-only, never rewrites |
| `add` / `nest` | create an instruction on a script spine or compose it under another (`--slot before\|after`) |
| `link` | declare a property-key port (inputs/outputs/constants/to_be_defined) |
| `bind-region` | attach a Zone; refuses half-bindings that would trip G104/M105 |
| `rm` | remove one instruction; **refuses** if it owns nested instructions without `--yes` |
| `demo` | run over bundled fixtures, no arguments (also the bare-launch default) |

Edits are **dry-run by default**; nothing is written until `--out FILE` names a destination.

---

## 5. Gates — G-codes

| code | sev | check |
|---|---|---|
| G101 | E | cycle in stored structure (fires only on hand-edited files) |
| G102 | E | empty `function.name` while claiming `args_are_set`/`is_ready` |
| G103 | E | duplicate non-zero `Command.id`, scoped **per script** (modelqa M104 precedent) |
| G104 | W | `region_type` without `region_id`, or vice versa |
| G201 | W | input PK bound to no producer and no source |
| G203 | W | ambiguous producer — nearest-preceding policy applied, user informed |
| G401 | E/W | consumer precedes producer under computed order; **W** when loop-carried or attribution ambiguous |
| G501 | I | complexity outlier (nodes>48 / depth>4 / algorithms>32) → overview mode recommended |
| G502 | I | recurring subsequences → grouping offered rather than drawn node-by-node |

Severity → exit status: any E ⇒ 1, else any W ⇒ 3, else 0. **G5xx never fails a gate** — they describe the
picture so an unusually large sequence is flagged for the user instead of rendered as hair and called broken.
Reserved: G205 (name-convention advisory), G3xx dimensional analysis (M5).

---

## 6. Front end: browser, decided on evidence

| criterion | browser (stdlib HTTP + vanilla JS) | Tkinter |
|---|---|---|
| precedent | `xc-hypervisor.py`: `ThreadingHTTPServer` on 127.0.0.1, one 28 KB panel, **zero external JS deps** | exactly one app in the deck |
| interaction fit | SVG/DOM: pan/zoom/hover/drag native | Canvas needs hand-rolled hit-testing |
| headless tests/screenshots | renderer is pure Python — runs anywhere | needs Xvfb/Xorg *and* a built `dummy_drv.so` |
| remote/HPC use | loopback HTTP tunnels via `ssh -L` | needs X forwarding |

**Decision: browser.** Tkinter dropped from scope rather than deferred. One layout module feeds both the
headless SVG exporter and the loopback editor.

---

## 7. V&V

- **Conservation**: untouched message re-serializes byte-for-byte (both fixtures).
- **Total order**: `execution_order()` covers every command exactly once, no duplicates.
- **Surgical edits**: one insert changes only the ancestor chain; ≥90 of 96 commands stay identical.
- **Gate gradings**: loop-carried ⇒ warning not error; G5xx informational; clean system exits 0.
- **Deletion semantics**: leaf removal takes one node; container removal is refused without `--yes`.
- **Layout accounting**: drawn boxes + folded subtree sizes == total commands, exactly; no overlaps; roots unfolded.
- **Render determinism**: identical bytes for identical input; SVG well-formed with expected shape counts.
- **Dimensional gates**: one generated fixture per code (clean / conflict / alias / badunits / stage), each asserting
  the code *and* its severity — including that aliasing alone leaves exit status at 0, and that an unknown modifier
  makes no claim.
- **Viewer**: live loopback round trip over `/`, `/api/graph`, `/view.svg`; arbitrary routes 404; clean shutdown.
- **TUI**: row model tested directly (shared fold rule, subtree hiding, ASCII-only markers, detail lines carry G401);
  pty smoke test drives real keys and asserts only observable state counts.
- **SSH posture**: verbs run piped with exit status intact; no verb imports curses at startup (`tui --help` works with
  `TERM` unset); render output byte-reproducible for cross-session diffing.
- **Panel**: overview block when nothing is selected; per-port units and partners on selection; HTTP edit round trip
  including refusal of unknown operations.
- Standing stress fixture asserted by `tests/run_tests.sh` (62 unit tests across seven stages).

---

## 8. Ecosystem position

```
CAD/mesher ─▶ xc-xfer ─▶ xc-meshqa (mesh gate)
                              │
              xc-sequencer (this app: author instruction sequences as graphs)
                              │
            xc-modelqa (model gate) ─▶ xc-copilot (populate) ─▶ xcompute-server
```

Orthogonal to solvers; complements `xc-editor-gui` (schema-*agnostic* field editing) as the *semantic*
editor. Discovered by the hypervisor with no code change — bare launch runs `demo`, so the planned one-line
`DEFAULT_COMMANDS` edit turned out unnecessary.

---

## 9. Milestones

| phase | deliverable | status |
|---|---|---|
| M0 | feasibility probe over real systems | ✅ |
| M1 | projection P, census, round-trip + total-order tests, contract gates pass | ✅ |
| M2 | resolution policy, G-codes (G1xx/G2xx/G401/G5xx), `check`/`order` verbs | ✅ |
| M3 | surgical edits (`add/nest/rm/link/bind-region`), deletion hazard guard, 22 tests + harness | ✅ |
| M4 | `layout.py` + `render_svg.py`, `render` verb, screenshots, overview/collapse for G501 outliers; 31 tests | ✅ |
| M5 | G3xx dimensional gates along dataflow, vendored `units.py`, generated fixtures; 38 tests | ✅ |
| M6 | browser front end: loopback `serve`, `/api/graph` + interactive SVG, panel with inspect/pan/zoom | ✅ |
| M7 | TUI (curses) as the SSH-friendly variant; three front ends over one model | ✅ |
| M8 | UX maturation from field review: vertical layout, edge-class clarity, panel overview/detail/editing; 62 tests | ✅ |

### M8 findings worth recording (from user review of the built panel)

- **The tidy tree was the wrong default shape.** Measured: 4472×378 px — an 11.8:1 panorama that fit-to-window turns
  into a smear where six nesting levels vanish. `layout_vertical` puts depth on X and order on Y (96 boxes,
  ~0.37:1), so the levels are visible instead of folded away. Horizontal remains available as a mode.
- **"Dataflow still dashed when disabled" was a styling bug, not a logic one.** Dataflow paths were correctly omitted;
  *sequence* edges shared the dashed style, so lines that read as flow remained. Each class now differs by colour and
  geometry (solid / dotted / blue-arrowed), verified by asserting zero `#4aa3ff` paths when disabled.
- **Zoom and pan sensitivity came from wrong scale math.** Pan converted client pixels via the container width; when
  the drawing overflowed its scroll box that disagrees with the rendered size, so one pixel moved several units. Both
  now use the SVG's rendered rect, and zoom steps are gentle (8%, clamped) instead of compounding ~10×.
- **Editing reached the panel.** `POST /api/edit` drives a fixed operation table (`add`, `nest`, `remove`, `rename`,
  `declare`, `bind-region`) against the launch-time file only — loopback, no path parameter, unknown ops refused with
  HTTP 400. `rename_command` is the "swap out": it changes `function.name` and nothing else, so bindings survive.
- **Ports now answer "what can this connect to?"** The payload carries each port's units plus its *partners* — which
  other instructions produce or consume that key — computed from candidate relations rather than drawn edges.
- **Two of my own new tests were wrong before the code was.** `clean_system` has no dataflow edges and
  `meshgen_stress` has none sequence-wise (one root command per script), so both fixtures pass vacuously for edge-class
  assertions. The test now builds a two-command system that provably contains both classes, with premise asserts.

### M7 findings worth recording

- **Three front ends, one model.** CLI for scripting and CI, curses TUI for plain SSH, browser panel for desktop. All
  read the same graph and emit the same G-codes, so they cannot disagree about what a system says.
- **The fold rule is shared, not duplicated.** `layout.fold_set()` is now public and used by both the SVG renderer and
  the TUI's opening state — one definition of "oversized", so collapsing something in one view collapses it in the other.
- **TUI splits pure model from renderer.** `rows()` returns plain records with no terminal involved, so the logic that
  decides *what* to show is unit-tested directly; only drawing touches curses. That split is what made this testable at all.
- **Two harness bugs found by being caught lying.** The pty smoke test asserted on a status line that an absolute path
  had pushed off-screen (fixed: basename in the bar — also better UX in narrow SSH windows), and `unittest | tee` masked
  test failures under `set -e`, so "ALL TEST RUNS PASSED" could print over a red suite. Fixed with `pipefail`; the pty
  test now skips on `TERM=dumb` instead of testing curses rather than xc-sequencer.
- **Honest limit**: TUI *logic* and live key-driven state transitions are verified (35→31 rows on fold, filter to 8);
  pixel-perfect redraw is not, because the pyte harness proved unreliable for it. A human should eyeball it over SSH.

### M6 findings worth recording

- **One renderer, two consumers.** Rather than re-implementing drawing in JavaScript, `render()` gained an
  `interactive` flag that tags each box with `data-path`/`data-algo`; the panel fetches that SVG and JS handles only
  pan/zoom/select. Geometry therefore exists once, a click cannot disagree with a screenshot, and non-interactive
  output stays byte-stable so committed screenshots never churn.
- **Security by absence of surface.** The server binds `127.0.0.1` and takes *no* path parameter — the system file is
  fixed at launch, so there is nothing to traverse. Asserted by test (`/etc/passwd` → 404) rather than assumed.
- **One round trip.** `/api/graph` carries census, per-node bindings and findings grouped by path, so selecting a node
  resolves from memory; the picture and inspector cannot drift apart.
- **Live HTTP is tested, not assumed** — an ephemeral-port server is started in the unit suite (skipped only where the
  sandbox forbids binding), covering content types, payload shape, and the refusal path.

### M5 findings worth recording

- **The deck's three vendored copies of `units.py` have drifted.** `xclab` and `xcviz` are byte-identical and track
  the current length-unit enum (0–8: m, cm, mm, um, km, in, ft, yd, mi — matching the comments now in
  `concept.proto`/`meta.proto`/`vector.proto`); `xcmq`'s copy still documents **0–7 starting at mm**. xc-sequencer
  vendors the current variant. Worth reconciling upstream: a stale enum silently mis-scales every local→SI length
  conversion in that app.
- **Evidence and convention are kept apart.** G301–G303 are pure algebra on strings the message declares; G304 rests
  on an *inferred* modifier reading (`X|Gradient` = d/dlength, from how `grid_gradient` uses it), so it is advisory,
  table-driven (`STAGE_UNITS`), and silent for unrecognised stages rather than guessing at someone's physics.
- **Modifier semantics are expressed as unit multipliers**, reusing the vendored `Unit.__mul__` instead of hand-rolling
  exponent arithmetic — one place where dimensions are computed, not two.
- **Regression guard held**: the stress fixture carries no unit annotations and stays silent under G3xx; modelqa's
  clean system remains green. New gates must not turn complex-but-sound real data red.

### M4 findings worth recording

- **Layout is a tidy tree, not a Sugiyama DAG.** Containment *is* nesting, so leaves take consecutive slots and
  parents centre over children — non-overlap by construction. Execution order agrees with this placement rather
  than fighting it (`execution_order()` visits before-children → node → after-children → next sibling), so temporal
  flow reads left-to-right without a second coordinate system.
- **Two collapse bugs found only by measuring.** Folding recursed into children *and* drew them, so the summary box
  sat on top of a still-expanded subtree (canvas stayed 81 slots wide); and `hidden_nodes` double-counted nested
  folds to 274 on a 96-node graph. A folded subtree is now **one box occupying one column**, decided top-down.
- **A root must never fold.** Folding the root collapsed all 96 nodes into a single 248×162 canvas with zero edges —
"overview mode" that showed nothing. The spine stays; oversized inner loops fold (`equalization_loop` → `+61 nested`).
- **Rendering is pure stdlib and byte-deterministic**, so the SVG doubles as a regression fixture. No rasterizer
  exists in this environment, so visual checks are geometric instead: no box overlaps another, all fit the canvas,
  and labels truncate to box width with full names + paths exposed via SVG `<title>` tooltips.

**Standing stress fixture.** The mesh-generation system (96 nodes, depth 6, 70 distinct algorithms) is bundled as
`data/meshgen_stress.json`. It must trip G501/G502, resolve its four-way `Distance` ambiguity to a warning,
classify `equalization_loop → force_equilibrium` as loop-carried, and survive an insert with only its ancestor
chain altered. The author has flagged it as possibly idiosyncratic — hence outliers are *flagged*, never failed.

---

## 10. Risks & open questions

- **Sequence-order tolerance of the server is unknown.** Conservative default: preserve structure; edits append or
  insert rather than reshuffle, and `order` never rewrites without an explicit flag.
- **The algorithm catalog churns** (≈200 today, more every few weeks): it must be refreshable data with
  import-from-file, never a hardcoded list. Observed examples are explicitly a small subset.
- **Command-level invocation nuance**: `concept.proto:91-92` says "called from within bound function"; the model
  composes both levels identically behind `execution_order()`, so confirming it later costs one line.
- **Protobuf 3 cannot distinguish unset from zero** — `region_type=0` may mean "nodes" or "unset"; gates phrase such
  cases as warnings (house precedent: length-unit resolution).
