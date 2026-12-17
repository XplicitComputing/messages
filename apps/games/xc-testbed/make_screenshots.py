#!/usr/bin/env python3
"""
make_screenshots -- generate deck screenshots headlessly.

Following the convention used by xc-fieldlab and friends: every image here is a capture of
this app's own console output (pty + pyte via termshot), never a re-implementation. Run from
this directory:

    python3 make_screenshots.py

Outputs into ./screenshots/ (the hypervisor previews them per app).

The WebGL test cell cannot be captured this way -- it needs a real browser with a GPU, which
CI does not have. See previews/ for CPU re-renders of the same scene, clearly labelled as such.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent.parent))          # apps/ root: termshot kit
import termshot

OUT = ROOT / "screenshots"

SHOTS = [
    ("00_hero_demo.png",
     ["python3", "xc-testbed.py", "--reference", "ref_geometry.xcg"],
     "python3 xc-testbed.py --reference ref_geometry.xcg"),
    ("01_doctor.png",
     ["python3", "xc-testbed.py", "--doctor"],
     "python3 xc-testbed.py --doctor"),
    ("02_warning_status.png",
     ["python3", "xc-testbed.py"],
     "python3 xc-testbed.py        # unresolved reference -> Status Warning (exit 3)"),
]


def main():
    OUT.mkdir(exist_ok=True)
    for name, argv, echoed in SHOTS:
        shot = termshot.capture(argv, cwd=ROOT)
        path = termshot.render(shot, OUT / name, title="xc-testbed", command=echoed)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
