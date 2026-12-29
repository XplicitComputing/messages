#!/usr/bin/env python3
"""Static checks on the surface explorer: wiring, kernel reference and JS syntax."""
import re
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
HTML = (APP / "web" / "explorer.html").read_text()
JS_KERNEL = (APP / "web" / "xdb_site.js").read_text()


def main() -> int:
    for token in ('src="xdb_site.js"', "XdbSite.height", "requestPointerLock",
                  "mode === \"first\"", "THIRD_DISTANCE_M", "hazeColor"):
        if token not in HTML:
            print(f"FAIL explorer is missing {token!r}")
            return 1
    for token in ("function height", "BASE_ELEVATION_M = 60.0", "northRidge", "eastRidge"):
        if token not in JS_KERNEL:
            print(f"FAIL xdb_site.js is missing {token!r}")
            return 1
    # the shader must trace the same corrected heightfield, not a raw vertical difference
    for token in ("sqrt(1.0 + gx * gx", "map(p)", "toneMap"):
        if token not in HTML:
            print(f"FAIL explorer shader is missing {token!r}")
            return 1
    script = re.findall(r"<script>(.*?)</script>", HTML, re.S)[-1]
    tmp = Path("/tmp/_explorer_syntax_check.js")
    tmp.write_text(script)
    result = subprocess.run(["node", "--check", str(tmp)], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"FAIL explorer JS syntax: {result.stderr.strip()[:200]}")
        return 1
    tmp.unlink(missing_ok=True)
    print("explorer_static_test: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
