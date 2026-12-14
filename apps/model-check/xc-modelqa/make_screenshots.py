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
    ("00_hero_check_broken.png",
     ["python3", "xc-modelqa.py", "check", "data/broken_system.xcs"],
     "python3 xc-modelqa.py check data/broken_system.xcs"),
    ("01_check_clean.png",
     ["python3", "xc-modelqa.py", "check", "data/clean_system.xcs"],
     "python3 xc-modelqa.py check data/clean_system.xcs"),
    ("02_demo.png",
     ["python3", "xc-modelqa.py", "demo"],
     "python3 xc-modelqa.py demo"),
]


def main():
    for name, argv, echoed in SHOTS:
        shot = termshot.capture(argv, cwd=ROOT)
        path = termshot.render(shot, OUT / name, title="xc-modelqa",
                               command=echoed)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
