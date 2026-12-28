#!/usr/bin/env python3
"""
make_screenshots -- generate the deck screenshots headlessly.

Every image is a capture of the app's own console output (pty + pyte via
termshot), never a re-implementation. Run from this directory:

    python3 make_screenshots.py

Outputs into ./screenshots/ (the hypervisor previews them per app).
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent.parent))          # apps/ root: termshot kit
import termshot

OUT = ROOT / "screenshots"

SHOTS = [
    ("00_hero_assess.png",
     ["python3", "xc-fatigue.py", "assess", "data/history.xco",
      "--curve", "data/sn_curve.xco", "--su", "900MPa"],
     "python3 xc-fatigue.py assess data/history.xco --curve data/sn_curve.xco \\\n     --su 900MPa"),
    ("01_rainflow.png",
     ["python3", "xc-fatigue.py", "rainflow", "data/history.xco"],
     "python3 xc-fatigue.py rainflow data/history.xco"),
    ("02_info.png",
     ["python3", "xc-fatigue.py", "info", "data/history.xco"],
     "python3 xc-fatigue.py info data/history.xco"),
]


def main():
    subprocess.run([sys.executable, str(ROOT / "make_sample_data.py"), str(ROOT / "data")],
                   check=True, capture_output=True)
    for name, argv, echoed in SHOTS:
        shot = termshot.capture(argv, cwd=ROOT)
        path = termshot.render(shot, OUT / name, title="xc-fatigue",
                               command=echoed)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
