#!/usr/bin/env python3
"""make_screenshots — generate the deck screenshots headlessly.

Every image is a capture of the app's own console output (pty + pyte via the shared
termshot kit), never a re-implementation.  Run from this directory inside a messages checkout:

    cd apps/<category>/xc-sweep && python3 make_screenshots.py

Outputs into ./screenshots/ (the hypervisor previews them per app, hero first by name).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent.parent))          # apps/ root: termshot kit lives there
try:
    import termshot
except ImportError:
    sys.exit("termshot kit not found — run inside a messages checkout (apps/ must contain termshot.py)")

OUT = ROOT / "screenshots"

# (filename, argv, echoed command, capture options) — hero first by name order.
SHOTS = [
    ("00_hero_help.png",
     ["python3", "xc-sweep.py", "--help"],
     "python3 xc-sweep.py --help", {}),
    ("01_suite_record.png",
     ["/bin/sh", "-c", "bash tests/run_tests.sh | tail -n 24"],
     "bash tests/run_tests.sh | tail -n 24", {"rows": 56}),
    # M5: hero demo arc shot lands with a self-contained data/ fixture (like xc-copilot's
    # plate_flow files) so the capture never depends on an external Demo4a checkout.
]


def main():
    OUT.mkdir(exist_ok=True)
    for name, argv, echoed, opts in SHOTS:
        shot = termshot.capture(argv, cwd=ROOT, **opts)
        path = termshot.render(shot, OUT / name, title="xc-sweep", command=echoed)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
