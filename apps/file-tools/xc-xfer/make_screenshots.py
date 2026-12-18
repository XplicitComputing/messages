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

# the round-trip shot chains export+import through one shell line so the
# transcript reads like a terminal session
ROUNDTRIP = ("python3 xc-xfer.py to-vtu data/ref.xcg -o out.vtu && "
             "python3 xc-xfer.py from-vtu out.vtu -o out.xcg")

SHOTS = [
    ("00_hero_info_vtu.png",
     ["python3", "xc-xfer.py", "info", "data/ref.vtu"],
     "python3 xc-xfer.py info data/ref.vtu"),
    ("01_roundtrip_vtu.png",
     ["/bin/sh", "-c", ROUNDTRIP],
     ROUNDTRIP),
    ("02_demo.png",
     ["python3", "xc-xfer.py", "demo", "test_runs/demo_out"],
     "python3 xc-xfer.py demo test_runs/demo_out"),
]


def main():
    for name, argv, echoed in SHOTS:
        shot = termshot.capture(argv, cwd=ROOT)
        path = termshot.render(shot, OUT / name, title="xc-xfer",
                               command=echoed)
        print(f"wrote {path.relative_to(ROOT)}")
    # shots leave their artifacts behind; keep the tree clean
    import shutil
    for junk in ("out.vtu", "out.xcg"):
        (ROOT / junk).unlink(missing_ok=True)
    shutil.rmtree(ROOT / "test_runs" / "demo_out", ignore_errors=True)


if __name__ == "__main__":
    main()
