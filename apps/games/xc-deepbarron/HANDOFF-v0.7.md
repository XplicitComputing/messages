# Handoff v0.7 -- demo planet from xc-world, strata, cameras

Written 2026-12-27 on top of HANDOFF-v0.6.md. `./tests/run_tests.sh` green before and after.

## Demo planet (`xdb_planet.py`, `xc-deepbarron.py planet`)

Self-contained generator emitting an xc-world-compatible Topology (NODE1 centres +
ShapeParams, SMOOTH_UNION/DIFFERENCE tree) with **18 leaves** -- under the 20-primitive
budget -- at diameter 6e6 m: base sphere, 4 continent blobs, 6 mountain spheres,
crater + torus rim, 3-cutter canyon, 2 boulders. Deterministic in seed; loads through
`xdb_excavate.PlanetField`. Package lands in `planets/<seed>/` (.xcg + JSON provenance).
Planet-scale only by design: terrain down to 100 m lives in `SiteField`, a tangent-plane
heightfield (three closed-form scales: ~4 km/90 m, ~800 m/22 m, ~150 m/4 m) anchored on
a continent.

## Strata, temperature, pressure

`PlanetProfile`: regolith 0-5 m (inside the 1-10 m top layer), weathered rock 5-40,
ore-bearing 40-120, deep basalt 120-400, mantle below. Temperature = surface + 30 K/km;
pressure is the lithostatic integral over layer densities (hand-checked at 5 m). Digs can
price mass by layer via `excavate(density_fn=profile.density_at)`.

## Water decision

The sea-level sphere stays an analytic water surface (site up = 0). Drilling from above
the waterline needs no rig; submerged mouths are refused without one (`SiteField.can_dig`)
and allowed with a rig -- deep seas are drillable, gated by logistics rather than banned.
Movement in water is slowed, not blocked (`xdb_camera`).

## Cameras (`xdb_camera.py`, WebGL presets G/S/F)

First person (eye 1.7 m above terrain), third person (6 m behind, looking at the player so
equipment stays framed), global (2.2 radii from planet centre). Pure functions of
(player, site); switching never moves the player. The WebGL viewer gained matching presets.

## Previews (`make_planet_previews.py` -> `planet_previews/`)

Global view sphere-traces the demo planet in radius-normalised coordinates with xc-world's
shading model: min(terrain, water sphere) composite, tetrahedron normals, elevation biome
ramp, Lambert + ambient, 4-tap distance AO, Blinn specular, hashed starfield. Site view is
ground-level over the heightfield minus a drill-bit hole (safety factor 0.8). Plus a strata
profile chart of T and P against depth.

## Bundle

`xc-deepbarron-v0.7.0-test-bundle.tar.gz` / `.zip`: full app including `planets/`,
`planet_previews/`, `previews/`, `screenshots/`, plus top-level `TESTING.md`.

## Still open

Site digging is still a heightfield model, not yet promoted into the ledger sim loop;
first/third-person play in the browser is camera presets only (no WASD movement wired to
the shader yet); rig construction as a ledger operation is specified by `can_dig` but not
yet built. Server hosting (M6) unchanged.
