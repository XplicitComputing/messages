#!/usr/bin/env python3
"""Generate the deterministic synthetic fixture tree used by tests and demo."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "bindings" / "python"))

from xpress.sample import build_sample_tree  # noqa: E402

if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data") / "Demo"
    print(f"wrote sample tree at {build_sample_tree(out)}")
