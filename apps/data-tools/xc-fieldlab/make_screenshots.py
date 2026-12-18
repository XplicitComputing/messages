#!/usr/bin/env python3
"""
make_screenshots -- generate the deck screenshots headlessly.

Every image is a capture of the app's own console output (pty + pyte via
termshot), never a re-implementation. Run from this directory:

    python3 make_screenshots.py

Outputs into ./screenshots/ (the hypervisor previews them per app).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent.parent))          # apps/ root: termshot kit
import termshot

OUT = ROOT / "screenshots"

SHOTS = [
    ("00_hero_flux.png",
     ["python3", "xc-fieldlab.py", "flux", "data/uniform_v.xco",
      "--mesh", "data/cube_hex.xcg"],
     "python3 xc-fieldlab.py flux data/uniform_v.xco --mesh data/cube_hex.xcg"),
    ("01_stats.png",
     ["python3", "xc-fieldlab.py", "stats", "data/linear_T.xco"],
     "python3 xc-fieldlab.py stats data/linear_T.xco"),
    ("02_gradient.png",
     ["python3", "xc-fieldlab.py", "gradient", "data/linear_T.xco",
      "--mesh", "data/cube_hex.xcg"],
     "python3 xc-fieldlab.py gradient data/linear_T.xco --mesh data/cube_hex.xcg"),
    ("03_divcurl.png",
     ["python3", "xc-fieldlab.py", "divcurl", "data/rotation_v.xco",
      "--mesh", "data/cube_hex.xcg"],
     "python3 xc-fieldlab.py divcurl data/rotation_v.xco --mesh data/cube_hex.xcg"),
    ("04_slice.png",
     ["python3", "xc-fieldlab.py", "slice", "data/linear_T.xco",
      "--mesh", "data/cube_hex.xcg", "--center", "0.5,0.5,0.5",
      "--normal", "1,0,0"],
     "python3 xc-fieldlab.py slice data/linear_T.xco --mesh data/cube_hex.xcg \\\n     --center 0.5,0.5,0.5 --normal 1,0,0"),
]


def main():
    for name, argv, echoed in SHOTS:
        shot = termshot.capture(argv, cwd=ROOT)
        path = termshot.render(shot, OUT / name, title="xc-fieldlab",
                               command=echoed)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
