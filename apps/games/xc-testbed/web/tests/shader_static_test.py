"""Static checks on the WebGL shader and inline game script (no GPU needed).

A browser is not available in CI, so this verifies what can be verified without one: that
the JavaScript parses, and that the GLSL keeps to constructs WebGL 1.0 accepts -- notably a
literal ray-march loop bound, which the spec requires.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WEB  = os.path.normpath(os.path.join(HERE, ".."))
MAX_BODIES = 8


def main():
    html = open(os.path.join(WEB, "index.html")).read()
    blocks = re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', html, re.S)
    if not blocks:
        print("  [FAIL] no inline script found in index.html")
        return 1
    js = blocks[-1]

    # 1. the game script must parse as JavaScript
    tmp = os.path.join(WEB, "_syntax_check.js")
    with open(tmp, "w") as fh:
        fh.write(js)
    proc = subprocess.run(["node", "--check", tmp], capture_output=True, text=True)
    os.remove(tmp)
    ok = proc.returncode == 0
    print(f"  [{'PASS' if ok else 'FAIL'}] inline game script parses (node --check)")
    if not ok:
        print(proc.stderr[:400])

    # 2. the fragment shader must be WebGL1-legal after template interpolation
    m = re.search(r"const FRAG = `(.*?)`;", js, re.S)
    if not m:
        print("  [FAIL] FRAG shader source not found")
        return 1
    raw = m.group(1)
    glsl = raw.replace("${MAX_BODIES}", str(MAX_BODIES))
    flat = re.sub(r"\s+", " ", glsl)          # whitespace-insensitive matching

    checks = {
        "precision qualifier declared":       "precision highp float;" in flat,
        f"body uniform array sized [{MAX_BODIES}]":
            f"uniform vec4 u_bodies[{MAX_BODIES}];" in flat,
        "ray-march loop bound is a literal":  f"i < {MAX_BODIES}" in flat and "${" not in glsl,
        "fragment colour written":            "gl_FragColor" in flat,
        "braces balanced":                    raw.count("{") == raw.count("}"),
        "no WebGL2-only syntax":              "in vec" not in flat and "texture(" not in flat,
    }
    for name, good in checks.items():
        print(f"  [{'PASS' if good else 'FAIL'}] {name}")
        ok = ok and good

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
