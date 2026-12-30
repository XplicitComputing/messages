#!/usr/bin/env python3
"""xc-crosstalk entry point -- coupling integrity gate for XC-Messages trees.

    python3 xc-crosstalk.py check <project> [--standard strict|relaxed]
    python3 xc-crosstalk.py add  <project> --guided
    python3 xc-crosstalk.py show <project> <coupling>
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from crosstalk.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
