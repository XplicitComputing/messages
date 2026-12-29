#!/usr/bin/env python3
"""xc-sweep — the ensemble orchestrator for XC-Messages projects.  Spec v1.0, M0 scaffold."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # package context without install

from sweep.cli import main

if __name__ == "__main__":
    # Deck-friendly bare launch: no args ⇒ show the map and exit clean (hypervisor fallback mode).
    sys.exit(main(sys.argv[1:] or ["--help"]))
