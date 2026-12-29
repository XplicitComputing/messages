# Handoff v0.10 -- contrast, foliage, and unambiguous water

Written 2026-12-28 on top of HANDOFF-v0.9.md. `./tests/run_tests.sh` green before and after.

## The ambiguous blue region: diagnosed, not a marching artifact

Measured first: the demo site's terrain spans 53.9..59.4 m with **zero** submerged area, so no
water could be there -- the blue band was aerial-perspective fog blending distant ridges into
horizon sky colour with no silhouette cue. Fixes:

* distinct `HAZE` tint for fog (separate from `SKY_HORIZON`) plus a warmer horizon sky so ridge
  silhouettes read against it;
* slower, curved fog falloff (`1 - exp(-(t/620)^1.35)`) keeping mid-ground contrast instead of
  dissolving everything into one colour;
* filmic tone mapping (Narkowicz ACES approx) on all shaded output for perceived contrast.

## Contrast, lighting, foliage

Key light raised to 1.3x with deeper AO floor (0.22) and stronger bounce; shadow march extended
to 20 steps / 45 m. Procedural grass/foliage added two ways: a high-frequency normal perturbation
from the value-noise lattice at ~1.5 m scale, faded out beyond 80 m (`_grass_bump`), and 64
deterministic shrub clumps scattered near the anchor -- real SDF spheres that march, occlude and
get a green fbm-varied foliage albedo.

## Water made unmistakable + proof shot

Water now has shoreline foam (white band within ~0.8 m of the surface), a Blinn sun glint off the
flat plane, and deeper teal body colour. New preview `05_coastline_water_vs_air.png` uses a
deterministically constructed shoreline: rays of the base-0 field are searched for a zero crossing
and `base_elevation_m` is shifted so it lands exactly at the chosen distance -- no hoping the trig
cooperates. Camera sits over the water looking landward.

## Measured judgment (programmatic, since previews are headless)

| shot | unique colours | cyan-teal % | green % |
|---|---|---|---|
| site ground-level | 10,958 | 0.06 | 26 |
| first-person | 5,549 | 0.01 | 19 |
| third-person | 8,549 | 0.01 | 27 |
| coastline | 5,311 | **46.3** | 0 |

Water reads as water only where it exists; land shots show foliage and terrain texture (a coarse
luminance map of the first-person frame confirms ridge silhouette + varied ground detail rather
than flat bands). Full preview generation now takes ~5 min (shrubs enter every field evaluation);
worth caching or reducing shrub count if this moves into a hot CI path.
