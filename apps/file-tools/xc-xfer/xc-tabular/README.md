# xc-tabular -- CSV field interchange over the open XC-Messages schema

A **sibling app of the `xc-xfer` umbrella**. Every other sibling moves geometry; this one
moves *results* -- the numbers a solver produces and an engineer reads. xcompute-client
exports CSV, and pandas/Excel/MATLAB consume it, so the bridge to `Messages::Vector64`
matters more than any single format adapter.

```bash
python3 xc-tabular.py to-csv   T.xco v.xco -o fields.csv --mesh ref.xcg
python3 xc-tabular.py from-csv fields.csv --outdir out/ --ledger fidelity.json
python3 xc-tabular.py classify out/*.xco --mesh ref.xcg
python3 xc-tabular.py info     fields.csv
```

## Why this is not `np.loadtxt` with extra steps

Three conventions have to be right, and getting one wrong produces data that parses, has
the right length, and *means something else*:

**Interleaving.** `Vector64` stores components per node (`[c0_n0, c1_n0, ...]`); a table
stores one row per node with a column per component. Transposing leaves scalars untouched
and silently reinterprets every vector field. The tests build fields where component *k* of
node *i* is `100*i + k`, so any transposition is unmistakable.

**`size_hint`.** Per the field-conventions handoff, server output often leaves it empty --
yet `[n, components]` is the only reliable FP32/FP64 discriminator. Always written here.

**Association.** Nothing states whether values are node-indexed, element-indexed or a
summary statistic; directory placement does not imply it, and an `Element|` name prefix
does not either. Length is the only evidence available, so `classify` counts how many
associations that length is *consistent with*:

| evidence | verdict |
|---|---|
| `len == n_nodes × components` | node-indexed |
| `len == n_cells × components` | element-indexed |
| both (because `n_nodes == n_cells`) | **ambiguous** — reported, not chosen |
| neither | **ambiguous** — e.g. a 20-bin quality histogram |

Guessing here is how a per-node gradient ends up plotted as a histogram.

## Grouping is declared, never guessed

`v_x, v_y, v_z` looks like one vector and may not be. Multi-component fields require an
explicit directive, which `to-csv` emits so the grouping survives re-read:

```csv
# field v columns=v_0,v_1,v_2 units=m/s components=3
T[K],v_0[m/s],v_1[m/s],v_2[m/s]
```

Without a directive, columns stay independent scalars and the ledger says so.

## Units in both notations

xcompute-server writes bracket notation (`[m]`, `[kg/mol]`, `[ ]`); the repo's examples
write bare notation (`K`, `m s^-1`). Brackets are a dimension *wrapper*, so `[expr]` means
`expr` and the two compare equal. The original string is preserved verbatim — nothing is
silently rewritten on the way through.

## Exit codes

`0` Complete, `3` Warning (something inferred or dropped), else Error. `classify` exits 3
when any association is ambiguous: that is the honest answer to a question the data cannot
settle, and it should be visible in a pipeline rather than buried.
