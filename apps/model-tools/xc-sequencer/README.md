# xc-sequencer — instruction sequences as connected graphs

Authoring tool for solver instruction sequences as connected graphs over XC-Messages.

A `Messages::System` already *stores* its pipeline as a graph: `Script.sequence` is the spine and
`Command.before/after` compose optional sub-solvers around it, making the computational pipeline
recursive or iterative at a high level (called once before and/or after the sequence at hand).
xc-sequencer reads that structure over the open
[XC-Messages](https://xplicitcomputing.com/docs/tutor/xcmessages.html) schema, derives property-key
dataflow across it, gates both deterministically, and edits it surgically.

It solves no physics. It is the **authoring** complement to `xc-modelqa`'s auditing gate: modelqa checks a
system field-by-field; xc-sequencer shows and edits the instruction graph itself.

```
Messages::System ──P──▶ InstructionGraph ──gates──▶ findings (exit 0/3/1)
   (nested protobuf)      nodes + two edge classes        │
                  ◀──── edits written back surgically ───┴──▶ browser editor / SVG
```

## What it does

- **projects** a `System` onto a graph whose node identity is *structural* (`Command.id` is only valid
  within one server session, so it cannot anchor edits across saves)
- keeps the schema's own two edge classes distinct: **control** (stored — sequence order and
  before/after composition) versus **dataflow** (derived from property-key producer→consumer matching)
- computes the canonical **execution order** statically, since `before`/`after` run once around the
  sequence at hand — so ordering findings are evidence, not inference
- gates with a deterministic **G-code** family and house Status semantics: **0 Complete**, **3 Warning**,
  anything else **Error**; informational outliers never fail a gate
- **edits surgically**: one mutation touches that node and its ancestor chain only — verified on the
  96-node fixture, where 94 of 96 commands stay byte-identical after an insert

## Quick start

```bash
python3 xc-sequencer.py info   path/to/system.xcs     # census: nodes, edges, depth, vocabulary
python3 xc-sequencer.py check  path/to/system.xcs     # G-code gates; exit status carries the verdict
python3 xc-sequencer.py order  path/to/system.xcs     # computed execution order (report-only)
python3 xc-sequencer.py render system.xcs --out graph.svg   # draw it (headless, deterministic SVG)
python3 xc-sequencer.py serve  system.xcs                   # open an interactive browser view
python3 xc-sequencer.py demo                          # runs over bundled fixtures, no arguments
```

## Rendering & overview mode

`render` emits pure-stdlib SVG — no matplotlib, no cairo, no display. Output is deterministic by
construction (no timestamps, sorted iteration), so two renders of an unchanged system are byte-identical
and the file doubles as a regression fixture.

A 96-node sequence is legitimate but unreadable flat, which is what **G501** flags. Overview mode answers it:
an oversized subtree folds into one box occupying one column (`equalization_loop` → `+61 nested`), keeping the
spine readable while hiding its interior. Two rules make that useful rather than empty — folds never nest, and a
**root is never folded**, since folding the root would hide the entire pipeline. Hovering any box reveals the full
algorithm name and structural path (names like `make_element_quality_histogram` outrun the box width).

```bash
python3 xc-sequencer.py render system.xcs --out g.svg                  # auto: fold when large
python3 xc-sequencer.py render system.xcs --out g.svg --no-collapse    # every instruction drawn
python3 make_screenshots.py                                            # regenerate screenshots/
```

Screenshots in `screenshots/` are drawn by this same renderer — never re-implemented.

Editing is dry-run by default — nothing is written until you name an output file:

```bash
python3 xc-sequencer.py add  system.xcs project_boundary_nodes_sdf --out edited.xcs
python3 xc-sequencer.py nest system.xcs 'script[0].sequence[0]' clean_cells_by_sdf --slot before
python3 xc-sequencer.py link system.xcs 'script[0].sequence[1]' inputs 'Distance|Gradient'
python3 xc-sequencer.py rm   system.xcs 'script[0].sequence[2]'          # refuses if it owns children
```

Accepts `*.xcs` (binary) or the JSON system form; both are first-class in XC-Messages.

## Gates

| code | sev | check |
|---|---|---|
| G101 | E | cycle in stored structure — impossible by construction, so it fires only on hand-edited files |
| G102 | E | empty `function.name` while claiming `args_are_set`/`is_ready` |
| G103 | E | duplicate non-zero `Command.id`, scoped **per script** (matching modelqa M104) |
| G104 | W | `region_type` set without `region_id`, or vice versa |
| G201 | W | input property key bound to no producer and no source |
| G203 | W | ambiguous producer: one key emitted by several commands (nearest-preceding policy applied) |
| G301 | E | unparseable unit string on a key that carries data |
| G302 | E | one property key declared at two different dimensions (e.g. `T` as K and as N) |
| G303 | I | equivalent unit spellings aliased for one key (`Pa` vs `N/m^2`) — mentioned, never failed on |
| G304 | W | derived key contradicts its base quantity under the modifier convention (`Distance\|Gradient` declared as metres) |
| G401 | E/W | consumer precedes producer under computed order — **W** when loop-carried or attribution is ambiguous |
| G501 | I | complexity outlier (nodes/depth/algorithms beyond the readable band) → overview mode recommended |
| G502 | I | recurring subsequences detected → grouping offered rather than drawn node-by-node |

G3xx is what no other app in the deck does: it checks unit strings **along dataflow**, so a finding names the
instruction that disagrees rather than merely reporting that a system is inconsistent. Two kinds of statement are
kept apart — *evidence* (what the message declares: G301–G303, pure algebra) and *convention* (what a modifier stage
means: G304). `X|Gradient` is read as a spatial derivative because that is how `grid_gradient` uses it; since that
reading is inferred, it stays advisory and table-driven (`xcseq.dims.STAGE_UNITS`) rather than an error. An
unrecognised modifier makes no claim at all.

**Edge classes are visually distinct by colour *and* geometry**, not dash pattern alone: containment is solid and
quiet, sequence order is dotted, property-key flow is blue with an arrowhead and a key label. Sequence edges used to
be dashed exactly like dataflow read as, so disabling dataflow still left lines on screen that looked like the thing
you had just disabled — now nothing blue is emitted at all when it is off.

G401's loop-carried exception matters: an ancestor consuming data produced by its own descendant —
`equalization_loop` reading what `force_equilibrium` writes, with `exec_count=500` on the producer — is
**iteration at a high level**, not a defect. Detection uses stored counters, never name heuristics.
G5xx likewise describe *the picture*, so an unusually large sequence is flagged for the user instead of
being rendered as hair and called broken.

## Two semantics worth knowing before editing

- **Containment is nesting.** `before`/`after` hold real sub-messages, so removing a command removes its
  entire composed subsequence. The CLI refuses to delete a node that owns children unless you pass
  `--yes`; the editor must do the same.
- **Ancestors change when their children do.** An edit rewrites the edited node plus every container on
  the path to it — unavoidable in a nested format, and bounded by nesting depth (6 in the fixture).

## Three front ends, one model

| front end | for | needs |
|---|---|---|
| **CLI** (`info`/`check`/`order`/`add`/…) | scripting, CI, pipelines | nothing — no terminal, no display |
| **TUI** (`tui`) | interactive use over plain SSH | a `TERM`; curses only |
| **GUI** (`serve`) | desktop inspection, pan/zoom/click | loopback HTTP (tunnel with `ssh -L` for remote) |

All three read the same graph and report the same G-codes; none of them can disagree about what the system says.

### SSH compatibility

Verified rather than assumed:

- every CLI verb runs with stdout redirected, and **exit status survives** (0 / 3 / 1) — usable in `if` and CI;
- **no verb imports curses at startup**, including `tui --help`, so even asking about the terminal view works on a
  machine with no terminal (`curses` is imported lazily inside the verb);
- markers are **ASCII only** (`[E] [w] [.]`) — no box-drawing or unicode for older clients to mangle;
- `render` output is **byte-reproducible**, so a remote run can be diffed against a local one.

The browser view tunnels cleanly: `ssh -L 8770:127.0.0.1:8770 host`, then open the printed URL locally.

### TUI keys (standard only)

```
j/Down down   k/Up up   g/G top/bottom   Enter or Tab fold/unfold
/ filter by algorithm or property key   n clear filter   ? help   q quit
```

It opens in overview mode using the *same* fold rule as the SVG renderer (`layout.fold_set`), so a subtree collapsed
in one front end is collapsed in the other. The row model is pure data and unit-tested directly; only the drawing
touches a terminal.

## Front end: a loopback browser view

```bash
python3 xc-sequencer.py serve system.xcs            # http://127.0.0.1:8770 (--port to change)
```

One dark panel, stdlib HTTP, vanilla JS — no framework, no build step, matching `xc-hypervisor.py`'s own idiom.

**Vertical flow is the default.** A solver pipeline is not square: as a tidy tree this system ran ~4600px wide
against ~750px tall, so fit-to-window shrank it into an unreadable smear where six nesting levels were invisible.
Vertical puts depth on X (levels read as columns) and order on Y — 96 boxes in a panel-shaped canvas. An
**orientation** button switches back to the horizontal DAG when you want that shape; **overview** is now a button,
not a checkbox, since it is a mode rather than a filter.

**Nothing selected → sequence overview**: instruction count, scripts and models, a depth histogram (so nesting is
visible at a glance), distinct algorithms, findings by code, referenced files — plus the field to append a new
instruction. **Select an instruction → its detail and actions**: type requirements (`argument_types`), optional
types, every port with its units and *which other instructions touch that key* (so a connection can be made to
something real rather than invented), region binding, exec counters, device capability, findings filed against it,
and buttons to nest before/after, swap out the bound algorithm, connect a property-key port, bind a zone, or remove.
Edits post to `/api/edit` and re-render with fresh gates; an unknown operation or missing argument is refused rather
than guessed at.

Zoom steps are gentle (8% per notch, clamped) and both zoom and pan convert client pixels through the SVG's
*rendered* rect — using the container width was the old bug: when the drawing overflowed its scroll box the two
disagree, so a one-pixel drag moved the view several units at once.

**The browser draws nothing itself.** `/view.svg` returns output from the same renderer that produces headless
screenshots, tagged with `data-*` attributes for hit-testing — so box geometry exists in exactly one place and a
click can never disagree with a screenshot. Non-interactive rendering is untouched by this, which keeps committed
screenshots byte-stable.

Two security postures are deliberate:

- **loopback only** — binds `127.0.0.1`, so a viewer for solver definitions is not reachable from the network;
- **the file is fixed at launch** — the API accepts no path parameter, so there is no traversal surface to get wrong.
  A test asserts that an arbitrary route (`/etc/passwd`) returns 404 rather than reading disk.

Browser over Tkinter was a decision on evidence: `xc-hypervisor.py` already ships a capable UI as stdlib HTTP plus
one dependency-free panel, while Tkinter would duplicate interaction code, need Xvfb for screenshots, and require X
forwarding over SSH.

## Requirements

- Python 3.10+, `protobuf` (bindings vendored under `bindings/python/`; regenerate with `python3 bindings/build.py`)
- No C++ build, no server dependency — schema-first like every app in this deck

## Tests

```bash
python3 make_sample_data.py      # regenerate fixtures (dimensional cases included)
bash tests/run_tests.sh          # 38 unit tests + CLI/edit/render/dims smoke → test_runs/
```

Dimensional fixtures are generated, never hand-edited: `dims_clean`, `dims_conflict` (`T` as K *and* N),
`dims_alias` (`Pa` vs `N/m^2`), `dims_badunits`, and `dims_stage`. Each declares exactly one defect so a test
failure means the code moved, not that someone touched a data file.

The standing stress fixture is the real mesh-generation system shipped by `xc-viz` (96 nodes, depth 6,
70 distinct algorithms). It must trip G501/G502, resolve its four-way `Distance` ambiguity to a warning,
classify `equalization_loop → force_equilibrium` as loop-carried rather than an error, and survive an
insert with only its ancestor chain altered. A regression there means the gates or edits have stopped
coping with real-world complexity.
