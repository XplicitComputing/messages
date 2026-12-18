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

# (filename, argv, echoed command line) -- hero first; the deck sorts by name
SHOTS = [
    ("00_hero_check_warp.png",
     ["python3", "xc-meshqa.py", "check", "data/warp_hex.xcg",
      "--jacobian", "0.9", "--warp-deg", "15"],
     "python3 xc-meshqa.py check data/warp_hex.xcg --jacobian 0.9 --warp-deg 15"),
    ("01_check_disconnected.png",
     ["python3", "xc-meshqa.py", "check", "data/disconnected.xcg"],
     "python3 xc-meshqa.py check data/disconnected.xcg"),
    ("02_check_nonmanifold.png",
     ["python3", "xc-meshqa.py", "check", "data/nonmanifold.xcg"],
     "python3 xc-meshqa.py check data/nonmanifold.xcg"),
    ("03_info_grid.png",
     ["python3", "xc-meshqa.py", "info", "data/grid_hex.xcg"],
     "python3 xc-meshqa.py info data/grid_hex.xcg"),
]


def main():
    for name, argv, echoed in SHOTS:
        shot = termshot.capture(argv, cwd=ROOT)
        path = termshot.render(shot, OUT / name, title="xc-meshqa",
                               command=echoed)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
