#!/usr/bin/env python3
"""Build the demo refinement family used by tests and deck screenshots.

Three levels of the flat unit square at 8/16/32 cells per side, carrying phi = 1 + x^2
whose surface integral is exactly 4/3 -- so a correct pipeline must report p ~ 2 and
extrapolate nearer the truth than any single level. Deterministic: identical bytes every
run, which keeps evidence study ids stable across machines.

    python3 make_sample_data.py [output-dir]        default: data/demo_family
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from tests.make_family import build_family, exact_integral   # noqa: E402


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else HERE / "data" / "demo_family"
    paths = build_family(out)
    print(f"wrote {len(paths)} refinement levels under {out}")
    for p in paths:
        print(f"  {p}")
    print(f"exact integral of the fixture field = {exact_integral():.12f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
