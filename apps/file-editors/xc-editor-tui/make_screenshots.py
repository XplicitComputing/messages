#!/usr/bin/env python3
"""
make_screenshots -- generate the deck screenshots headlessly.

The TUI is a curses app, so every image is its live screen state: the app
runs under a pseudo-terminal, pyte emulates the redraws, and termshot lays
the buffer out as a PNG. Keys are scripted per shot (navigate, help).
Run from this directory:

    python3 make_screenshots.py

Outputs into ./screenshots/ (the hypervisor previews them per app).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent.parent))          # apps/ root: termshot kit
import termshot

OUT = ROOT / "screenshots"
COLS, ROWS = 128, 36
# open a real mesh from a sibling app; cwd keeps the title bar clean and the
# generated bindings stay importable through PYTHONPATH
MESH_DIR = ROOT.parent.parent / "mesh-check" / "xc-meshqa" / "data"
ENV = {"PYTHONPATH": str(ROOT)}
DOWN = b"\x1b[B"

SHOTS = [
    ("00_hero_topology.png", (),
     "python3 xc-editor-tui.py grid_hex.xcg"),
    ("01_nested_nodes.png", ((DOWN * 7 + b"\r", 1.2),),
     "python3 xc-editor-tui.py grid_hex.xcg   # ↓×7 Enter → nodes"),
    ("02_help.png", ((b"?", 1.0),),
     "python3 xc-editor-tui.py grid_hex.xcg   # ? → help"),
]


def main():
    for name, keys, echoed in SHOTS:
        shot = termshot.capture(
            ["python3", str(ROOT / "xc-editor-tui.py"), "grid_hex.xcg"],
            cwd=MESH_DIR, env=ENV, cols=COLS, rows=ROWS, keys=keys)
        path = termshot.render(shot, OUT / name, title="xc-editor-tui",
                               command=echoed, trim=False)
        print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
