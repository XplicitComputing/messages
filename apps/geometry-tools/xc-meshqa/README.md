# xc-meshqa — mesh quality assurance over XC-Messages

**xc-meshqa** is a terminal utility that audits `Topology` meshes (`*.xcg`) in
the open [XC-Messages](https://xplicitcomputing.com/docs/tutor/xcmessages.html)
schema. It checks **topology integrity** (orphan nodes, disconnected
cells, non-manifold edges, out-of-range indices) and computes **per-element
geometric quality metrics** (Jacobian ratio, skewness, warping, aspect ratio,
taper, corner angles), then evaluates them against overridable, industry-
standard criteria.

It solves no physics. It is the *pre-solve gate* of the XCOMPUTE toolchain:

```
CAD / mesher ──▶ xc-xfer (interchange) ──▶ xc-meshqa (this gate) ──▶ xcompute-server (solve) ──▶ xc-fieldlab (post)
```

## Positioning in the ecosystem

- **Orthogonal to solvers.** No FEM/CFD numerics — geometry and topology only.
  A mesh that fails this gate will produce garbage or hang a solver; catching
  it here is nearly free compared to debugging a failed run.
- **Complements xc-xfer.** Interchange moves data between formats; xc-meshqa
  verifies what arrived, in the native XC-Messages representation.
- **Pairs with xc-fieldlab** on the far side of the run: fieldlab reads
  results, meshqa writes nothing but reports (console, CSV, JSON).
- **Schema-first.** The package consumes only the proto schema and its
  generated Python bindings — no C++ build, no server dependency.

## Requirements

- Python 3.10+ (developed and tested on 3.13)
- NumPy
- XC-Messages proto bindings — pre-generated under `bindings/python/`.
  Regenerate with `python bindings/build.py` if the schema changes.

## Quick start

Generate the reference mesh set (or point the commands at your own `*.xcg`):

```bash
python make_sample_data.py        # writes data/*.xcg
```

```bash
# mesh census: counts, element types, bounds (SI), length units
python xc-meshqa.py info data/grid_hex.xcg --length-units m

# full audit: topology + quality metrics + criteria evaluation
python xc-meshqa.py check data/shear_hex.xcg --length-units mm \
    --jacobian 0.5 --skew 0.5 --warp-deg 15 \
    --csv report.csv --report report.json

# self-test: builds sample meshes of known quality, runs the pipeline,
# verifies exact metric values, prints PASS/FAIL for every check
python xc-meshqa.py demo
```

`--length-units` accepts a name (`m cm mm um km in ft yd mi`) or the schema
enum value 0–8. Exit codes mirror the platform `Status` semantics:

| exit | status   | meaning |
|------|----------|---------|
| 0    | Complete | mesh is clean and all criteria pass |
| 3    | Warning  | criteria violations or soft topology issues (orphans, disconnected cells) |
| 1    | Error    | hard defects: non-manifold edges, out-of-range indices, degenerate input |

## What it checks

### Topology audit

| check              | severity | meaning                                              |
|--------------------|----------|------------------------------------------------------|
| orphan nodes       | Warning  | node indices not referenced by any cell/face/edge    |
| disconnected cells | Warning  | cells sharing no node with the largest component     |
| non-manifold edges | Error    | an edge shared by >2 cells (3D) or >1 face (2D)      |
| out-of-range index | Error    | a cell references a node index ≥ n_nodes             |

### Geometric quality metrics

Computed per element; the report carries min/max/mean over the mesh.
Supported linear types: `TRI3`, `QUAD4`, `TET4`, `HEX8` (plus `PYRAMID5`,
`PRISM6` for Jacobian-based measures).

| metric         | unit | ideal | definition |
|----------------|------|-------|------------|
| `jacobian_ratio` | –   | 1     | min\|J\|/max\|J\| over corner Jacobians; < 0 ⇒ folded element (flagged as a defect) |
| `skewness`       | –   | 0     | ANSYS equiangle skewness: max_i \|θ_i − θ_ideal\| / (180° − θ_ideal), θ_ideal = 60° (tri/tet faces) or 90° (quad/hex faces) |
| `warp_deg`       | deg | 0     | maximum deviation of a quad face from planarity (worst face per cell) |
| `aspect_ratio`   | –   | 1     | longest true edge / shortest true edge |
| `taper`          | –   | 0     | opposite-edge length imbalance, quads/hexes only |
| `min_angle`      | deg | 60    | smallest corner angle (sliver gate) |
| `max_angle`      | deg | 90    | largest corner angle |
| `length`/`area`/`volume` | m, m², m³ | – | SI measures; also the census sanity check |

### Criteria (defaults — every limit is overridable on the CLI)

| metric         | default limit | source of the band |
|----------------|---------------|--------------------|
| `jacobian_ratio` | ≥ 0.5        | gates strongly tapered/bent cells; folded cells are already hard defects |
| `skewness`       | ≤ 0.5        | ANSYS “good” boundary (0.25 = excellent) |
| `warp_deg`       | ≤ 15         | common meshing-brief limit (Altair: 5 acceptable) |
| `aspect_ratio`   | ≤ 5          | common brief limit for quads/tris |
| `min_angle`      | ≥ 20°        | sliver gate (briefs: 20–30° for tris) |
| `max_angle`      | ≤ 135°       | standard upper corner-angle bound |

A metric an element does not carry (e.g. `taper` for `TET4`) is simply not
evaluated for it. Limits are compared with a 1e-9 boundary tolerance so
floating-point noise at the limit cannot fail a gate.

## Spatial–physical consistency

Node coordinates stay in the file’s **local length units** (the user-defined
geometric unit); every derived quantity — areas, volumes, Jacobians — is
computed in **SI**. The length unit is resolved in this order:

1. `--length-units` on the command line (source: `argument`),
2. the mesh’s own control block, if it declares one (`mesh_control` / `grid_control`),
3. otherwise **meters are assumed** (source: `default_SI`) — and the report
   says so explicitly.

The enum default is `0` = **meters** (common/space.hpp), so proto3’s zero
value reads as SI: a control block that leaves `length_units` unset means
meters, with no mm/unset ambiguity. Step 3 remains a deliberate policy for
files that carry no control block at all — xc-meshqa assumes SI and flags
the assumption in every report so a mis-declared mesh is caught at review
time instead of inside a solver. Files written under the old enum (`0` = mm)
must be re-stamped or passed `--length-units` explicitly.

## Package layout

```
meshqa/
├── xc-meshqa.py            # CLI entry point (check / info / demo)
├── xcmeshqa/
│   ├── mesh.py             # *.xcg loading, element-type tables, unit resolution
│   ├── topology.py         # connectivity audit (orphans, components, non-manifold)
│   ├── quality.py          # per-element geometric metrics (SI)
│   ├── criteria.py         # pass/fail evaluation against limits
│   ├── report.py           # console / CSV / JSON rendering, status mapping
│   └── samples.py          # analytic sample meshes of known quality
├── schema/                 # XC-Messages proto files (open schema, vendored)
├── bindings/
│   ├── build.py            # regenerates the Python bindings from schema/
│   └── python/             # generated *_pb2.py modules
├── make_sample_data.py     # writes the demo meshes to test_runs/demo_out/data/
├── demo.py                 # end-to-end verification (43 checks)
└── tests/
    ├── test_meshqa.py      # unit tests (25)
    └── run_tests.sh        # runs everything, logs to test_runs/
```

## Tests

```bash
cd meshqa && bash tests/run_tests.sh
```

- **`tests/test_meshqa.py`** — 25 unit tests: metric values against analytic
  expectations (unit cube ⇒ J ratio 1, skew 0; hand-computed sliver angles),
  topology audit on hand-built defects, criteria boundary behavior.
- **`demo.py`** — 43 end-to-end checks over 11 sample meshes of known
  quality: exact metric values, defect detection (non-manifold edge, bad
  index, disconnected cell), unit handling (`mm` explicit vs. SI assumed),
  and CLI smoke tests.

Logs land in `test_runs/` with a timestamp; the demo also writes its sample
meshes and per-run artifacts under `test_runs/demo_out/` for inspection.

## Sample data

`make_sample_data.py` generates the meshes used by the demo — each one is
constructed analytically so every metric has a known value:

| mesh             | purpose                                   |
|------------------|-------------------------------------------|
| `unit_hex.xcg`   | perfect cube: all metrics at ideal        |
| `grid_hex.xcg`   | 2×2×2 hex grid: clean, connected          |
| `shear_hex.xcg`  | sheared box: reduced J ratio, skew > 0    |
| `warp_hex.xcg`   | twisted top face: nonzero warp            |
| `taper_hex.xcg`  | tapered cell: taper + aspect violations   |
| `inverted_hex.xcg`| folded element: negative Jacobian (Error) |
| `sliver_tet.xcg` | needle tetrahedron: min-angle violation   |
| `taper_quad.xcg` | 2D quad with strong taper                 |
| `nonmanifold.xcg`| three cells sharing one edge (Error)      |
| `disconnected.xcg`| two unconnected components (Warning)      |
| `bad_indices.xcg`| cell references a nonexistent node (Error)|

## License

The XC-Messages schema is free and open; see `schema/LICENSE`. This package
is provided for review and possible inclusion in the XC-Messages repository.
