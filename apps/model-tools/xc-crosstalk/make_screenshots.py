#!/usr/bin/env python3
"""Regenerate screenshots/ from the app's own output (never a re-implementation).

Runs terminal commands under a pty, emulates the screen with pyte, and lays the
buffer out as a dark-panel PNG in the deck palette. Requires: pyte, Pillow.

    python3 make_screenshots.py
"""
from __future__ import annotations

import os
import pty
import select
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "screenshots"
COLS, ROWS = 100, 28
BG, FG, DIM = (16, 20, 28), (220, 228, 240), (130, 145, 165)

SHOTS = [
    ("01-info.png", ["info", "data/FSI_Demo"]),
    ("02-check.png", ["check", "data/FSI_Demo"]),
    ("03-show.png", ["show", "data/FSI_Demo", "wall-heat"]),
    ("04-regions.png", ["regions", "data/FSI_Demo", "Fluid"]),
    ("05-score.png", ["score", "data/FSI_Demo"]),
]


def run_pty(argv: list[str]) -> str:
    import pyte
    screen = pyte.Screen(COLS, ROWS)
    stream = pyte.Stream(screen)
    master, slave = pty.openpty()
    proc = subprocess.Popen([sys.executable, str(ROOT / "xc-crosstalk.py"), *argv],
                            stdin=subprocess.DEVNULL, stdout=slave,
                            stderr=slave, cwd=ROOT, close_fds=True)
    os.close(slave)
    while True:
        ready, _, _ = select.select([master], [], [], 5.0)
        if not ready:
            break
        try:
            chunk = os.read(master, 65536)
        except OSError:
            break
        if not chunk:
            break
        stream.feed(chunk.decode("utf-8", errors="replace"))
    proc.wait()
    os.close(master)
    return "\n".join(screen.display).rstrip()


def render(text: str, dest: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 15)
    except OSError:
        font = ImageFont.load_default()
    lines = text.splitlines() or [""]
    pad, lh = 14, 20
    img = Image.new("RGB", (COLS * 9 + 2 * pad, len(lines) * lh + 2 * pad), BG)
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((pad, pad + i * lh), line.rstrip(), font=font, fill=FG)
    img.save(dest)


def main() -> int:
    OUT.mkdir(exist_ok=True)
    for name, argv in SHOTS:
        render(run_pty(argv), OUT / name)
        print(f"wrote screenshots/{name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
