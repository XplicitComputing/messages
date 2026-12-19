# Patches for xcompute-server

Generated against the sources as supplied, applied with `patch -p1`, and verified
byte-identical to the intended result. Apply from the repository root:

```bash
patch -p1 < patches/server-fixes.patch
```

| file | change | why |
|---|---|---|
| `constants.hpp` | Stefan-Boltzmann 5.570374419e-8 → **5.670374419e-8** | exact value is 2π⁵k⁴/(15h³c²) = 5.670374419184e-8; the old literal was low by **1.764 %**, biasing every radiation calculation |
| `data.cpp` | `Data::write()` now calls `msg.set_interleaved(true)` | values are memcpy'd from a row-major Eigen matrix, so records *are* interleaved; the flag previously advertised planes (decision C: fix at source) |
| `property.cpp` | TurbulentFrequency → `{0,0,-1}` [1/s]; TurbulentKineticEnergy → `{0,2,-2}` [m²/s²]; …Dissipation → `{0,2,-3}` [m²/s³] | registered dimensions did not match the physics |
| `property.cpp` | Topology → no `Units` argument (dimensionless) | **Topology is unitless**; it was registered as `Units{1}` = kg |

Not touched, by decision: the non-conservative variants of the turbulent family. They carry
the same dimensional oddities but are recorded in `NOTED` — settled, documented, never flagged
again.

A test enforces this bookkeeping: every key in `CORRECTIONS` must appear among the patch's
*changed* lines, and every `NOTED`/`INTENTIONAL` key must not. A new quirk cannot be added
silently — it has to choose a class.

The stale length-unit comment in XC-Messages' `spatial.proto` is already corrected upstream,
so no schema patch is needed.
