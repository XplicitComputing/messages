# xc-shape — implicit geometry authoring for Xplicit Computing

Programmable GPU implicit-shape renderer + WebGL2 authoring tool. An implicit shape is an
expression tree of SDF primitives and operators; it is assembled on the CPU, flattened in
post-order (children before parents, shared subtrees emitted once), uploaded as a single
std140 uniform block, and evaluated by `fragment.glsl` with one forward raymarch pass.
Transform operators (`translate` 136 / `rotate` 137 / `scale` 138 / `transform` 139) remap
position before descending, so the evaluator is an explicit-stack top-down walk rather than
a scalar forward pass. Scene files use the **`.dx3`** extension.

The expression tree can be built in code (the hard-coded demo shapes) **or** written in a simple
line-oriented text format (`.txt` / `.dx3`) that is interpreted at startup and hot-reloaded at
runtime with the `R` key.

## Project structure

```
gpu_implicit_renderer/
├── CMakeLists.txt                  # builds the CPU tests + (when deps present) the renderer
├── README.md
├── common/
│   ├── sdf_tree.hpp                # CPU expression tree -> FlatProgram + byte-exact std140 pack()
│   ├── sdf_text.hpp                # .txt/.dx3 scene-description interpreter (text -> SDFTree)
│   ├── sdf.hpp                     # SDF:: typedefs + op codes (mirror element_types.h / sdfops.h)
│   ├── element_types.h             # primitive kind codes (gold standard; embedded into the shader)
│   ├── sdfops.h                    # operator codes + ops (gold standard; embedded into the shader)
│   ├── sdf3d.h                     # sdf3d() primitive shapes (gold standard; embedded into the shader)
│   └── color.h                     # colorize() colormaps (embedded into the shader)
├── src/
│   └── gpu_implicit_render_test_3d.cpp   # GLFW/GLEW host: builds scene, uploads UBO, raymarches
├── shaders/
│   ├── fragment.glsl               # GPU evaluator (std140 NodeBlock; MAX_NODES injected at load)
│   └── vertex.glsl                 # passthrough vertex shader
├── shapes/                         # example .dx3 files (one per hard-coded demo shape)
│   ├── ball.dx3  basket.dx3  trivet.dx3
│   └── cheese.dx3  wiggly.dx3  morph.dx3
└── tests/
    ├── pack_test.cpp               # std140 layout + runtime node-limit regression
    ├── sdf_tree_selftest.cpp       # CPU tree/flatten vs. recursive reference, DAG + error paths
    └── sdf_text_test.cpp           # .txt/.dx3 interpreter: parses all 6 demos + error cases
```

## Dependencies

| target | needs |
|---|---|
| `pack_test`, `sdf_tree_selftest` | C++17 only (self-contained) |
| `sdf_text_test` | C++17 + GLM (header-only, via `common/sdf.hpp`) |
| `gpu_implicit_render_test_3d` | GLM (header-only), GLEW, GLFW, OpenGL |

Linux: `sudo apt install libglm-dev libglew-dev libglfw3-dev`.

## Build

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
ctest --test-dir build --output-on-failure   # runs the CPU tests (3 when GLM is present)
```

The renderer target auto-enables when GLM/GLEW/GLFW resolve (CMake config first, pkg-config
fallback) and prints a warning + skips itself otherwise, so the CPU tests always build.

## Run

`./build/gpu_implicit_render_test_3d` opens a 720x720 window (OpenGL 4.1 core).

Pass a `.txt` or `.dx3` scene-description file to render it instead of a hard-coded shape:

```sh
./build/gpu_implicit_render_test_3d shapes/basket.dx3 -isojet
```

Keys: **R** hot-reloads the shape file (edit it, press R - no restart); **ESC** quits. With no
file argument the hard-coded demo shapes are used as before (`ball`, `basket`, ...).

The bundle is **self-contained**: `vertex.glsl`, `fragment.glsl`, and the headers prepended into
the fragment shader (`element_types.h`, `sdfops.h`, `sdf3d.h`, `color.h`) are all included, and
CMake copies them next to the built binary. At runtime the host resolves them from the executable's
own directory (not the working directory), so you can launch it from anywhere - no files to add.

> **Note on op codes:** `common/sdf.hpp` declares the primitive/operator kind codes the CPU writes
> into the node UBO; they are kept numerically identical to `element_types.h` / `sdfops.h` (which the
> GPU switches on), and `tests/sdf_text_test.cpp` verifies that match. If you swap in xcompute's real
> `common/sdf.hpp`, keep its codes in sync with those headers - a mismatch makes `sdf3d()` fall through
> to 0 everywhere (NaN normal) and the screen goes black.

## Scene description files (`.txt` / `.dx3`)

A scene file describes the implicit expression tree in a simple, line-oriented **prefix**
notation that is easy for both humans and machines to write and generate. Each non-blank line
is either a named binding or a bare expression:

```
# comment lines start with '#' (or '//')
name = <expr>      # bind an intermediate sub-expression to a name (may be reused)
<expr>             # a bare expression; the last one is the root if there is no 'root' binding
```

An `<expr>` is `HEAD arg...`:
- **HEAD** is a primitive or operator keyword.
- **leading numbers** are scalar parameters (radius, thickness, mix weight, ...).
- **remaining args** are child sub-expressions: a bound name, or a `( expr )` group.

The root is the value of a `root = ...` binding if present, otherwise the last expression. Names
must be defined before they are used and may not shadow a keyword. A shared name is a DAG node:
its subtree is emitted once in the flat program.

**Primitives** (parameters only) — codes mirror `element_types.h`, shapes from `sdf3d.h`:
`plane`, `tri`, `quad`, `cuboid`, `cuboid_rounded`, `cuboid_frame`, `octahedron`, `rhombus`,
`sphere`, `sphere_cut`, `sphere_cut_hollow`, `death_star`, `vesica_segment`, `ellipsoid`,
`cylinder`, `cylinder_infinite`, `cylinder_rounded`, `vertical_capsule`, `capsule`, `cone`,
`cone_capped`, `cone_round`, `solid_angle`, `torus`, `torus_capped`, `torus_link`, `gyroid`,
`neovius`, `lidinoid`, `schwarz_primitive`, `schwarz_diamond`, `fischer_koch`, `fischer`, `split_p`.

**Unary ops** (optional k, one child) — from `sdfops.h`: `invert`, `shell`, `thicken`, `thin`.

**Binary ops** (optional k, two children) — from `sdfops.h`: `union`, `smooth_union`, `subtract`,
`smooth_subtract`, `difference`, `smooth_difference`, `intersect`, `smooth_intersect`, `xor`, `mix`.

Every keyword's op code is verified to match `element_types.h` / `sdfops.h` exactly: the CPU writes
these numbers into the node UBO and the GPU's `sdf3d()` / `unary_operator()` / `binary_operator()`
switch on the same values. A mismatch makes the SDF fall through to 0 everywhere (NaN normal) — a
black screen — so `common/sdf.hpp` must stay numerically identical to those headers.

Example (`shapes/basket.dx3`):

```
bowl   = sphere_cut_hollow 0.4 -0.05 0.02
web    = gyroid 0.01
rim    = torus 0.4 0.03 0.02
root   = smooth_union 0.02 (intersect bowl web) rim
```

The six files in `shapes/` reproduce the six hard-coded demo shapes exactly (same node counts).

## Tests

- `pack_test` - asserts the packed block is byte-exact std140 (`80 * MAX_NODES` bytes, 16-byte
  vec3 stride, zero padding) and that the runtime node limit is honored at assembly time.
- `sdf_tree_selftest` - flattens several demo shapes and checks the flat program against a
  recursive reference evaluator (worst-case |diff| = 0), plus DAG de-duplication and error paths.
- `sdf_text_test` - interprets `.txt`/`.dx3` text into expression trees; asserts all six demo
  shapes reproduce their exact node counts, that named bindings resolve/reuse (DAG), and that bad
  input (unknown symbols, missing children, trailing tokens, reserved names, no root, over-budget)
  is rejected with a clear error.

## Changes in this snapshot

- **Text-format scene descriptions** - new `common/sdf_text.hpp` interprets a `.txt`/`.dx3` file
  (line-oriented prefix notation with named intermediate bindings) into an `SDFTree`; the host now
  loads one at startup (a `.txt`/`.dx3` argument overrides the hard-coded shape, which is kept as
  the fallback) and hot-reloads it at runtime with the **R** key. Six example files in `shapes/`
  reproduce every hard-coded demo shape. New `tests/sdf_text_test.cpp` covers parsing + errors.
- `common/sdf_tree.hpp` - node capacity is now a **runtime** value (`maxNodes()`/`setMaxNodes()`,
  default 204 = the guaranteed-min GL 4.1 uniform-block size / 80 bytes per node), set at startup
  from the driver's `GL_MAX_UNIFORM_BLOCK_SIZE`; `FlatProgram::pack(maxNodes)` emits the full block.
- `src/gpu_implicit_render_test_3d.cpp` - queries/clamps/injects `MAX_NODES` into the shader and
  creates/uploads the UBO; defines the target context version (`GL_MAJOR`/`GL_MINOR` = 4.1) that
  was previously referenced but never defined.
- `tests/sdf_tree_selftest.cpp` - updated to the runtime node-limit API.

## xc-shape web app (`web/`)

Dependency-free ES modules: document model, `.dx3` parse/write, byte-exact std140 pack,
WebGL2 renderer (UBO), and a tree/inspector/flat-program UI. Build + run:

```sh
python3 tools/assemble_shaders.py   # GLSL ES 3.00 from the gold headers
python3 tools/sync_web_assets.py    # shapes/*.dx3 -> web/shapes/
python3 tools/serve_web.py          # no-store static server (do NOT use plain
                                    # http.server: it lets browsers cache stale JS)
node --test web/tests/*.test.mjs    # pack, .dx3 round-trip, evaluator, schema drift
```

Verify the shader headlessly (surfaceless EGL):
`g++ -std=c++17 tools/egl_shader_check.cpp -o egl_shader_check -lEGL -ldl`, then
`./egl_shader_check web/generated/vertex.glsl web/generated/fragment.glsl`.

## XC-Messages (`xcmessages/`)

Vendored `spatial.proto` with an additive `Messages::Shape` extension
(`params = 5`, `name = 6`; `value` carries scalar `k`). Round-trip proof:
`python3 tests/shape_roundtrip.py` (all seven shapes, byte-stable flat programs).
