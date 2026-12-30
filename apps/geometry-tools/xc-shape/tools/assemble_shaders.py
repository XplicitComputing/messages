#!/usr/bin/env python3
"""Assemble the WebGL2 (GLSL ES 3.00) shaders from the gold-standard headers.

Mirrors loadShader() in src/gpu_implicit_render_test_3d.cpp: prepend
common/{element_types,sdfops,sdf3d,color}.h to shaders/fragment.glsl and apply
the same textual rewrites (double -> float, strip static/inline), then inject
#version 300 es + MAX_NODES. The headers are read from the common library at
build time -- never vendored or re-implemented here.

Usage: python3 tools/assemble_shaders.py [--max-nodes N] [--out DIR]
"""
import argparse, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

# same order as the desktop host's findAndReplaceAll chain
REWRITES = [
    ("unsigned short int", "uint"),
    ("static ", ""),
    ("inline ", ""),
    ("double4", "vec4"), ("double3", "vec3"), ("double2", "vec2"),
    ("double", "float"),
    ("dmat4", "mat4"), ("dmat3", "mat3"), ("dmat2", "mat2"),
]

def rewrite(text: str) -> str:
    for old, new in REWRITES:
        text = text.replace(old, new)
    return text

def es_strict_headers(text: str) -> str:
    """GLSL ES 3.00 strictness the gold headers don't need on desktop GL 4.1:
    - `mix` is a built-in in ES 3.00 and cannot be redefined; rename the
      header helper (definition + call sites) to xc_mix.
    """
    import re
    return re.sub(r"(?<![A-Za-z_])mix\(", "xc_mix(", text)

_TYPE_NAMES = {"vec2", "vec3", "vec4", "ivec2", "ivec3", "ivec4",
               "uvec2", "uvec3", "uvec4", "float", "int", "uint", "bool",
               "mat2", "mat3", "mat4"}

def floatify(text: str) -> str:
    """Convert bare integer literals to floats where ES 3.00 forbids implicit
    int->float conversion: arithmetic operands, and initializers/assignments
    to variables declared `float`. Skips preprocessor lines, comments,
    uint-suffixed literals, array indices, and case labels."""
    import re
    float_vars = set(re.findall(r"(?:^|\s)(?:const\s+)?float\s+(\w+)\s*[,;=]", text, re.M))
    out, i, n = [], 0, len(text)
    prev_sig, prev_prev = "", ""   # previous two significant tokens
    last_ident = ""                  # most recent identifier (for constructor detection)
    stmt_first = None               # first significant token of current statement
    at_line_start = True
    while i < n:
        c = text[i]
        if c == "\n":
            out.append(c); i += 1; at_line_start = True; continue
        if at_line_start and c in " \t\r":
            out.append(c); i += 1; continue
        if at_line_start and c == "#":   # preprocessor line: copy verbatim
            j = text.find("\n", i); out.append(text[i:j]); i = j; continue
        at_line_start = False
        if text.startswith("//", i):
            j = text.find("\n", i); out.append(text[i:j]); i = j; continue
        if text.startswith("/*", i):
            j = text.find("*/", i) + 2; out.append(text[i:j]); i = j; continue
        m = re.match(r"((?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)([uUfF])?", text[i:])
        if m and (c.isdigit() or c == "."):
            num, suffix = m.group(1), m.group(2)
            nxt = text[i + len(m.group(0)):].lstrip()[:1]
            convert = False
            if not suffix and "." not in num and "e" not in num.lower():  # bare integer only
                if stmt_first not in ("int", "uint"):
                    if prev_sig in "+-*/" and nxt in ") ,+-*/;":
                        convert = True      # arithmetic operand
                    elif prev_sig == "(" and (nxt in "+-*/);" or last_ident in _TYPE_NAMES):
                        convert = True      # parenthesized / constructor literal
                    elif prev_sig == "," and nxt in ") ,+-*/;" and last_ident in _TYPE_NAMES:
                        convert = True      # constructor argument (vec3(0, 1, 0))
                    elif prev_sig == "=" and nxt in "+-*/":
                        convert = True      # leading literal of a float expression
                    elif prev_sig == "=" and nxt == ";" and prev_prev in float_vars:
                        convert = True      # assignment to a float variable
            out.append(num + (".0" if convert else "") + (suffix or ""))
            i += len(m.group(0)); prev_prev, prev_sig = prev_sig, num; continue
        m = re.match(r"[A-Za-z_]\w*", text[i:])
        if m:
            out.append(m.group(0)); i += len(m.group(0))
            last_ident = m.group(0)
            if stmt_first is None: stmt_first = m.group(0)
            prev_prev, prev_sig = prev_sig, m.group(0); continue
        out.append(c)
        if not c.isspace():
            prev_prev, prev_sig = prev_sig, c
            if c in ";{}": stmt_first = None
        i += 1
    return "".join(out)

def assemble_fragment(max_nodes: int) -> str:
    parts = ["#version 300 es\n", "precision highp float;\n",
             f"#define MAX_NODES {max_nodes}u\n"]
    for name in ("element_types.h", "sdfops.h", "sdf3d.h", "color.h"):
        parts.append(es_strict_headers(rewrite((ROOT / "common" / name).read_text())))
    parts.append(rewrite((ROOT / "shaders" / "fragment.glsl").read_text()))
    return floatify("".join(parts))

def assemble_vertex() -> str:
    return "#version 300 es\nprecision highp float;\n" + rewrite(
        (ROOT / "shaders" / "vertex.glsl").read_text())

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-nodes", type=int, default=204)
    ap.add_argument("--out", default=str(ROOT / "web" / "generated"))
    args = ap.parse_args()
    out = pathlib.Path(args.out); out.mkdir(parents=True, exist_ok=True)
    (out / "fragment.glsl").write_text(assemble_fragment(args.max_nodes))
    (out / "vertex.glsl").write_text(assemble_vertex())
    print(f"assembled shaders -> {out} (MAX_NODES={args.max_nodes})")
    return 0

if __name__ == "__main__":
    sys.exit(main())
