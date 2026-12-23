# Sibling apps under the xc-xfer umbrella

`xc-xfer` is no longer one program with more verbs bolted on. It is an **umbrella**: a
shared kernel plus thin, independently testable format adapters that live beside it.

```
xc-xfer/
  xctxfer/core.py       schema views, element-type tables        (upstream)
  xctxfer/surface.py    cells -> boundary faces -> triangles      (kernel, new)
  xctxfer/ledger.py     fidelity accounting, xc-ledger envelope   (kernel, new)
  xc-stl/               STL: ASCII + binary, welding, QA          (sibling)
  xc-obj/               OBJ: polygons, groups -> regions, LINE2   (sibling)
  xc-tabular/           CSV field tables <-> Vector64              (sibling)
  xc-dxf/               DXF entities -> LINE2 wireframe            (sibling)
  xc-ply/               PLY vertices/faces + vertex properties     (sibling)
  xc-mat/               MATLAB MAT v5 numeric arrays               (sibling)
```

## The rule that keeps this from rotting

Anything two adapters would both need goes in the kernel. `surface.py` owns boundary
extraction and mesh invariants; `ledger.py` owns fidelity accounting. A sibling app is
allowed to know about *its format* and nothing else -- which is why adding a format does
not risk changing how another one reads a mesh.

Each sibling bootstraps `sys.path` to the umbrella, so it runs from anywhere while still
sharing one copy of the kernel and one set of generated bindings.

## Fidelity vocabulary (shared by every sibling)

| kind | meaning | warns? |
|---|---|---|
| `preserved` | read from source, written back unchanged | no |
| `inferred` | derived here because the source could not express it | **yes** |
| `dropped` | present in source, unrepresentable in target | **yes** |
| `absent` | the source format never defined it (STL has no regions) | no |

Exit status: `0` Complete, `3` Warning, else Error. Warning fires only on inference or
loss -- if every conversion warned about something unavoidable, the code would stop
meaning anything and engineers would learn to ignore it.

## Proposed extensions

Named for what they move, not for how they are spelled on disk.

| app | moves | why it earns its place | status |
|---|---|---|---|
| **xc-obj** | OBJ/MTL: polygons, `g`/`o` -> regions, `l` -> LINE2 | only path that preserves region identity through CAD | done |
| **xc-tabular** | CSV field tables <-> Vector64: interleaving, size_hint, association | the client's own export format; resolves three undocumented conventions by measurement | done |
| **xc-dxf** | DXF LINE/LWPOLYLINE/CIRCLE/ARC <-> LINE2 wireframe at a chord tolerance | 2D engineering geometry; discretisation derived from sagitta, not guessed | done |
| **xc-ply** | PLY (ascii + binary LE/BE): vertices, faces, vertex normals/colours | point clouds and scanned geometry; the header declares its own layout | done |
| **xc-mat** | MATLAB MAT v5 numeric arrays <-> numpy | results reach MATLAB and back; verified against scipy.io as an oracle | done |
| **xc-nastran** | Nastran bulk deck (GRID/CBEAM/PSHELL/CONM2) <-> Topology | the structural FEA interchange; already on xc-xfer's own roadmap | proposed |
| **xc-sdf** | CSG scene <-> `Topology.implicit_shape` | procedural geometry, orthogonal to meshes; specced by `sdfops.h` + `element_types.h` | proposed |

Two things are deliberately *not* siblings:

* **binary/base64 VTU and legacy VTK BINARY payloads** -- that repairs existing readers
  in `xctxfer/vtu.py` and `vtk.py`, so it belongs in the kernel, not in a new app.
* **quadratic element support** (TET10=31, HEX20=46, HEX27=47, PRISM15/18=41/42 ...) --
  that extends `core.py`'s interchange set for every adapter at once.

## Known upstream defect

`make_sample_data.py` builds its four TET4 cap cells as `[apex, center, base_m,
base_m+1]`, whose determinant is negative: all four are inverted. The reference mesh
therefore measures `+2/3 m^3` (box `+1`, pyramid `-1/3`) instead of the intended `4/3`.
`xc-stl check` detects it and a test asserts the detection. Recommend fixing the
generator's tet winding upstream.


## The three conventions xc-tabular exists to protect

From the XC-Messages field-conventions handoff, each addressed by measurement rather
than convention:

1. **Interleaving.** `Vector64` stores components per node (`[c0_n0, c1_n0, ...]`); a CSV
   table stores one row per node with a column per component. Transposing this leaves
   scalar fields untouched and silently reinterprets every vector -- so the tests build
   fields whose component *k* of node *i* is `100*i + k`, making any transposition visible.
2. **`size_hint`.** Server output frequently leaves it empty, yet `[n, components]` is the
   only reliable FP32/FP64 discriminator. xc-tabular always writes it.
3. **Association.** Nothing states whether values are node-indexed, element-indexed or a
   summary; directory placement does not imply it and an `Element|` prefix does not either.
   Length is the only evidence, so `classify` counts how many associations that length is
   *consistent with* and reports ambiguity instead of choosing. A 20-bin quality histogram
   over a mesh with neither count comes back `ambiguous`, never silently labelled summary.

Grouping columns into vectors is **never inferred**: `v_x, v_y, v_z` looks like one vector
and may not be, so a `# field` directive is required and its absence is disclosed.


## Two rules this grew out of

**Verify against an authority, never against yourself.** Every mapping bug found in this repo's
interchange code round-tripped perfectly, because writer and reader shared the same wrong table.
The fixes were only discoverable by comparing against something external: `vtkCellType.h`,
xcompute-server's `export_msh.cpp` / `export_vtk.cpp` / `element.cpp`, or -- for MAT files --
`scipy.io`, an independent implementation that reads what MATLAB writes. xc-mat uses scipy as a
*test oracle only*; the app itself stays pure stdlib + numpy.

**One fact, one place.** Three separate bugs came from storing one fact in several: `_GMSH_NODE_COUNTS`
and `msh.py::_dim_of` each kept private copies of tables that `core.py` also held, so fixing one left
the others stale. Element-type facts now live only in `core.py` (`XC_NODE_COUNTS`, `XC_DIMENSIONS`,
`VTK_TYPE_IDS`, `GMSH_TCODES`) and face topology only in `surface.py::FACE_TABLE`, each pinned by
`tests/test_element_type_tables.py`.

## What is deliberately not here

Structs, cell arrays and function handles are recognised but not decoded by xc-mat -- a struct's field
names live in a subarray whose interpretation depends on details this app will not invent. MAT v7.3 is
HDF5 and needs an HDF5 backend, which is a separate dependency decision. IGES/STEP would mean shipping
a B-rep kernel at the wrong layer of the stack.
