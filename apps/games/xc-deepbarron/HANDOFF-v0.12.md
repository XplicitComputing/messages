# Handoff v0.12 -- explorable surface, horizon-haze fix, 300 K+ profile

Written 2026-12-28 on top of HANDOFF-v0.11.md.

## How to explore the surface (the demo question)

Open `web/explorer.html` directly in a browser (no server needed -- it fetches nothing), or serve
the app directory (`python3 -m http.server`) and visit `/web/explorer.html`. Click to capture the
mouse; **WASD** moves, mouse looks, **Q/E** turn without pointer lock, **V** toggles first/third
person (poses mirror `xdb_camera.py`: eye 1.7 m above terrain; third person 6 m behind looking at
the player). The shader sphere-traces the smooth SiteField heightfield with the same Lipschitz
correction as the Python previews, plus IQ-style sky, light-grey horizon haze, water plane and
tone mapping. Terrain kernel parity is pinned by `tests/explorer_parity_test.py` (worst deviation
5.7e-14 over 204 points; not bit-exact because `Math.pow(x,2)` vs Python `x**2` differ by an ulp).
Scope note: the explorer mirrors the smooth trig+ridge terms only -- the fbm detail layer uses an
integer lattice hash GLSL cannot reproduce exactly, so it stays render-side.

## The "blue sky parsing foreground/mountains": measured again

Tracked closest approach per ray during marching before changing anything: **no miss ray ever
comes within 10 m of the surface** in this scene (checked at thresholds 0.1/0.5/2/10 m and a
3x-pixel-footprint adaptive bound -- all zero). Grazing near-misses therefore do not exist here;
the artifact was miss rays rendering *pure saturated sky* at the horizon where real atmosphere is
misty. Fix: blend misses toward `HAZE` (light grey, deliberately not blue) by proximity to
rd.y=0 (`exp(-|rd.y|*6)*0.85`). Measured effect on the horizon band: blue-sky pixels dropped from
~17% to **1.6-3.6%**, misty-grey rose to **38-45%**.

## Temperature profile rebased per request

`PlanetProfile`: surface_temp_k 288.15 -> **300.0** (roughly 300 K on the surface as asked) and
geothermal_gradient 0.03 -> **0.40 K/m**, so temperature exceeds **450 K by ~376 m depth**
(460 K at 400 m). Interpretation note: "increase by a 100K constant" cannot mean a flat +100
offset (that would put the surface at ~388 K, contradicting "roughly 300 K on surface"); the
consistent reading is a rebased profile hitting both stated targets. This gradient is far above
terrestrial geophysics (~30 K/km) and is declared data in `physical_constants`, tunable per world.
Self-check updated to assert T(100 m) = 340 K exactly.

## Bundle

`xc-deepbarron-v0.12.0-test-bundle.tar.gz` / `.zip`: full app including the explorer, regenerated
previews (all six fresh), plus TESTING.md with run instructions.
