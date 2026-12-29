#!/usr/bin/env python3
"""
make_screenshots -- generate the deck screenshots headlessly.

Every image is a capture of the app's own console output (pty + pyte via
termshot), never a re-implementation. The review shots run in --offline
mode: deterministic gates only, no LLM endpoint required. Run from this
directory:

    python3 make_screenshots.py

Outputs into ./screenshots/ (the hypervisor previews them per app).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent.parent))          # apps/ root: termshot kit
import termshot

OUT = ROOT / "screenshots"

# (filename, argv, echoed command, capture options) -- the brief is a
# 112-line JSON document; head windows it to the schema context that matters
SHOTS = [
    ("00_hero_review_partial.png",
     ["python3", "xc-copilot.py", "review", "--offline",
      "data/plate_flow_partial.xcs"],
     "python3 xc-copilot.py review --offline data/plate_flow_partial.xcs", {}),
    ("01_brief.png",
     ["/bin/sh", "-c",
      "python3 xc-copilot.py brief data/plate_flow_complete.xcs | sed -n 1,50p"],
     "python3 xc-copilot.py brief data/plate_flow_complete.xcs | sed -n 1,50p",
     {"rows": 56}),
    ("02_review_twin_project.png",
     ["python3", "xc-copilot.py", "review", "--offline", "data/twin_project"],
     "python3 xc-copilot.py review --offline data/twin_project", {}),
]


def main():
    for name, argv, echoed, opts in SHOTS:
        shot = termshot.capture(argv, cwd=ROOT, **opts)
        path = termshot.render(shot, OUT / name, title="xc-copilot",
                               command=echoed)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
