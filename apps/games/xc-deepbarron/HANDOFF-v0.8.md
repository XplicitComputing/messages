# Handoff v0.8 -- 10 km peaks, real seas, first/third-person views

Written 2026-12-28 on top of HANDOFF-v0.7.md. `./tests/run_tests.sh` green before and after.

## Mountains and seas (xdb_planet.generate_demo_planet)

- **Peaks at 10,000 m**: mountain-chain envelope normalised so the middle sphere's cap tops
  out at exactly 10,000 m above sea level; SMOOTH_UNION swelling only adds height. Self-test
  bisects `surface_radius` along each chain direction and asserts peak in [10000, 13000).
- **Seas**: the base sphere now sits 3,200 m below sea level (sea level stays analytic at R),
  so open ocean is a flat shelf at that depth; three DIFFERENCE basin cutters deepen it to
  3,500 / 4,200 / 11,000 m. `sea_stats()` (Fibonacci sampling + exact basin probes) measures
  mean depth **3198.8 m** and deepest point **exactly 11,000 m**, both pinned in the self-test.
  Leaf count stays at 19 (canyon trimmed to 2 cutters, boulders to 1).
- Spherical cutters only make narrow bowls -- that is why the flat shelf carries the mean
  depth and basins carry the extremes, rather than pretending one primitive does both.

## Local features in player views

`SiteField.height()` gained two distant ridge lines (north ~1.8 km, up to 900 m; east ~2.2 km,
up to 700 m) on top of the three existing scales, so first-person views show hills nearby and
mounts on the horizon. `make_planet_previews.py` now renders from real `xdb_camera` poses:
`03_first_person.png` (eye at terrain + 1.7 m, facing north) and `04_third_person.png`
(6 m behind the player), alongside the global, ground-level site, and strata previews.

## Bundle

`xc-deepbarron-v0.8.0-test-bundle.tar.gz` / `.zip`: full app including regenerated
`planets/`, all five `planet_previews/`, plus top-level `TESTING.md`.
