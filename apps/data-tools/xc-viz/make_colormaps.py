#!/usr/bin/env python3
"""
make_colormaps -- sample the app's color maps into web/js/colormaps.js.

The frontend is zero-dependency, so the LUTs are baked data rather than a
matplotlib import at runtime: this tool samples every CMAPS entry (xcviz.api)
at 256 uniform steps and writes them as base64 uint8 RGB triples with full
provenance. Regenerate only when the map list or sampling changes:

    python3 make_colormaps.py        # requires matplotlib (build-time only)
"""
import base64
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)

from xcviz.api import CMAPS, DEFAULT_CMAP   # single source of the map list

OUT = os.path.join(_ROOT, "web", "js", "colormaps.js")
N = 256


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    maps = {}
    for name in CMAPS:
        cmap = plt.get_cmap(name)
        t = np.linspace(0.0, 1.0, N)
        rgb = (cmap(t)[:, :3] * 255.0).round().astype(np.uint8)   # [0,255] per channel
        maps[name] = base64.b64encode(rgb.tobytes()).decode()

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fout:
        fout.write("// colormaps -- baked color-map LUTs (GENERATED DATA; do not edit).\n"
                   "//\n"
                   "// Sampled from matplotlib at 256 uniform steps by make_colormaps.py;\n"
                   f"// regenerate with `python3 make_colormaps.py`. Default map: {DEFAULT_CMAP}.\n"
                   "// Each entry is base64 of N*3 uint8 RGB bytes, t = i/(N-1) ascending.\n\n")
        fout.write(f"export const LUT_SIZE = {N};\n")
        fout.write(f"export const DEFAULT_CMAP = {DEFAULT_CMAP!r};\n")
        fout.write("export const CMAP_B64 = {\n")
        for name in CMAPS:
            fout.write(f"    {name}: \"{maps[name]}\",\n")
        fout.write("};\n")
    print(f"wrote {os.path.relpath(OUT, _ROOT)} "
          f"({len(CMAPS)} maps x {N} samples)")


if __name__ == "__main__":
    main()
