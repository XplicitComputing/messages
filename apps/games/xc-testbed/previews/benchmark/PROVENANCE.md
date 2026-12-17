# Benchmark images: what these are

Rendered by `make_benchmark_shots.py` with a **projected-billboard** renderer, because
the in-game SDF sphere tracer costs O(pixels x bodies) per march step and cannot be
evaluated at benchmark scale outside a GPU.

* Ground: analytic ray/plane intersection with the shader's grid pattern -- O(pixels).
* Bodies: projected to screen space, drawn far-to-near as discs or single pixels --
  O(N log N). Projection algebra matches the shader (ux = 1.6*b/a, radius 1.6*(r/d)*H).
* Bodies are shown at rest in their release layout, not mid-integration.
* The overlay reports measured kernel cost for that element count -- that is the figure
  that differs between cases; the picture illustrates scale, not simulation state.

Not evidence that the GLSL renders correctly on real hardware. See ../PROVENANCE.md.
