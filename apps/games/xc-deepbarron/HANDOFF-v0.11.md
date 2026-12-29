# Handoff v0.11 -- mist colour, halved diffuse, foliage; mid-band diagnosed

Written 2026-12-28 on top of HANDOFF-v0.10.md.

## The "sky between foreground and background": measured, not guessed

Instrumented the first-person march with a distance-band hit histogram before changing anything:
hits existed only below 50 m and above ~900 m, with **zero** in between -- and identical bands for
safety 0.9 vs 0.7, steps 200 vs 260, gradient eps 0.5 vs 1.5. Marching is therefore provably not
the failure; the gap is genuine topography (a plain/valley seen edge-on) where those ray directions
legitimately travel to the distant ridge or past it. Mitigations applied rather than a fake fix:

* **Lipschitz-corrected heightfield SDF** (`_heightfield_sdf`): divides by sqrt(1+|grad h|^2),
  making f a true lower bound on distance -- removes overshoot risk from fbm slopes even though
  the measured bands were already parameter-independent.
* **Mid-field tree scatter** (70 canopies + trunks, r 70-700 m, vectorised chunked sphere min to
  avoid the OOM a per-tree Python loop caused): gives the middle distance something to render.
* **Mist is now light grey** `HAZE=(0.86,0.87,0.88)`, deliberately not the blue sky, with fog
  scale raised to 2400 m so mid-ground keeps terrain colour instead of dissolving.

## Lighting and foliage per review

Diffuse halved as requested: ambient 0.38->0.19, fill 0.26->0.13, bounce factor 0.35->0.175;
key stays at 1.3x so shadows read deep. Near-field foliage is now apparent: shrubs raised to 90
within 40 m (radii up to 1.0 m), grass normal-bump kept, tree canopies/trunks get distinct forest
green and bark albedo masks.

## Measured judgment

| shot | unique colours | lower-third green % |
|---|---|---|
| site ground-level | 21,945 | 72.4 |
| first-person | 15,746 | 33.2 |
| third-person | 18,420 | 0 (camera frames ridge/sky) |

Full preview generation now takes ~10 min and peaks at ~400 MB RSS; both are documented costs of
the scatter + shadow passes and worth optimising before this enters a hot CI path.
