# xc-shape — Implicit Geometry Authoring Tool: Plan

*Build just about any constructive solid from SDF primitives and operators, inspect the
tree that defines it, and export it into the XC-Messages ecosystem — in WebGL.*

Prepared by ProtoAI · grounded in `2ray.zip` (`gpu_implicit_renderer`, extracted and read
in full) and the live XC-Messages schema (`spatial.proto` / `concept.proto`).
**Rev 2 — M0 + M1 implemented in `xc-shape/`** (transform operators, stack evaluator,
WebGL2 app, `.dx3` format, additive `Messages::Shape` extension). Format is now
**`.dx3`** throughout; the XC-Messages schema may be adjusted additively.

---

## 0. Evidence base (measured, not assumed)

| source | finding |
|---|---|
| `common/sdf_tree.hpp` | CPU tree → post-order `FlatProgram` (`flatten()`, children before parents, root last, shared subtrees emitted once). Node = `{op, k: float, left, right, params[12]}`; `pack()` emits a byte-exact std140 block, **80 bytes/node** (16 B `uvec4` + 4×16 B `vec3`). Default capacity 204 (= 16 KiB guaranteed-min GL 4.1 block). |
| `shaders/fragment.glsl:74-85` | GPU evaluator is a **single forward pass over scalars**: `results[i] = unary_operator(op, results[n.y], k)` / `binary_operator(op, results[n.y], results[n.z], k)`. Primitives get `pos` + 4×`vec3`; operators never see position. |
| `common/sdfops.h` | Unary codes: `INVERT 130`, `SHELL 132`, `THICKEN 134`, `THIN 135`; stubs only for `ROUND 140`, `REVOLVE 142`, `EXTRUDE 144`, `ELONGATE 146`. Binary: `UNION 160 … MIX 172`. **No translate / rotate / scale exists anywhere.** Free unary slots: 131, 133, **136–139**, 141, 143, 145. |
| `common/sdf_text.hpp:199` | `.dx3` parser rejects operators with >1 leading scalar (`params.size() > 1`). Transforms need 3–4 scalars — the parser's operator model must be generalized, not just extended with keywords. |
| `common/sdf_tree.hpp` (flatten) | Internal nodes already carry 12 param floats in the flat program (zeroed today). Transform parameters therefore fit the existing UBO layout **with no size change**. |
| `common/sdf3d.h` (`sdf3d()`) | 34 primitives, all centred at the origin, parameter packing is idiosyncratic per case (e.g. `sphere` reads `p1.r`; `torus` reads `p1.x, p1.y` and rings in the *xy*-plane; `cone_capped` reads `p1.z, p1.y, p1.r`). There is **no parameter schema** anywhere — only flat numbers in `.dx3`. |
| `src/gpu_implicit_render_test_3d.cpp:603` | Desktop host queries `GL_MAX_UNIFORM_BLOCK_SIZE`, injects `MAX_NODES`, assembles the fragment shader at load time by prepending `element_types.h` + `sdfops.h` + `sdf3d.h` + `color.h` and textually rewriting `double→float` etc. GLFW/GLEW/OpenGL 4.1 only. |
| `shapes/*.dx3` (6 files) | Every demo is concentric: primitives sit at the origin and are combined in place. Without transforms, authoring is limited to centred shapes — placement *is* the missing capability. |
| `spatial.proto` | `Messages::Shape { repeated Shape dependencies = 1; uint32 opcode = 2; uint32 element_index = 3; double value = 4; }`, hung off `Topology.implicit_shape = 14`. A recursive tree already exists in the schema — but it carries **one scalar**, so it cannot hold vec3 params or transforms as-is. |
| `spatial.proto` / house rules | Length units are a runtime enum (`length_units`: 0=m, 1=cm, …). Authoring space is local geometry units; SI only at export boundaries. |

---

## 1. Zeroth principles

1. **The flat program is the contract; the tree is the document.** `FlatProgram` + std140
   `pack()` are already byte-exact and tested (`pack_test`). xc-shape reuses them verbatim;
   it never invents a second wire format for the GPU.
2. **Gold-standard headers stay gold.** `element_types.h`, `sdfops.h`, `sdf3d.h`, `color.h`
   are the single source of truth for op codes and formulas, on CPU and GPU. The WebGL
   build assembles its shader from them at *build* time (same textual rewrite as the
   desktop host). TypeScript never re-implements an SDF formula.
3. **Transforms remap position, not distance.** A transform node evaluates its child at a
   transformed point and corrects the returned distance by a conservative scale factor (§3).
   It is *not* a post-process on a scalar — which is why it forces an evaluator change (§2).
4. **Conservative distances only.** Raymarching steps `CFL·d` (`CFL = 0.5`). Any transform
   correction that can overestimate distance breaks the no-overshoot guarantee; non-uniform
   scale therefore uses `min|sᵢ|`, never `max|sᵢ|` (§3.2).
5. **The editor's source of truth is a mutable named DAG, not `SDFTree`.** The C++ tree is
   append-only with unstable indices — fine for parsing, wrong for editing. Flattening is a
   pure derived function recomputed on every edit (cheap at ≤1024 nodes).
6. **Inspection must show the truth.** Tree view, flat-program view, and viewport all derive
   from the same document; "isolate" previews by re-rooting the *derived* program, never by
   mutating or faking an operator.
7. **No schema change in v1.** Export is `.dx3` + a JSON UI sidecar. The `Messages::Shape`
   extension (§7) is proposed, additive, and gated on your separate common-library push.
8. **Determinism.** Same document → byte-identical `.dx3`, identical flat program, identical
   UBO bytes (the existing `pack_test` discipline, ported to TS).

---

## 2. The blocker: transforms break the forward-pass evaluator

Today's `sdf()` works because every operator is a function of child *distances* only.
A transform needs the child's distance at a *different point*. In post-order, parents are
evaluated after children — but position must flow **downward** (parent → child), opposite to
the data flow. No amount of extra `k`/`params` storage fixes this; the evaluation order
itself is wrong for transforms.

**Decision: replace the forward pass with an explicit-stack, top-down evaluator.**
`eval(root, pos)` walks the flat program depth-first, carrying `(pos, scaleCorrection)`
down and returning a corrected distance up. Fixed-size local arrays (`MAX_NODES` frames)
keep it allocation-free in GLSL ES 3.00 and avoid relying on function recursion, which
WebGL2 does not guarantee. Non-transform nodes behave exactly as today (same formulas,
same `k`), so the six demo shapes are regression fixtures for the rewrite.

```glsl
// shape of the new evaluator (pseudocode — full version in M1)
float evalNode(uint idx, vec3 pos) {
    // iterative: push frame {idx, pos, stage}; on first visit:
    //   primitive -> sdf3d(op, pos, params...)            [leaf]
    //   transform -> remap pos, descend into child        [position flows down]
    //   unary     -> descend, then unary_operator(...)    [distance flows up]
    //   binary    -> descend left, stash d1, descend right, combine
}
```

The CPU reference evaluator (needed for tests and for the tree inspector's numeric probes)
gets the same top-down shape in TypeScript; `sdf_tree_selftest`'s recursive-reference
technique ports directly. The flat program format itself is unchanged — only its consumer
changes.

---

## 3. Transform operators — specification for the common-library push

You will push these separately to keep infrastructure in sync; this section is written so
that push can be made without xc-shape's code existing yet. **Nothing here changes the
UBO layout, `MAX_NODES`, or any existing op code.**

### 3.1 Codes and parameter layout

All three are unary (130 ≤ op < 160), one child each. They use the node's existing
`params[12]` (4×`vec3`) — currently zeroed for internal nodes — and leave `k` unused.

| keyword | code | params | meaning |
|---|---|---|---|
| `translate` | **136** (`TRANSLATE`) | `p0 = t` (vec3) | child evaluated at `p − t` |
| `rotate` | **137** (`ROTATE`) | `p0 = axis` (unit vec3), `p1.x = θ` (rad), `p1.yzw = pivot` (vec3) | child evaluated at `R(−θ)·(p − pivot) + pivot`; distance unchanged |
| `scale` | **138** (`SCALE`) | `p0 = s` (vec3, all components ≠ 0) | child evaluated at `p / s` componentwise; distance × `min|sᵢ|` |
| `transform` | **139** (`TRANSFORM`) | flat indices: `params[0..2] = t`, `params[3..6] = quat xyzw`, `params[7..9] = s` — no pivot (13 floats would not fit the 12-float node; wrap in `translate` if needed) | combined form, for imported matrices; editor writes the 136/137/138 triple instead (see §5.3) |

Rationale: 136–139 are the only contiguous free unary slots below `ROUND 140`; using them
keeps the existing range classification (`op < 130` primitive, `< 160` unary, else binary)
valid in `fragment.glsl`, `sdf_tree.hpp`, and `sdf_text.hpp` with zero edits to those tests.
Axis-angle (not Euler) is canonical storage: unambiguous, no gimbal lock, composes by
nesting. The UI may offer Euler entry but converts to axis-angle on commit.

### 3.2 Distance correction (the part that must be right)

- **Translate / rotate:** rigid motions — `‖∇d‖ = 1` is preserved; return child distance as-is.
- **Scale, uniform** (`s = (a,a,a)`): exact: `d(p) = a · d_child(p/a)` for `a > 0`
  (use `|a|` if negative — reflection preserves distance magnitude).
- **Scale, non-uniform:** moving `δp` moves the child point by at most
  `‖δp‖ / min|sᵢ|`, so reaching the surface needs `‖δp‖ ≥ d_child · min|sᵢ|`.
  Return `d_child(p/s) · min|sᵢ|` — a **conservative underestimate**, safe for the
  `CFL = 0.5` marcher. Using `max|sᵢ|` (a common shortcut) overestimates and can step
  through thin features; do not.
- **Composition:** nested transforms compose naturally in the stack evaluator; each level
  applies its own correction to the distance coming back up. Smooth-op `k` is interpreted
  in the space of the node that owns it (i.e. *after* corrections from below) — document
  this, since scaling a child under a `smooth_union` does not rescale its `k`.
- **Pivot:** rotate/scale about `pivot` via `q = M⁻¹(p − pivot) + pivot`. Default pivot
  `(0,0,0)` keeps the common case to one vec3. (Scale-with-pivot in v1: editor writes it as
  `translate(pivot) ∘ scale(s) ∘ translate(−pivot)` only if a combined node is ever needed;
  canonical storage stays the plain triple.)

### 3.3 What changes in each common file

| file | change |
|---|---|
| `common/sdfops.h` | Add codes 136–139 + position helpers: `sdfTranslate(p, t)`, `sdfRotateAxisAngle(p, axis, θ, pivot)` (Rodrigues), `sdfScale(p, s)`. **Do not** add them to `unary_operator(op, sdf, k)` — that signature cannot express them. Add a separate transform dispatch used by the new evaluator; keep `unary_operator` for scalar ops only. |
| `common/sdf.hpp` | Mirror codes 136–139 (numerically identical, as today). |
| `common/sdf_tree.hpp` | Add `addTransform(op, child, params…)` validating: scale components finite and ≠ 0; rotate axis non-zero (normalize on store); angle finite. Keep `addUnary` rejecting transform codes so the two paths can't be confused. No layout change. |
| `common/sdf_text.hpp` | Generalize the keyword table from `(code, kind, arity)` to include a **parameter spec** (count + whether scalars fill `k` or `params`). Transform syntax: `translate 0.3 -0.2 0.1 child`, `rotate 0 0 1 0.785398 0 0 0 child` (axis, θ, pivot), `scale 1 2 1 child`. Remove the blanket `params.size() > 1` rejection for operators; enforce exact counts per keyword instead. |
| `shaders/fragment.glsl` | Replace forward-pass `sdf()` with the stack evaluator (§2); transform cases remap `pos` before descending. Everything else (marcher, gradient, backgrounds) is untouched — it already calls `sdf(pos)` as a pure function. |

### 3.4 Tests that must land with the push

- CPU reference: `translate(rotate(scale(sphere)))` vs. analytic sphere at random points,
  worst-case |diff| = 0 for rigid cases; ≤ tolerance and **never overestimating** for
  non-uniform scale (assert `d_computed ≤ d_true + ε` on a grid).
- `.dx3` round-trip: the three new keywords parse, reject wrong arity / zero scale /
  zero axis with line-numbered errors.
- Regression: all six demo shapes unchanged (node counts + flat bytes identical).

---

## 4. WebGL port

### 4.1 Target and stack

WebGL2 / GLSL ES 3.00, TypeScript, no UI framework (DOM tree + inspector; house precedent
is dependency-light browser apps). Vite is used **only** as build tool + shader assembler;
the output is a static bundle any XC-Messages app host can serve. No `npm` runtime deps in
the shipped page beyond the generated protobuf bindings (§7).

### 4.2 Program upload: UBO first, texture fallback designed-in

The desktop path (std140 UBO, `GL_MAX_UNIFORM_BLOCK_SIZE` → injected `MAX_NODES`) ports
directly: WebGL2 supports uniform buffer objects and std140, and the guaranteed-minimum
block is the same 16 KiB that yields today's default of 204 nodes. xc-shape queries
`MAX_UNIFORM_BLOCK_SIZE` at startup, clamps `MAX_NODES`, and surfaces the budget in the UI
("187 / 204 nodes"). Because driver limits vary, `FlatProgram` transport is abstracted:
the UBO backend is v1; a data-texture backend (nodes/params as float texels) is a drop-in
if a target device proves UBO-poor. The packer itself is shared — byte-exactness tests run
against the same TS port of `pack()`.

### 4.3 Shader assembly

Build-time script, mirroring `loadShader()`: prepend `element_types.h`, `sdfops.h`,
`sdf3d.h`, `color.h` (copied from the common library at build time — never vendored),
apply the same textual rewrites (`double→float`, strip `static`/`inline`), inject
`#version 300 es` + `#define MAX_NODES …u`, append `fragment.glsl`. A CI check fails if
the assembled shader's op-code constants drift from `sdf.hpp` — the black-screen failure
mode documented in the README becomes a build error instead of a runtime surprise.

### 4.4 Viewport

Reuse the existing marcher wholesale: fullscreen triangle, `invMVP` ray construction,
central-difference gradient, `CFL = 0.5`, background/isocontour modes (they double as
field-inspection views). Promote the shader's hard-coded constants (`MAX_ITERATIONS`,
`EPSILON`, light) to uniforms — the desktop code already flags them as candidates.
Camera: orbit/pan/zoom via pointer events (replacing GLFW callbacks); `devicePixelRatio`
-aware resize. Performance guardrails: adaptive step cap and epsilon floor as uniforms;
the current `MAX_ITERATIONS = 2000` is a desktop luxury, not a browser default.

---

## 5. Authoring model & tree inspection

### 5.1 Document model

```ts
interface ShapeNode {          // one named binding in the DAG
  id: string;                  // stable across edits (never an array index)
  name: string;                // .dx3 binding name, unique among live bindings
  op: number;                  // primitive kind or operator code (§3.1 ranges)
  params: number[];            // flat scalars, decoded via the schema (§6)
  k?: number;                  // scalar-op parameter (thickness, radius, mix…)
  children: string[];          // 0 / 1 / 2 child ids
}
interface Document { rootId: string; nodes: Map<string, ShapeNode>; units: LengthUnit; }
```

This is exactly the `sdf_text.hpp` binding environment made mutable. Flattening walks from
`rootId`, dedups by node identity (shared bindings = DAG, as in `.dx3`), and emits post-order.
Undo/redo is a command stack over document snapshots — never over flat indices.

### 5.2 Tree inspection (the requested feature)

- **Tree panel:** named bindings, expandable; each row shows op, decoded headline params,
  child count, and flat-program index when emitted. Selecting a node highlights it in the
  viewport via *isolate* (re-root the derived program at that node — no mutation).
- **Inspector:** schema-driven fields (§6) with sliders + numeric entry, unit-aware;
  binary-child order shown explicitly (swap matters for `subtract`/`difference`/`mix`).
- **Flat-program panel:** post-order table (`flat idx | op | left | right | k | params`)
  with a "verify" probe: a debug uniform evaluates `sdf(probe_pos)` and reports the value,
  so CPU reference and GPU can be compared live.
- **Operations:** add primitive / wrap selection in an operator or transform; duplicate as
  *shared* (same id, DAG) or *copy* (new ids); rename; delete with ancestor-chain warning;
  drag to re-parent. Every edit re-flattens and re-uploads — the viewport is always the
  document, never a stale cache.
- **Visibility:** per-node hide/solo exists only as a preview affordance (re-rooting /
  temporary exclusion from the derived program). It is UI state, never serialized, because
  "hidden" has no SDF meaning.

### 5.3 Transforms in the editor

A single **Transform** gizmo writes the canonical nested triple
`translate(rotate(scale(child)))` (omitting identity levels), so the tree always shows
plain 136/137/138 nodes and every other tool sees only the three primitives of §3.
Gizmo edits are local-space: dragging a handle edits the innermost transform that owns
that axis, not the world matrix. Negative scale is allowed but flagged (reflection flips
winding intuition; distance stays correct).

---

## 6. Primitive & operator catalog — schema as single source of truth

Today there is no machine-readable description of what any primitive's numbers mean.
xc-shape introduces a **schema table** (generated from, and checked against, `sdf3d.h` /
`sdfops.h`) giving each keyword: code, arity, parameter fields with labels, defaults,
ranges, and packing into the 4×`vec3`. The UI, the `.dx3` writer, the parser port, and
validation all consume this one table. Auditing `sdf3d()` surfaced quirks the schema must
encode honestly rather than paper over:

- `torus` rings in the **xy-plane** (`length(p.xy)`), unlike most primitives' z-axis
  convention — the inspector labels axes accordingly.
- `cone_capped` / `cone_round` read `p1.z, p1.y, p1.r` (height first) — field order in
  the UI follows the *function*, not the `.dx3` habit.
- Periodic fields (`gyroid`, `neovius`, …) are unbounded; they only become solids under
  `intersect`/`shell` with a bounding shape. The UI warns when a periodic primitive is
  the root.
- Unimplemented stubs (`ROUND 140`, `REVOLVE 142`, `EXTRUDE 144`, `ELONGATE 146`) are
  listed as *planned*, not offered. Completeness argument for v1: primitives + CSG +
smooth ops + transforms already express arbitrary constructive solids; revolve/extrude/
bend/twist/repeat are Phase-2 operators (§8), each needing the same position-remap
  treatment as transforms.

---

## 7. XC-Messages integration

**v1 (no schema change):** canonical interchange is `.dx3` (the existing, diffable text
format — now including transform keywords) plus a JSON sidecar carrying only UI state
(names, selection, camera, units). This keeps xc-shape interoperable with the desktop
renderer today.

**Proposed, gated on your push:** extend `Messages::Shape` additively in `spatial.proto`
(new fields 5+, old files still parse):

```proto
message Shape {
  repeated Shape dependencies = 1;   // children, in order (left, right)
  uint32 opcode = 2;                 // element_types.h / sdfops.h code — unchanged meaning
  uint32 element_index = 3;
  double value = 4;                  // legacy scalar k — keep for compatibility
  repeated float params = 5;         // packed vec3 slots, as in FlatProgram (12 floats)
  string name = 6;                   // binding name from the tree
}
```

`Topology.implicit_shape` then carries the whole authoring tree; `length_units` on the
owning control message records the local-unit → SI mapping at export. xc-shape generates
its JS bindings with `protoc --js_out` from the same four protos (plus this extension once
landed) and round-trips: `.dx3` ⇄ document ⇄ `Shape` tree, byte-stable for untouched
subtrees. Do **not** overload `value` to smuggle vec3s — that is exactly the kind of
silent corruption the house rules exist to prevent.

---

## 8. Milestones & acceptance criteria

| milestone | scope | done when |
|---|---|---|
| **M0 — common-library push** (yours, §3) | codes 136–139, `sdfops.h` helpers, tree/text validation, stack evaluator in `fragment.glsl`, CPU tests | six demos byte-identical; transform analytic tests pass (§3.4); desktop renderer renders a transformed `.dx3` |
| **M1 — WebGL core** | shader assembly from gold headers, UBO upload, orbit camera, marcher ported with uniform constants | all six `shapes/*.dx3` render in the browser pixel-comparable to desktop; `pack()` byte-exact test passes in TS |
| **M2 — document + tree inspector** | mutable DAG model, flatten-on-edit, tree/inspector/flat panels, isolate & probe | edit any demo param → viewport updates with no reload; flat panel matches C++ `flatten()` output node-for-node |
| **M3 — authoring ops** | add/wrap/duplicate (shared vs copy)/re-parent/delete, transform gizmo writing the 136/137/138 triple, undo/redo | build a non-concentric solid from scratch (e.g. offset torus-link basket) using only UI ops; `.dx3` export re-imports identically |
| **M4 — schema-driven inspector** | §6 table generated + drift-checked against `sdf3d.h`; per-primitive fields, ranges, periodic-root warning | every primitive editable without knowing its packing; CI fails on header/schema drift |
| **M5 — XC-Messages export** | `.dx3` + JSON sidecar first; `Shape` extension round-trip once the proto lands (§7) | exported tree loads in a C++ consumer via generated bindings and flattens to the same flat program |

Phase 2 (post-v1, each its own §3-style spec): `REVOLVE`/`EXTRUDE`/`ELONGATE`/`ROUND`
stubs, bend/twist/repeat, texture-backend upload (§4.2), WebGPU compute evaluator.

---

## 9. Decisions taken in Rev 2

1. **Codes adopted:** `TRANSLATE 136 / ROTATE 137 / SCALE 138 / TRANSFORM 139`.
2. **Build tooling:** dependency-free ES modules + Python build scripts (no Vite/TS) —
   the lightest house precedent; shader assembly is a Python script either way.
3. **Schema adjusted additively:** `Messages::Shape` gained `params = 5` and
   `name = 6` in the vendored `xc-shape/xcmessages/spatial.proto`; round-trip verified
   for all seven shapes (`tests/shape_roundtrip.py`). Upstream push still pending.
4. **Node budget:** queried driver limit, floored at the 16 KiB minimum (204) —
   surfaced in the UI as `n / MAX_NODES`.
5. **Units on export:** record only (no rescaling of user data).

## 10. Status (Rev 2)

- **M0 done:** transforms in `common/`, stack evaluator in `shaders/fragment.glsl`
  (compiles/links as GLSL ES 3.00 via headless EGL check), `transform_test` + all
  C++ suites green.
- **M1/M2 core done:** WebGL2 renderer, document model, `.dx3` parse/write,
  tree/inspector/flat panels; 11 Node tests green including schema-drift checks.
- **Remaining:** M3 authoring polish (binary-op construction UI), M4 full
  schema-driven inspector for all primitives, upstream proto push.
