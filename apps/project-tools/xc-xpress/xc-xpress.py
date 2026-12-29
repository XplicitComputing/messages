#!/usr/bin/env python3
"""xc-xpress — assemble reports from a system (and its subsystems') setup and data.

    xc-xpress.py info      <root.xcs|dir>
    xc-xpress.py build     <root> --out _reports/<name> [--format text,markdown,html]
    xc-xpress.py check     <bundle-dir>
    xc-xpress.py diff      <bundle-a> <bundle-b>
    xc-xpress.py demo

Exit codes: 0 Complete, 3 Warning, anything else Error. Bare launch runs demo.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

from xpress.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["demo"]))
