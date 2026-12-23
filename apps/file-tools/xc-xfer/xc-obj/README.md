# xc-obj -- Wavefront OBJ interchange over the open XC-Messages schema

A **sibling app of the `xc-xfer` umbrella**, sharing its kernel (`xctxfer.core`,
`xctxfer.surface`, `xctxfer.ledger`) and adding one format family: OBJ, including the
group semantics that make it different in kind from STL.

## Why this is not just "another triangle reader"

STL is an anonymous soup: no node identity, no connectivity, no names. OBJ carries
`o`/`g` groups -- which *is* region identity -- and stores quadrilaterals as well as
triangles. So OBJ is the only interchange path on which a CAD round trip returns a mesh
whose boundary conditions are still attached to the right places.

| | xc-stl | xc-obj |
|---|---|---|
| node identity | reconstructed by welding | declared (`v` records) |
| polygons | triangles only | TRI3 **and QUAD4 preserved** |
| region names | impossible | `o`/`g` groups, round-tripped |
| 1D geometry | none | `l` polylines -> LINE2 |

## What is read, and what deliberately is not

Read: `v`, `f` (3- or 4-vertex), `l`, `o`/`g`, `usemtl`, `mtllib`. Negative indices are
resolved per spec (relative to the most recently defined element).

Not read: `vn` normals and `vt` texture coordinates. Both are indexed **per vertex
corner**, not per node, so they have no home in a schema whose fields are nodal; forcing
them into `Vector64` would corrupt what that message means. They are reported as
`absent`, counted, rather than silently discarded.

## The fidelity asymmetry, stated plainly

* **OBJ -> XC**: a 4-vertex face becomes QUAD4 unchanged (*preserved*). An n-gon with
  n > 4 must be split, and *which* diagonal is our choice -- recorded as `inferred`.
* **XC -> OBJ**: TRI3 stays triangular, QUAD4 stays quadrilateral. Nothing is lost.

That asymmetry is the argument for this app over pushing quads through STL.

## Volume elements are refused, not flattened

`to-obj` on a solid fails unless you ask for `--boundary`, which extracts the bounding
surface (interior faces cancel) and keeps each face's originating cell region:

```bash
python3 xc-obj.py to-obj mesh.xcg -o surface.obj --boundary
python3 xc-obj.py from-obj surface.obj -o surface.xcg \
    --ledger fidelity.json --regions-out regions.json
```

OBJ cannot say "inside", so writing a volume would be a silent lie. Refusing is better.

Region *names* have no schema home (`element_ids` are integers), so they travel in the
ledger envelope and optionally as a `--regions-out` sidecar -- which is what makes the
round trip reversible rather than merely numeric.

## Verified, not assumed

`tests/test_obj.py` checks against a hand-written fixture whose expected contents were
worked out by reading the file: 13 vertices, 6 cells (5 TRI3 + 1 QUAD4), region ids by
first appearance, negative indices inside polylines, `usemtl` inheritance across groups,
pentagon fan-split disclosed as an inference. Plus boundary extraction proving both
regions survive on a solid's surface, and refusal of volume elements without the flag.
