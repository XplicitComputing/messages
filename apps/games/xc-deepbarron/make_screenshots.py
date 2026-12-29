#!/usr/bin/env python3
"""make_screenshots -- generate deck previews headlessly.

Following the convention used across apps/: every image is a capture of this app's own console output
(pty + pyte via termshot), never a re-implementation. Run from this directory:

    python3 make_screenshots.py

Outputs into ./screenshots/ (hero first by name order, which is how the hypervisor picks its preview).
The WebGL world cannot be captured this way -- it needs a browser with a GPU; when M5 lands, its shots
will come from there and be labelled as such.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent.parent))          # apps/ root: the shared termshot kit
import termshot                                       # noqa: E402

OUT = ROOT / "screenshots"

SHOTS = [
    ("00_hero_ledger.png",
     ["python3", "xc-deepbarron.py", "sim", "--ticks", "16", "--seed", "7"],
     "xc-deepbarron: a closed economy where mining costs what refinement costs"),
    ("01_world_zones.png",
     ["python3", "xc-deepbarron.py", "world", "--seed", "7"],
     "xc-deepbarron: an SDF asset with zones minted from its digest and a seed"),
    ("02_sun_rotation.png",
     ["python3", "xc-deepbarron.py", "sun"],
     "xc-deepbarron: day and night computed from rotation, not scheduled"),
    ("03_night_refusal.png",
     ["python3", "xc-deepbarron.py", "sim", "--ticks", "762", "--seed", "7"],
     "xc-deepbarron: past the terminator a dig the site cannot pay for is refused whole"),
    ("04_conservation_audit.png",
     ["python3", "tests/tamper_check.py"],
     "xc-deepbarron: a kilogram that appears from nowhere is an error exit"),
    ("05_excavation.png",
     ["python3", "xc-deepbarron.py", "dig"],
     "xc-deepbarron: digs are drill-bit SDFs subtracted from the planet field"),
]


def main() -> int:
    OUT.mkdir(exist_ok=True)
    # a renamed shot would otherwise linger and be picked up by the deck as if it were current
    wanted = {name for name, _, _ in SHOTS}
    for stale in sorted(OUT.glob("*.png")):
        if stale.name not in wanted:
            stale.unlink()
            print(f"removed stale {stale.name}")
    for name, command, title in SHOTS:
        shot = termshot.capture(command, cwd=str(ROOT))
        target = OUT / name
        termshot.render(shot, str(target), title=title, command=" ".join(command))
        print(f"wrote {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())