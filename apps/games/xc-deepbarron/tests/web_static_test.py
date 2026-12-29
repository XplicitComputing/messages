#!/usr/bin/env python3
"""Static checks on the WebGL viewer: it must march the same SDF, not a private one."""
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
HTML = (APP / "web" / "index.html").read_text()
JS = (APP / "web" / "xdb_sdf.js").read_text()


def main() -> int:
    for token in ("sdfSphere", "sdfBox", "sdfCylinder", "bitSdf", "uHoleCount",
                  "for (int i = 0; i < 128", "world.json", "requestAnimationFrame"):
        if token not in HTML:
            print(f"FAIL viewer is missing {token!r} -- shader or wiring drifted from the SDF")
            return 1
    for token in ("sdfSphere", "sdfBox", "sdfCylinder", "assetSdf", "bitSdf", "netSdf"):
        if token not in JS:
            print(f"FAIL xdb_sdf.js is missing {token!r}")
            return 1
    if "xdb_sdf.js" not in HTML:
        print("FAIL viewer does not load the parity-tested JS kernel")
        return 1
    print("web_static_test: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
