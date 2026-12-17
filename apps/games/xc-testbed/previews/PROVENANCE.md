# These are previews, not screenshots

Rendered on the CPU by `make_previews.py`, which re-implements the WebGL fragment
shader's signed-distance field, camera and lighting in numpy. They exist because this
build environment has no browser or GPU.

Trustworthy for: composition, framing, where debris lands (same physics kernel as the
browser build, parity-tested to ~1e-15).

NOT evidence that: the GLSL compiles, renders correctly on real hardware, or that the
controls feel right. Open `web/index.html` in a browser for that.
