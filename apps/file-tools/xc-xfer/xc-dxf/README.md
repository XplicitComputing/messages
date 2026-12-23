# xc-dxf -- DXF interchange over the open XC-Messages schema

A **sibling app of the `xc-xfer` umbrella** for 2D engineering geometry: LINE,
LWPOLYLINE, CIRCLE and ARC entities in, a LINE2 wireframe out (and back).

```bash
python3 xc-dxf.py from-dxf drawing.dxf -o wire.xcg --ledger fidelity.json --sagitta 1e-3
python3 xc-dxf.py info     drawing.dxf --sagitta 1e-4
python3 xc-dxf.py to-dxf   wire.xcg    -o out.dxf
```

## Why discretisation, and why a tolerance rather than a segment count

DXF is analytic — a circle there is a centre and a radius. XC-Messages *has* element
types for that (`element_types.h`: CIRCLE2=10, CENTERPOINT_ARC3=11, TANGENT_ARC2=12),
but the schema's encoding of an analytic primitive — where its parameters live relative
to `node_indices` and `element_centers` — is not documented anywhere verifiable. Inventing
one would produce files that parse and mean something nobody agrees on.

So this app does the honest thing: arcs become polylines whose segment count comes from a
**chord tolerance**, which is a dimensional argument rather than a preference. A chord of
half-angle *a* lies `s = r(1 - cos a)` inside its arc, so inverting gives

```
a = acos(1 - s/r)          n = ceil(|dtheta| / 2a)
```

As radius grows at fixed tolerance the segment count rises — exactly what "accurate to
within *s* millimetres" means. The tests verify the **measured** sagitta of every produced
chord, not the formula that generated it.

## What is read, and what deliberately is not

Read: `LINE`, `LWPOLYLINE` (flag bit 0 = closed), `CIRCLE`, `ARC` (degrees CCW from +X;
the sweep is counter-clockwise even when the end angle is numerically smaller than the
start, so 350°→10° spans 20°, not −340°).

Not read: INSERT blocks, dimensions, hatches, TEXT/MTEXT, and everything in HEADER beyond
`$INSUNITS`. A DXF file is a document, not a mesh; treating it as one means guessing at
layers, transforms and units simultaneously.

## Units are reported, never applied

`$INSUNITS` is located by following its code-9 variable name to the code-70 value (grabbing
"the first 70 in the file" collides with unrelated flags — and reporting a wrong unit is
worse than reporting none, because it sounds authoritative). Coordinates stay in the
file's own length units: converting would assume intent that belongs to whoever opens the
file.

## Known losses, stated

* **Arcs do not survive as arcs.** The schema holds chords, not centres and radii;
  re-fitting circles to polylines would invent geometry the source never claimed.
* **Coincident segments merge.** Chaining wireframe edges collapses duplicate endpoint
  pairs into one edge — geometrically right, but disclosed in the ledger with a count
  rather than done quietly.

Exit codes: `0` Complete, `3` Warning (discretisation is always an inference), else Error.
