# xc-stl -- STL interchange over the open XC-Messages schema

A **sibling app of the `xc-xfer` umbrella**. It speaks one format family -- STL, in
both its encodings -- and defers every piece of shared geometry to the kernel, so it
cannot drift from `xc-xfer`, `xc-obj`, or the native readers in how a mesh is read.

```
xc-xfer/                      the umbrella: schema contract + shared kernel
  xctxfer/core.py             Topology/Vector64 views, element-type tables   (existing)
  xctxfer/surface.py          cells -> boundary faces -> triangles; invariants  (new)
  xctxfer/ledger.py           fidelity accounting in the xc-ledger envelope     (new)
  xc-stl/                     this app
    xcstl/stl.py              ASCII + binary STL reader/writer, welding, QA
    xc-stl.py                 CLI: info | check | to-stl | from-stl
    tests/                    analytic-geometry suite + CLI smoke
```

## Why a sibling rather than another verb in `xc-xfer`

STL is not "one more converter". It is the only format here with **no node identity,
no connectivity and no regions** -- so reading one is an act of reconstruction, and
every step of that reconstruction is an assumption. Giving it its own app keeps those
assumptions in one place, testable against analytic ground truth, instead of spread
through a shared CLI where they are easy to miss.

## What it does that a converter should

A triangle soup can be read without ever revealing that it is open, inverted or
nonmanifold. `xc-stl check` reports the invariants that decide whether the file can
be trusted as a *solid*:

| quantity | meaning | why an engineer cares |
|---|---|---|
| signed volume | divergence theorem over the soup, `[L^3]` | negative => orientation is globally inverted |
| surface area | sum of triangle areas, `[L^2]` | catches missing or wrong-scale facets |
| Euler characteristic `chi = V - E + F` | topology of the skin | `chi != 2` means handles or voids |
| genus | `(2 - chi)/2`, closed orientable only | a "watertight" mesh can still be wrong |
| open / nonmanifold edges | edge-use census | watertightness and manifoldness, separately |
| winding conflicts | locally inconsistent facet orientation | renderers shade inside-out surfaces |

Volumes and areas are in the file's **local length units**; `MeshControl.length_units`
(spatial.proto) resolves `[L]` to metres, so a physical answer is reported in SI with
the dimensional conversion shown rather than assumed.

## Fidelity ledger -- the part that makes it auditable

Every operation returns a `Ledger` whose entries are one of four kinds:

* **preserved** -- read from the file, written back unchanged
* **inferred** -- derived here because the source could not express it (tolerance welding)
* **dropped** -- present in the source, unrepresentable in the target (nodal fields, region ids)
* **absent** -- the source format never defined it (STL has no regions), so nothing was lost

Exit status follows the platform convention: `0` Complete, `3` Warning, else Error.
Warning fires **only** on inference or loss. That distinction is deliberate: if every
STL read warned about inventing region ids, engineers would learn to ignore the code,
and it would stop meaning anything.

The ledger serialises into the envelope `xc-ledger record --gate` already ingests
(`tool`, `version`, `status{code,name}`, `inputs`, `fidelity`), so an interchange step
becomes evidence in a V&V chain rather than an untracked transformation. It carries no
timestamp unless one is requested, keeping runs byte-reproducible.

## Usage

```bash
# solid -> STL (ascii is float64-exact; binary matches CAD defaults but stores float32)
python3 xc-stl.py to-stl ../data/ref.xcg -o out.stl --encoding ascii

# inspect: census, invariants, watertightness verdict, fidelity JSON
python3 xc-stl.py check out.stl --ledger out.ledger.json

# STL -> XC-Messages (exact welding by default; --weld-tol merges near-coincident points)
python3 xc-stl.py from-stl out.stl -o out.xcg --ledger in.ledger.json
```

## Verified, not assumed

`tests/test_stl.py` checks geometry against **closed-form** results written by hand,
never against the code's own output:

* unit HEX8 cube -> volume exactly `1`, area exactly `6`, `chi = 2`, genus `0`
* right TET4 with unit legs -> volume `1/6`, area `3/2 + sqrt(3)/2`
* PYRAMID5 -> volume `1/3`, area `1 + sqrt(5)`; PRISM6 -> volume `1/2`, area `3 + sqrt(2)`
* two hexes sharing a face -> one interior pair cancels, slab volume exactly `2`
* **negative control**: reversing a cell's winding must flip the sign of its volume

ASCII round-trips are bit-exact; binary is disclosed as float32-lossy and tested as such.

## Known upstream defect this app detects

`make_sample_data.py` builds its four TET4 cap cells as `[apex, center, base_m,
base_m+1]`, whose determinant is **negative** -- all four are inverted. The reference
mesh therefore measures `+2/3 m^3` (box `+1`, pyramid `-1/3`) instead of the intended
`4/3 m^3`. `xc-stl check` surfaces this rather than smoothing it over, and a test
asserts the detection. Recommend fixing the generator's tet winding upstream; until
then, treat any volume computed from that mesh with suspicion.

## Roadmap

* **OBJ** (`xc-obj`) -- polygon preservation and `g`/`o` group -> region-id mapping, so
  region identity survives a CAD round trip bijectively (STL cannot do this at all).
* **CSV / binary payloads** (`xc-etc`) -- the client's own export formats.
* Exact tolerance welding is implemented but grid-origin dependent; a translation-
  invariant variant would remove that caveat.
