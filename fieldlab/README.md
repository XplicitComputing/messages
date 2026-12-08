# xc-fieldlab

CAE field post-processing and dimensional analysis over the open
**XC-Messages** schema (`libxcmessages` / `spatial.proto`, `vector.proto`).

A terminal utility in the XCOMPUTE IEE taxonomy: it loads `Topology`
(`*.xcg`) meshes and `Vector64` (`*.xco`) nodal fields through the generated
bindings, then runs post-processing operators with full dimensional analysis
of the unit string literals the schema carries.

```
load .xcg/.xco  ->  SI-consistent Mesh/Field  ->  stats / grad / div / curl / flux / slice
                                              ->  JSON provenance reports (platform Status codes)
```

## Package layout

```
xc-fieldlab.py          CLI entry point (python3, no install step)
make_sample_data.py     generates the demo/test data set (scipy Delaunay)
xclab/                  the library package
  units.py              unit-string parser + dimensional algebra (SI base dims)
  mesh.py               Topology loader; TET4/HEX8 boundary-face extraction
  fields.py             Vector64 loader (interleaved/planar layout resolution)
  analysis.py           stats, WLS gradient, divergence, curl, flux, slicing
  report.py             JSON reports with common/status.h Status codes
bindings/python/        generated python protobuf bindings (protoc 3.20.x)
schema/                 the four .proto files + their README (kept together,
                        per the schema's license terms)
tests/test_fieldlab.py  unit tests (python unittest)
tests/run_tests.sh      harness: unit tests + data generation + flux checks
data/                   sample data (regenerate with make_sample_data.py)
test_runs/              logs from a verified run of tests/run_tests.sh
```

This is the python distribution. The C++ cross-check (`cpp/flux_check.cpp`,
`bindings/cpp/`, `lib/static/libxcmessages.a`) ships separately; drop those
three back in and step [4/4] of the harness activates automatically.

## Quickstart

```bash
# one-shot demo: generates data, then runs the whole pipeline
python3 xc-fieldlab.py demo data

# individual commands
python3 xc-fieldlab.py info      data/cube_tet.xcg data/linear_T.xco --length-units mm
python3 xc-fieldlab.py stats     data/linear_T.xco
python3 xc-fieldlab.py gradient  data/linear_T.xco --mesh data/cube_hex.xcg
python3 xc-fieldlab.py divcurl   data/rotation_v.xco --mesh data/cube_hex.xcg
python3 xc-fieldlab.py flux      data/uniform_v.xco  --mesh data/cube_hex.xcg
python3 xc-fieldlab.py slice     data/linear_T.xco   --mesh data/cube_hex.xcg \
                                 --center 0.5,0.5,0.5 --normal 1,0,0
python3 xc-fieldlab.py units     "N/m^2" --check "Pa"

# tests
bash tests/run_tests.sh
```

Python dependencies: `numpy`, `scipy` (sample data only). The generated
bindings need a protobuf runtime matching the generator (3.20.x here); when
running from this checkout they are picked up automatically from
`bindings/python`.

## Conventions

### Spatial-physical consistency

* Node coordinates are retained in the file's **local** length units; every
  derived quantity (areas, volumes, gradients, fluxes) is computed in **SI**
  meters via the `length_units` enum (0-7: mm cm m km in ft yd mi). Global
  physical quantities stay SI while geometric local units remain user-defined.

* Length-unit resolution order (first hit wins):
  1. explicit `--length-units` / `load_topology(length_units=...)`;
  2. `mesh_control.length_units` or `grid_control.length_units`, when present
     and **nonzero**;
  3. SI meters, flagged as an assumption in the report.

  > **Schema pitfall (feedback for Xplicit):** proto3 cannot distinguish an
  > unset `length_units` from the value `0` (= mm). A file that genuinely
  > stores millimeters therefore looks identical to one that left the field
  > unset, and this tool must assume SI in both cases unless told otherwise.
  > An optional field (or a companion `has_length_units` flag) would remove
  > the ambiguity.

### Units

Unit strings are parsed with full dimensional algebra over the seven SI base
dimensions plus mole/candela: prefixes (`k`, `m`, `u`, ...), derived names
(`N`, `Pa`, `J`, `W`, `Hz`, `atm`, ...), and compound expressions
(`kg m / s^2`, `(m/s)^-1`, `2 N`). SI convention is followed: a space (or `/`)
separates factors, so `ms` is a millisecond and `m s` is meter-second.
`units --check` verifies dimensional consistency; `units --to` returns the
conversion factor between consistent units.

### Vector64 layout

The de-facto convention demonstrated by the messages repository's own
examples (`examples/hello_vector`) is **per-node channel interleaving**:
`[c0_n0, c1_n0, ..., c0_n1, ...]`. Resolution order: explicit `--layout`,
then the message's `interleaved` flag, then `size_hint` disambiguation against
the mesh node count, then interleaved.

### Element types

Codes follow xcompute-server's `common/element_types.h`. The analysis
machinery supports the linear finite-element types `NODE1 LINE2 TRI3 QUAD4
TET4 HEX8`; all other codes are recognized by name and reported clearly when
encountered. Boundary faces of TET4/HEX8 cell sets are extracted by pairwise
cancellation of interior faces, with outward orientation enforced against the
owning cell centroid (a bowtie-ordered quad is re-ordered automatically).

## Operators

| operator   | result                                                        | exact for     |
|------------|---------------------------------------------------------------|---------------|
| `stats`    | min/max/mean/std/rms per component + overall                  | --            |
| `gradient` | nodal WLS gradient, shape (N, C*ndim), units [unit/m]         | linear fields |
| `divcurl`  | divergence [1/m], curl [unit/m] of 3-D vector fields          | linear fields |
| `flux`     | per-face v.A and net flux through the external surface        | linear fields |
| `slice`    | field samples where mesh edges cross a plane (SI meters)      | linear fields |

`flux` is the conservation check: for a closed cell boundary, Gauss's theorem
gives `net_flux = integral_V div(v) dV`, so a divergence-free field must give
zero net flux. The demo verifies this on both sample meshes, and `--region`
restricts the surface to one XCOMPUTE region of interest (open surface).

## Cross-language verification (optional, not bundled here)

`cpp/flux_check.cpp` re-implements the TET4/HEX8 boundary extraction and
surface flux in C++20 against the same generated bindings and the shipped
`libxcmessages.a`, printing machine-readable `FACE`/`NET_FLUX` lines.
`tests/run_tests.sh` compares it with the Python path on every sample
mesh/field combination at 1e-9 relative tolerance -- currently bit-identical.

## Status codes

JSON reports (`--report PATH`) carry the platform `Status` enumeration from
`common/status.h` (ANSI Z535.5 / OSHA 1910.145 inspired): a clean run is
reported as `Complete (21)`; failures as `Error (1)`. Zero means unset.

## License

Apache-2.0, with the XC-Messages schema files carried under their own terms
(see `schema/README.md`, which must stay alongside the `.proto` files).
