# xc-xfer -- CAE Data Interchange over XC-Messages

`xc-xfer` is a terminal utility (XCOMPUTE IEE taxonomy) that moves **meshes and
nodal fields** between the open XC-Messages schema (`*.xcg` Topology, `*.xco`
Vector64) and the open CAE formats:

| format | extension | role in the wild |
|---|---|---|
| VTK XML Unstructured Grid | `.vtu` | ParaView / VTK ecosystem lingua franca |
| VTK legacy ASCII | `.vtk` | classic text interchange, easy to diff |
| Gmsh | `.msh` (2.2 / 4.x) | de-facto open meshing format |

**Scope discipline:** no physics is solved here. xcompute-server owns the
primary computational role (FEM/CFD solvers); `xc-xfer` is the *interchange
layer* -- it lets ParaView, Gmsh, FEniCS, SU2 and friends bring data **into**
XCOMPUTE workflows through the generated libxcmessages bindings, and take
results **back out**. It pairs with `xc-fieldlab` (post-processing): import a
`.vtu`, then run fieldlab operators on the imported `.xco` fields.

## Setup

```bash
# from the messages repository root (or this directory if self-contained)
cd bindings/python && python build.py && cd ../..   # generates *_pb2 modules
python xc-xfer.py --version
```

Requires Python 3.10+, `protobuf`, and `numpy`. The schema files live in
`schema/` (copied from the repository root; README.md + LICENSE travel with
them per the XC-Messages license terms).

## Usage

```bash
# format-agnostic summary (auto-detects .vtu/.vtk/.msh/.xcg)
python xc-xfer.py info data/ref.vtu
python xc-xfer.py info data/ref.xcg data/T.xco data/v.xco

# export: Topology (+ nodal fields) -> open format
python xc-xfer.py to-vtu data/ref.xcg data/T.xco data/v.xco -o out.vtu
python xc-xfer.py to-vtk data/ref.xcg data/T.xco data/v.xco -o out.vtk
python xc-xfer.py to-msh data/ref.xcg data/T.xco data/v.xco -o out.msh

# import: open format -> Topology + one Vector64 per nodal array
python xc-xfer.py from-vtu in.vtu -o in.xcg --fields-dir fields/
python xc-xfer.py from-msh mesh.msh -o mesh.xcg --fields-dir fields/

# verification pipeline (round-trips, cross-format agreement, schema validity)
python xc-xfer.py demo test_runs/demo_out
```

## Mapping conventions

**Element types** (the interchange set):

| XC code | name | VTK type id | Gmsh t-code |
|---|---|---|---|
| 1  | NODE1  | 10 (VTK_VERTEX)    | 0 (point)   |
| 2  | LINE2  | 3  (VTK_LINE)      | 1 (line)    |
| 20 | TRI3   | 5  (VTK_TRIANGLE)  | 2 (triangle)|
| 24 | QUAD4  | 8  (VTK_QUAD)      | 3 (quad)    |
| 30 | TET4   | 9  (VTK_TETRA)     | 8 (tetra)   |
| 45 | HEX8   | 13 (VTK_HEXAHEDRON)| 9 (hexa)    |

Out-of-set types raise `ElementMapError` with the offending id -- no silent
loss.

**Region ids.** XC `cells.element_ids` map to:
- VTU/VTK: a cell-data array named `RegionId` (`--region-array NAME` on export);
  absent on import -> all zeros.
- Gmsh: physical groups, with the group **tag** used as the region id (1:1).
  An element in several groups takes its first; `$PhysicalNames` entries are
  named `Region<id>`.

**Nodal fields.** Each `Vector64` becomes one point-data array (VTU/VTK) or
one `$NodeData` block (Gmsh, which bumps the file to 4.1 when fields are
present; plain topology stays 2.2 for maximum compatibility). Values use the
XC per-node interleaved layout (`[n0c0 n0c1 ... n1c0 ...]`), matching VTK's
row-major `NumberOfComponents` ordering and Gmsh's per-node value rows.

**Units.** The open formats carry no unit metadata, so import assumes SI
meters (the fieldlab default policy) and export writes coordinates verbatim --
local units travel opaquely through the interchange. Field `units` strings are
preserved on the native `.xco` path; format files simply do not encode them.

**Gmsh node ids** are 1-based in the file, 0-based in XC; the converter
converts and validates both directions.

## Verification

`tests/run_tests.sh` runs the whole suite (no external test framework):

```bash
bash tests/run_tests.sh        # -> "ALL TESTS PASSED"
```

Layers of evidence, weakest to strongest:

1. **Unit tests** -- element-type mapping bijections, stride parsing,
   field reshaping, error paths (unknown types, bad versions, out-of-range
   node indices, missing files).
2. **Round trips** -- the reference mesh (built *in memory*, independent of
   any reader/writer code) is written to each format and read back; nodes,
   cell types, region ids, connectivity and field values must be bit-exact.
3. **Cross-format agreement** -- the same data through VTU, VTK and MSH must
   yield identical XC content (catches a pair of formats agreeing with each
   other while both being wrong).
4. **Golden files** -- small `.vtk`/`.msh`/`.vtu` files *hand-written in the
   test source*, never produced by our own writers, so a reader bug cannot be
   masked by a matching writer bug.
5. **fieldlab integration** -- data imported through VTU is fed to
   `xc-fieldlab.py gradient` / `divcurl`; the pipeline must run cleanly on
   interchange output (T = 300 + 10x K, v = (x,y,z) m/s are analytic).

Captured runs live in `test_runs/` (`full_run.log`, `demo_out/`, `cycle/`).

## Package layout

```
xc-xfer/
├── README.md               this file
├── xc-xfer.py              CLI entry point (info / to-* / from-* / demo)
├── make_sample_data.py     in-memory reference mesh + native .xcg/.xco writer
├── xctxfer/
│   ├── __init__.py         public API re-exports
│   ├── core.py             element-type maps, Topology/Vector64 helpers,
│   │                       .xcg/.xco file I/O, MeshSummary
│   ├── vtu.py              VTK XML reader/writer (multi-piece, ASCII)
│   ├── vtk.py              VTK legacy ASCII reader/writer
│   ├── msh.py              Gmsh 2.2/4.x reader/writer ($NodeData aware)
│   └── report.py           JSON provenance reports (fieldlab convention)
├── tests/
│   ├── test_xfer.py        unit + round-trip + golden-file + integration tests
│   └── run_tests.sh        harness
├── schema/                 vector/spatial/concept/meta .proto (+ README/LICENSE)
├── bindings/python/        generated libxcmessages Python bindings
├── data/                   reference mesh in all four representations
└── test_runs/              captured verification runs
```

## Design notes

- **The schema is the interchange representation.** Converters read into and
  write out of `spatial_pb2.Topology` + `vector_pb2.Vector64` directly; there
  is no private intermediate mesh class to keep in sync.
- **Strict on what matters, lenient where it counts.** Unknown element types,
  bad versions and out-of-range indices are hard errors; extra sections in
  foreign files (VTK `FIELD`, Gmsh `$Entities`) are consumed or skipped with
  the file still loading.
- **Names reflect intent.** `read_vtu`/`write_vtu` per format, `topo_nodes` /
  `topo_elements` / `field_values` for schema-side views, `XferError` for all
  user-facing failures.

## Roadmap (deliberately out of scope for v0.1)

- binary VTU payloads (base64) and VTK `BINARY` mode
- Nastran `.bdf` / Abaqus `.inp` import (grid + CQUAD4/CTETRA/CHEXA8)
- cell-centered data arrays (XC Vector64 is nodal in the fieldlab convention)
- multiple physical groups per element (first-wins today)
- second-order elements (VTK 29/10/9 ...; Gmsh t-codes 15/9/10 ...)
