// xdb_site.js -- FP64 mirror of the smooth SiteField terrain terms (xdb_planet.py).
//
// Parity contract: tests/explorer_parity_test.py evaluates height() here and in Python
// at identical points and requires exact agreement. Scope is deliberately the smooth
// trig + ridge terms only; the fbm detail layer uses an integer lattice hash that GLSL
// cannot mirror exactly, so it stays render-side (see make_planet_previews._heightfield_sdf).
(function (global) {
  "use strict";

  const BASE_ELEVATION_M = 60.0;   // matches SiteField default base_elevation_m

  function height(east, north) {
    const large = 90.0 * Math.sin(east / 4000.0) * Math.cos(north / 3500.0 - 0.7);
    const medium = 22.0 * Math.abs(Math.sin(east / 800.0 + 0.4))
                        * Math.cos(north / 900.0 + 1.9);
    const small = 4.0 * Math.sin(east / 150.0) * Math.cos(north / 170.0 + 2.1);
    const northRidge = 900.0 * Math.exp(-Math.pow((north - 1800.0) / 600.0, 2))
                          * (0.7 + 0.3 * Math.sin(east / 900.0));
    const eastRidge = 700.0 * Math.exp(-Math.pow((east - 2200.0) / 550.0, 2))
                         * (0.7 + 0.3 * Math.cos(north / 800.0));
    return BASE_ELEVATION_M + large + medium + small + northRidge + eastRidge;
  }

  const api = { height, BASE_ELEVATION_M };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  global.XdbSite = api;
})(typeof window !== "undefined" ? window : globalThis);
