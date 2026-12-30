#!/usr/bin/env python3
"""Static checks on the surface explorer: it must stand on the planet field itself.

The explorer evaluates the same xc-world shape tree as index.html (via
xdb_planet_kernel.js in a camera-relative metre frame), with hash-instanced rock and
shrub props. A heightfield-only renderer is exactly what this rewrite removed.
"""
import re
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
HTML = (APP / "web" / "explorer.html").read_text()
KERNEL = (APP / "web" / "xdb_planet_kernel.js").read_text()


def balanced(source: str, label: str) -> bool:
    """Braces and parens must balance -- a missing closing brace once shipped as a shader
    that never compiled, leaving the HUD on 'loading terrain kernel' forever."""
    for open_ch, close_ch in (("{", "}"), ("(", ")")):
        if source.count(open_ch) != source.count(close_ch):
            print(f"FAIL {label}: unbalanced {open_ch}{close_ch} "
                  f"({source.count(open_ch)} vs {source.count(close_ch)})")
            return False
    return True


def main() -> int:
    for token in ('src="xdb_planet_data.js"', 'src="xdb_planet_kernel.js"',
                  "${XdbPlanetKernel.PLANET_GLSL}", "uploadPlanetUniforms",
                  "uLeafRel", "propSdf", "surfaceRadius", "requestPointerLock",
                  "mode === \"first\"", "THIRD_DISTANCE_M"):
        if token not in HTML:
            print(f"FAIL explorer is missing {token!r}")
            return 1
    for banned in ("xdb_site.js", "XdbSite.height", "siteHeight"):
        if banned in HTML:
            print(f"FAIL explorer still uses {banned!r} -- the heightfield model is gone; "
                  "the surface must come from the planet tree")
            return 1
    for token in ("mapTree", "planetAlbedo", "shadePlanet", "surfaceRadius"):
        if token not in KERNEL:
            print(f"FAIL xdb_planet_kernel.js is missing {token!r}")
            return 1
    # every GLSL source the page compiles must be brace-balanced, kernel chunk included
    for label, source in (("VERT", re.search(r"const VERT = `([^`]*)`", HTML, re.S).group(1)),
                          ("FRAG", re.search(r"const FRAG = `([^`]*)`", HTML, re.S).group(1)),
                          ("PLANET_GLSL",
                           re.search(r"const PLANET_GLSL = `([^`]*)`", KERNEL, re.S).group(1))):
        if not balanced(source, label):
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
