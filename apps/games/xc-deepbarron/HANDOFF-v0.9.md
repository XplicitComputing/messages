# Handoff v0.9 -- IQ-style rendering: materials, light rig, shadows, fog

Written 2026-12-28 on top of HANDOFF-v0.8.md. `./tests/run_tests.sh` green before and after.

## Research applied (Inigo Quilez)

Reference piece identified from the link: **Rainforest** (shadertoy.com/view/4ttSWf, 2016) --
terrain SDF with fbm displacement, analytic-derivative normals scaled by slope (Lipschitz-aware
stepping), scatter placed on a pattern. Techniques ported from IQ's raymarching articles and the
Rainforest tutorial:

* **fbm value-noise ground detail** -- `SiteField._value_noise` / `_fbm`: four octaves at
  96/48/24/12 m, exact uint32 lattice hashing (no float sin), opt-in via
  `detail_amplitude_m` so gameplay/tests keep the pure trig heightfield. Render-only by default.
* **Slope/elevation material ramp** -- grass-soil blend with fbm albedo variation, rock on steep
  slopes (`normal.y < 0.62`), sand near sea level, snow above ~620 m on gentle ground.
* **Key/fill/bounce + hemispheric ambient rig** instead of single Lambert; shaded north faces
  were near-black before this and are now readable (the original complaint).
* **Soft shadows** -- IQ's cone march `res = min(res, k*d/t)` toward the sun, 16 quadratic steps.
* **5-tap distance AO** along the normal.
* **Aerial perspective** -- exponential fog by distance with height falloff, blending into a sky
  that now has a gradient, sun disc and halo (`pow(cosSun, 8/64)`).
* **Scattered boulders** (28 deterministic placements) for foreground interest, Rainforest-style.
* **Analytic water overlay** at sea level with depth tint + Fresnel sky reflection, shown only
  over submerged terrain closer than the marched surface.
* Marching uses safety factor 0.55 and `t_max=2500` so fbm slopes stay conservative and distant
  ridges render through fog (the first-person view previously clipped at 300 m).

The WebGL viewer (`web/index.html`) got the same ideas in FP32: sky with sun disc/halo, key/fill/
ambient rig, 4-tap AO, exponential aerial perspective. JS syntax checked; static + parity tests pass.

## Measured effect on previews

Unique colours per site view went from ~300-1800 to **9k-15k**; neighbour-pixel gradient energy
roughly tripled (0.43 -> 1.5+). Render time for all five planet previews is now ~95 s (soft shadows
and AO over every hit pixel); acceptable for a preview generator, worth optimising if it enters CI hot path.

## Bundle

`xc-deepbarron-v0.9.0-test-bundle.tar.gz` / `.zip`: full app with regenerated previews plus TESTING.md.
