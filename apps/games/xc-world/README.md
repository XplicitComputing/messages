# xc-world

Planet (world) generator, renderer and editor built on **XC-Messages implicit shapes**:
`spatial.proto`'s `Topology.implicit_shape` carries a tree of `Messages::Shape` nodes whose
`opcode` selects an SDF primitive (`common/element_types.h`, values < 128) or an implicit
operator (`common/sdfops.h`, the reserved 128..999 band). Worlds are spheres with
superposed features at three scales -- continents (large), mountain ranges (medium),
craters / canyons / boulders (small) -- combined only with smooth unions and hard cuts.

The emitted assets (`*.xcg`, `*.xcs`, `*.xco`) are plain XC-Messages interchange files:
any xcompute-compatible consumer can read them, and the WebGL2 ray marcher in `web/`
evaluates exactly the same tree that the Python reference evaluates.

```
schema/            vendored vector/spatial/concept/meta.proto + README/LICENSE (license terms)
bindings/python/   protoc 3.20.3 gencode for those protos
xcw_bindings.py    binding locator (app-local first, sibling xc-messages checkout fallback)
xcw_sdf.py         FP64 reference evaluator -- literal port of sdfops.h / sdf3d.h
xcw_gen.py         deterministic seeded generator -> Messages::Topology
xcw_assets.py      package I/O: .xcg / .xco / .xcs, units parser, validation gate
xcw_render.py      CPU sphere-tracing preview renderer (numpy + PIL)
xc-world.py        CLI entry point
tests/             formula pins, asset discipline, py<->js parity, codec round-trip
web/               viewer + editor: shader.js, xcw_view.js, xcw_sdf.js, xcw_gen.js,
                   xcw_proto.js (hand-rolled wire codec), index.html, editor.html
data/worlds/       generated example packages + preview PNGs
```

## Quick start

```sh
python3 xc-world.py generate --seed terra-nova --out data/worlds/terra-nova
python3 xc-world.py validate   data/worlds/terra-nova          # exit 0 clean / 3 warn / 1 err
python3 xc-world.py info       data/worlds/terra-nova
python3 xc-world.py render-preview data/worlds/terra-nova --auto-aim --out preview.png
python3 xc-world.py serve-web                                # http://localhost:8471/web/
bash tests/run_tests.sh                                      # full suite, exit 0 = all pass
```

`web/index.html` (viewer) and `web/editor.html` (editor) are dependency-free classic-script
pages: open them straight from `file://`, or serve with `serve-web`. The repo's generated JS
bindings are CommonJS and cannot load from `file://` without bundling, so the browser side
carries a small hand-rolled protobuf wire codec (`web/xcw_proto.js`) covering exactly the
messages worlds use; it is parity-tested against google.protobuf in every suite run.

## Asset layout (xcompute-server package convention)

```
<Name>.xcs                          concept.proto System, JSON only (house rule)
_geometry_data/0/<Name>.xcg         spatial.proto Topology + implicit_shape tree
_geometry_data/0/SurfaceRadius.xco  vector.proto Vector64 radial heightfield proxy [N x 1]
_geometry_data/0/Biome.xco          vector.proto Vector64 weights [water, vegetation, ice] [N x 3]
```

* `.xcg` is always protobuf binary; JSON exists for System (`.xcs`) only.
* Every `Vector64` we write carries `size_hint = [n, components]` -- the FP32/FP64
  discriminator that server output omits and that silently corrupts consumers when absent
  (HANDOFF Issue B). Readers raise loudly on shape or unit mismatches; there is no fallback path.
* Units: brackets are a dimension wrapper (`[m]` == `m`, `[ ]`/`""` dimensionless -- HANDOFF
  Issue A). Writers emit bare SI (`m`, `m s^-2`) or empty for dimensionless; the single parser
  in `xcw_assets.parse_units` accepts both notations and rejects garbage.
* Geometry is stored in metres (length_units enum 0) with an Earth-like default radius;
  renderers normalise by the sea radius for fp32 shader precision -- a presentation concern only.

## Shape-tree conventions (the xc-world binding between Messages::Shape and common/sdf.h)

| Shape field | meaning |
|---|---|
| `opcode` | primitive (<128, element_types.h) or implicit operator (128..999, sdfops.h) |
| `value` | primary scalar: sphere radius / tube radius; operator k, thickness or mix h |
| `element_index` | index of a NODE1 in `Topology.nodes`; centre = `element_centers[3i:3i+2]` |
| `dependencies` | operands in documented order (see asymmetry note below) |

Auxiliary parameters for multi-parameter primitives live in an optional `Vector64`
named **ShapeParams** inside `Topology.data` (Record64), components=8, one row per
element_index (zero-padded where unused):

| primitive | value | params[0..7] |
|---|---|---|
| SPHERE2 (60) | radius | -- |
| ELLIPSOID3 (70) | -- | radii rx,ry,rz |
| CAPSULE4 (65) | r | endpoint b (a = node centre) |
| TORUS3 (95) | tube radius | axis xyz (unit), major radius |
| CUBOID2 (50) | -- | half extents |
| PLANE3 (28) | h offset | normal (normalised on use) |

Operator arity: NO_OP/INVERT/SHELL/THICKEN/THIN unary; UNION, SMOOTH_UNION, SUBTRACT,
SMOOTH_SUBTRACT, DIFFERENCE, SMOOTH_DIFFERENCE, INTERSECT, SMOOTH_INTERSECT, XOR, MIX binary.

## Known sdfops.h quirks (filed as schema feedback)

Measured on a dense (a,b) grid and pinned by `tests/test_sdf_formulas.py`:

1. **`mix(v1,v2,h) = h*v1 + (1-h)*v2`** -- reversed relative to GLSL/IQ `mix`. Every smooth
   operator inherits it; naive ports silently compute the mirror image.
2. **SUBTRACT and DIFFERENCE are mirrors**: `SUBTRACT(a,b) = max(-a,b)` is "b minus a"
   (first operand cuts), while `DIFFERENCE(a,b) = max(a,-b)` is "a minus b" (second cuts).
3. **SMOOTH_UNION** is the standard soft-min with k = blend width, and swells outward by up
   to `k*ln2`. All generator blend radii are fractions of intended relief for this reason.
4. **SMOOTH_DIFFERENCE / SMOOTH_INTERSECT take inverse-k**: they converge to hard operators
   only as k -> inf (and SMOOTH_INTERSECT converges to *union*, contradicting its name).
5. **SMOOTH_SUBTRACT never converges** to any hard operator; its `h(1-h)/k` blend term
   diverges as k -> 0 (floor +25 at the clamped minimum). The generator avoids it entirely.

Recommendation upstream: restate the smooth-binary family in IQ's canonical form
(`clamp(0.5 - 0.5*(d2+d1)/k, 0, 1)` with `h*(1-h)*k*0.25`), or document the inverse-k and
selection semantics explicitly; until then consumers must port the formulas literally.

## Rendering architecture

* **WebGL2 sphere tracer** (`web/shader.js`): one fragment shader evaluates the whole tree
  from two RGBA32F data textures -- row `i*4+0 = (opcode, value, dep0, dep1)`, rows
  `i*4+1..3` carry centre + params -- so the editor edits any node live with zero recompiles.
  Coordinates are pre-scaled by sea radius on upload (sea level == 1.0 exactly).
* Water is an analytic ray-sphere intersection at sea level, not part of the marched tree:
  base terrain sphere and water sphere coincide at sea level, and marching two coincident
  surfaces stalls the tracer into speckle. Material classification is radial (`|p_hit| - R`
  within tolerance => water), which is invariant to grazing-angle stall gaps.
* **FP32 in-shader vs FP64 server truth**: evaluation parity is pinned in fp64 by
  `tests/parity_test.mjs` (python reference vs JS mirror, ~1e-9 relative); shader drift
  beyond ~1e-5 relative is acceptable for preview. Games needing exact geometry should march
  the `.xcg` tree on CPU/GPU-fp64.
* **CPU preview** (`xcw_render.py`) walks the same flattened program in fp64 -- it is the
  offline proof that written assets evaluate and shade correctly without a GPU.

## Determinism & parity policy (house rules honoured)

* Same seed + params => byte-identical `.xcg`/`.xco`/`.xcs`; no wall-clock values anywhere.
* `web/xcw_gen.js` mirrors `xcw_gen.py` statement-for-statement (sfc32 PRNG over exact uint32
  arithmetic; placement decisions use only PRNG draws and closed-form geometry, never
  evaluated-field feedback), so browser-generated worlds match Python output structurally.
* Three evaluators (python fp64, JS fp64, GLSL fp32) share one formula source of truth;
  the suite fails loudly if any drifts. Two real bugs were caught this way during development:
  a missing `axis=-1` in numpy's torus norm (batch-dependent Frobenius collapse) and a
  missing nesting level for `GridControl.bounds` in the JS wire writer.
* Exit codes: **0** Complete, **3** Warning, anything else Error; piped runs preserve status.

## Limitations / future work

* Shader program capacity is 512 nodes (texture height); the editor warns beyond that.
* Editor deletes primitive leaves only (operators stay as structure); base sphere protected.
* `.xcs` import in the editor is not implemented (export yes); geometry round-trips via `.xcg`.
* `SurfaceRadius.xco` uses radial bisection -- valid for star-shaped worlds; overhangs would
  need full-tree marching or a volume field instead.
* ShapeParams rows are indexed by element_index and zero-padded; a leaf-ordinal packing is
  the obvious optimisation once real packages exercise it.
