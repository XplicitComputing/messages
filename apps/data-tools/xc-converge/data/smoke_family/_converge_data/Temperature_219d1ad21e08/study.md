# Convergence evidence — Temperature

*study id:* `Temperature_219d1ad21e08`  *generated:* 2026-12-19T01:00:46+00:00  *tool:* xc-converge 0.5.0

Domain **surface**; refinement ratios r(coarse→mid) = 2.0, r(mid→fine) = 2.0

| level | h [unit] | value | units | h source |
|---|---:|---:|---|---|
| level_8 | 0.134321 | +1.3359375 | K | median triangle area -> equilateral equivalent |
| level_16 | 0.0671606 | +1.33398438 | K | median triangle area -> equilateral equivalent |
| level_32 | 0.0335803 | +1.33349609 | K | median triangle area -> equilateral equivalent |

**Observed order p** = 2
**Extrapolated value** = +1.33333333

| standard | GCI_fine [%] |
|---|---:|
| asme-vv20 | 0.0152569 |

Asymptotic ratio = 0.999634 (unity means every level is in the asymptotic range).

## Findings

| severity | code | subject | message |
|---|---|---|---|
| info | T201 | level_8 | element measures absent; areas recomputed from coordinates |
| info | T201 | level_16 | element measures absent; areas recomputed from coordinates |
| info | T201 | level_32 | element measures absent; areas recomputed from coordinates |

## Provenance

Every input below was hashed before reduction; `xc-converge evidence --verify` re-checks them.

| file | sha256 |
|---|---|
| `data/smoke_family/level_16/_geometry_data/0/Temperature.xco` | `535b7e573792be8f…` |
| `data/smoke_family/level_16/level_16.xcg` | `742eff61862d31f0…` |
| `data/smoke_family/level_16/level_16.xcs` | `2c096311df2bdb38…` |
| `data/smoke_family/level_32/_geometry_data/0/Temperature.xco` | `6b3de4368baaa834…` |
| `data/smoke_family/level_32/level_32.xcg` | `b61e0d8cf6e9eb76…` |
| `data/smoke_family/level_32/level_32.xcs` | `54fe8a92a74b76d5…` |
| `data/smoke_family/level_8/_geometry_data/0/Temperature.xco` | `31d9bd5e7f2bb66e…` |
| `data/smoke_family/level_8/level_8.xcg` | `bd4b32e72601e0ad…` |
| `data/smoke_family/level_8/level_8.xcs` | `d47ee9510f2d6b8a…` |
