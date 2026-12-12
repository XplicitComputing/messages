# XC-Messages Fortran Bindings

Pure-Fortran bindings for the [XC-Messages](https://xplicitcomputing.com/docs/tutor/xcmessages.html)
file & wire schema (`Messages` package, proto3), built on the hand-written
[`xc_wire`](src/xc_wire.f90) codec and generated from the four `*.proto`
definitions by [`tools/gen_fortran.py`](tools/gen_fortran.py).

**No protobuf runtime dependency.** The protobuf binary wire format is a
public, stable specification; this package implements it directly in Fortran
2008, so the bindings deploy anywhere a Fortran compiler does -- no `protoc`,
no `libprotobuf`, no C shim.

```
xc_wire        hand-written foundation: varint / fixed-width / length-delimited
               primitives over growable byte buffers; file I/O; string wrappers
   ^
xc_vector      vector.proto   (File, DirentNode, Revision, Extrema, Vector32/64,
   ^                            SparseMatrix, Rule, Record64, UIndices, Elements)
xc_spatial     spatial.proto  (Shape, Zone, GridControl, MeshControl, TreeControl,
   ^                            Topology)
xc_meta        meta.proto     (GraphicsControl, Representation, Visual, Meta,
   ^                            SliceControl, CameraControl)
xc_concept     concept.proto  (Variables, Function, Command, Script, Model,
   ^                            Coupling, System)
xc_messages    facade: 'use xc_messages' brings the whole schema + generic
               xc_save / xc_load dispatched by message type
```

The layering mirrors the proto import graph exactly.

## Compatibility

Verified byte-exact against `protoc`-generated Python bindings (`protobuf`
runtime) for **all 30 message types**, in both directions:

* Fortran-encoded files are **byte-identical** to protoc canonical encodings
  (field-number order, proto3 default omission, packed repeated numerics).
* Files written by Fortran parse cleanly under Python protobuf and re-serialize
  identically; vice versa.
* The decoder is tolerant: any field order, packed *or* unpacked repeated
  scalars, and unknown fields (skipped for forward compatibility).

Run the verification suite:

```bash
./build.sh gfortran            # or your compiler
./build/test_wire              # wire codec vs. known spec vectors
./build/test_messages          # all 30 types: build, save, round-trip
./build/test_tolerance         # unpacked fields + unknown-field skipping
python3 test/xcheck.py         # cross-validate against Python protobuf
```

`test/xcheck.py` requires `protoc` + Python `protobuf` (development-time only;
the bindings themselves need neither).

## Quick start

```fortran
use xc_messages                ! whole schema in one use statement
implicit none

type(Vector64) :: msg, loaded
integer :: ierr

! assign
msg%name = "Position"
msg%components = 3
msg%units = "m"                              ! SI length
msg%revision%major_rev = 1_int64             ! embedded sub-message, in place
allocate(msg%values(3))
msg%values = [1.0_real64, 2.0_real64, 3.0_real64]

! save / load (generic interface dispatches on message type)
call xc_save("hello.xco", msg, ierr)
call xc_load("hello.xco", loaded, ierr)

! consume
print *, trim(loaded%name), size(loaded%values)
```

Wire-level work (streaming, embedding in other payloads):

```fortran
type(xc_buf) :: buf
call xc_buf_reset(buf)
call vector64_encode(msg, buf)               ! append canonical wire bytes
...
call vector64_parse(bytes, lo, hi, msg, ok)  ! parse window [lo, hi), hi exclusive
```

### API per message type `T` (prefix `t`)

| routine                | purpose                                              |
|------------------------|------------------------------------------------------|
| `t_clear(msg)`         | reset to proto3 defaults                             |
| `t_is_empty(msg)`      | true iff every field holds its default               |
| `t_append(arr, elem)`  | append element to a repeated-message array (copies)  |
| `t_encode(msg, buf)`   | serialize into an `xc_buf`                           |
| `t_parse(b, lo, hi, msg, ok)` | deserialize from byte window; `ok` on malformed input |
| `t_save(path, msg, ierr)` / `t_load(path, msg, ierr)` | file convenience |

Field conventions (mirroring the schema):

* `string` / `bytes` -> `character(len=:), allocatable` (bits preserved verbatim)
* `bool` -> `logical`; `uint32`/`int32` -> `integer(int32)`; `uint64`/`int64`
  -> `integer(int64)`; `float` -> `real(real32)`; `double` -> `real(real64)`
* repeated numerics -> allocatable arrays (packed on the wire, per proto3)
* repeated strings -> `type(xc_str), allocatable :: f(:)`; use `f(i)%s` and
  `xc_str_append(f, s)` (see "Compiler notes" below)
* embedded messages -> plain components; encoded iff non-empty (`t_is_empty`)
* self-referential fields (`Shape.dependencies`, `Script.before/after`,
  `Command.before/after`, `Model.sub_models`, `DirentNode.subdirs`) -> pointer
  components; build subtrees bottom-up, then `t_append_ptr`

`uint32` values above `2^31-1` are stored as int32 bit patterns (e.g. uint32
max is `-1_int32`); encode/decode preserve the bits exactly.

## Regenerating from the schema

The bindings are derived artifacts; regenerate after any schema change:

```bash
python3 tools/gen_fortran.py proto src
./build.sh gfortran
```

The generator parses the `*.proto` files directly (the same artifacts `protoc`
consumes) and emits one module per proto file plus the facade. Hand-written
code lives only in `src/xc_wire.f90`; everything else is generated -- do not
edit generated files by hand.

## Compiler notes

Developed and verified against GNU Fortran 16.2 (`-std=f2008 -Wall -Wextra`,
`-O0` and `-O2`). The code deliberately routes around several gfortran
descriptor quirks observed during development (all documented at the guard
sites):

1. `size()` on an *unallocated allocatable component* can misreport (returns 1
   instead of 0); every such query is guarded by `allocated()`.
2. Passing an unallocated component -- especially one nested inside an array
   element -- to an assumed-shape dummy yields a garbage descriptor; repeated
   fields are never passed unless `allocated()` holds.
3. Assignment to elements of allocatable *deferred-length character arrays*
   truncates/pads instead of reallocating; repeated strings therefore use the
   `xc_str` wrapper (scalar deferred-character assignment is universally
   reliable).
4. `len()` on an unallocated deferred character returns garbage; use
   `xc_str_len()`.

These guards cost nothing and make the library robust across compilers.

## Large messages

Unlike the C++ bindings, there is no 64 MB stream limit: files are read whole
into memory (protobuf's 32-bit indexing limit of ~2^31 elements per field
still applies, as it does for every binding).

## License

SPDX-License-Identifier: BSD-3-Clause -- see the headers in `proto/*.proto`
and `src/xc_wire.f90`. XC-Messages and XCOMPUTE are trademarks of Xplicit
Computing, Inc. The `*.proto` definitions and this package are free for
personal, academic, commercial, and research use; no warranty implied.
