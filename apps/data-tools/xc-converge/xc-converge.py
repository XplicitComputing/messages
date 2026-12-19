#!/usr/bin/env python3
"""xc-converge -- the post-solve verification gate for XC-Messages projects.

    xc-converge.py inspect   <project>                     what is in the tree
    xc-converge.py audit     <project>                     units, topology, provenance findings
    xc-converge.py keys      <project>                     property-key dimensional validation
    xc-converge.py qoi       <project> [--system NAME]     reduce a field, dimensions tracked
    xc-converge.py study     --qoi KEY <runs...>           convergence: order, GCI, verdicts
    xc-converge.py validate  --qoi KEY --reference ref.xco comparison error vs uncertainty band
    xc-converge.py evidence  [project] [--verify rec.json] list / verify records in the tree
    xc-converge.py config    [--file a.cfg|--from-xc s.xcs][--to-xc out.xcs]

Exit codes follow platform Status semantics as every AHI app reports them:
0 Complete (green in the deck), 3 Warning, anything else Error. Records carry the full
enumeration, where a clean run is Complete (21). Configuration uses the platform's flat
*.cfg dialect; command-line flags always win over file values.

It solves no physics. Heavy numerics stay with xcompute-server / xcompute-client.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))            # the package lives beside this entry script

from converge.cli import main            # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
