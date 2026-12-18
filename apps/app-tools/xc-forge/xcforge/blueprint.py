"""
xcforge.blueprint -- the deterministic app skeleton, rendered from a spec.

The blueprint is the anvil: everything structural about a generated app lives
here as templates, so correctness never depends on the LLM. Creative slots
(tagline, overview, extra tests) are filled by llm.propose_slots when a server
is available and fall back to spec-provided or template defaults otherwise.
Templates substitute @@TOKEN@@ markers -- chosen over str.format/f-strings so
generated Python (braces) and shell ($vars) pass through untouched.

Every generated app is self-contained in the house layout: entry script,
package, vendored schema/ + bindings/python/, tests/, make_sample_data.py,
README.md (whose first heading the hypervisor parses into its deck card).
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import textwrap
from pathlib import Path

FORGE_HOME = Path(__file__).resolve().parents[1]   # xc-forge app directory

# default help strings for the built-in commands (house voice)
BUILTIN_HELP = {
    "info": "Vector64 field summary (name, units, components, bounds)",
    "stats": "extrema and moments of a vector field",
    "demo": "generate sample data and run the full round trip",
}


def _fill(template: str, mapping: dict[str, str]) -> str:
    """Substitute every @@TOKEN@@ in template; an unfilled token is a bug, loudly."""
    for key, value in mapping.items():
        template = template.replace("@@" + key + "@@", value)
    leftover = re.findall(r"@@[A-Z_]+@@", template)
    if leftover:
        raise KeyError(f"blueprint template bug: unfilled tokens {sorted(set(leftover))}")
    return template


def _stub_fn(name: str) -> str:
    """CLI command name -> legal python function suffix (kebab -> snake)."""
    return name.replace("-", "_")


# ---------------------------------------------------------------------------
# templates: the generated app's files
# ---------------------------------------------------------------------------

README_TMPL = """# @@NAME@@ — @@TAGLINE@@

@@TAGLINE@@

@@OVERVIEW@@

Forged by **xc-forge** for category `@@CATEGORY@@`; the AHI hyperspace
hypervisor discovers this app automatically under `apps/@@CATEGORY@@/@@NAME@@/`.

## What it does

- reads and writes XC-Messages `Vector64` fields (`*.xco`) through vendored protobuf bindings
- reduces fields with pure-python statistics (count, min/max, mean, rms)
- runs a self-contained demo round trip: sample data → save → load → info/stats

## Quick start

```bash
python3 make_sample_data.py        # write data/sample.xco (needs protobuf)
python3 @@NAME@@.py info data/sample.xco
python3 @@NAME@@.py stats data/sample.xco
python3 @@NAME@@.py demo           # end-to-end round trip, no arguments needed
```

## Commands

| command | meaning |
|---|---|
@@COMMAND_ROWS@@

## Schema & bindings

The four canonical XC-Messages protos are vendored under `schema/` (BSD 3-Clause,
© Xplicit Computing); generated Python bindings live in `bindings/python/`.
Regenerate after schema changes with `python3 bindings/build.py` (needs protoc).
Message I/O requires `pip install protobuf`; pure-python analysis paths work without it.

## Extending this app

@@EXTEND_NOTES@@

## Tests

```bash
bash tests/run_tests.sh            # unit tests + XC-Messages round trip
```

## Provenance

`forge_manifest.json` records the spec, acceptance gates, and LLM pass (if any)
that produced this app — the factory's conserved ledger from SPEC to INSTALL.
"""

ENTRY_TMPL = """#!/usr/bin/env python3
"""

ENTRY_DOCSTRING_TMPL = """\
@@NAME@@ -- @@TAGLINE@@

Forged by xc-forge for category '@@CATEGORY@@' on @@DATE@@.
@@OVERVIEW_ONELINE@@

Commands
  info      Vector64 field summary (name, units, components, bounds)
  stats     extrema and moments of a vector field
  demo      generate sample data and run the full round trip
@@STUB_HELP@@"""

# raw single-triple wrapper: the generated body carries its own """ docstrings
# (which would close a """-delimited template) but never ''' sequences
ENTRY_BODY_TMPL = r'''import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from @@PKG@@ import (CoreError, __version__, field_stats, load_vector,
                     vector_info)


def cmd_info(args):
    rec = load_vector(args.field)
    print("\n".join(vector_info(rec)))
    return 0


def cmd_stats(args):
    st = field_stats(load_vector(args.field)["values"])
    for key in ("count", "min", "max", "mean", "rms"):
        value = st[key]
        print(f"{key:>8}: {value:g}" if isinstance(value, float) else f"{key:>8}: {value}")
    return 0


def cmd_demo(args):
    """End-to-end round trip: sample -> save -> load -> info/stats."""
    here = os.path.dirname(os.path.abspath(__file__))
    sample = args.sample or os.path.join(here, "data", "sample.xco")
    try:
        if not os.path.isfile(sample):
            sys.path.insert(0, here)
            from make_sample_data import write_sample
            path, n = write_sample(sample)
            print(f"demo  wrote {n} samples -> {os.path.relpath(path, here)}")
        rec = load_vector(sample)
        for line in vector_info(rec):
            print("demo ", line)
        st = field_stats(rec["values"])
        print(f"demo  round trip OK ({st['count']} samples, mean={st['mean']:g})")
        return 0
    except CoreError as exc:
        # house Status semantics: 3 == Warning (amber) -- the app is fine,
        # the protobuf runtime for message I/O is not installed
        print(f"warning: {exc}", file=sys.stderr)
        return 3

@@STUB_FUNCS@@
def selfcheck():
    """Bare invocation: prove the app imports and say how to drive it."""
    prog = os.path.basename(sys.argv[0]) or "@@NAME@@.py"
    print(f"@@NAME@@ v{__version__} ready -- try 'python3 {prog} demo'")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="@@NAME@@", description="@@TAGLINE@@",
        epilog="bare invocation runs a self-check; every subcommand is documented in README.md")
    sub = ap.add_subparsers(dest="command")

    p_info = sub.add_parser("info",
                            help="Vector64 field summary (name, units, components, bounds)")
    p_info.add_argument("field", help="path to a Vector64 .xco file")
    p_info.set_defaults(func=cmd_info)

    p_stats = sub.add_parser("stats",
                             help="extrema and moments of a vector field")
    p_stats.add_argument("field", help="path to a Vector64 .xco file")
    p_stats.set_defaults(func=cmd_stats)

    p_demo = sub.add_parser("demo",
                            help="generate sample data and run the full round trip")
    p_demo.add_argument("--sample", default=None, help="override the sample .xco path")
    p_demo.set_defaults(func=cmd_demo)

@@STUB_WIRING@@    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:      # argparse's own exit codes pass through
        return int(exc.code or 0)
    if not getattr(args, "command", None):
        return selfcheck()
    try:
        return args.func(args)
    except (CoreError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
'''

# stub command pieces: function body and argparse wiring, joined in render()
# with explicit blank-line discipline (blocks carry no trailing newlines)
STUB_FUNC_TMPL = r'''def cmd_@@FN@@(args):
    """Stub forged from the spec's '@@CMD@@' command -- implement me."""
    print("@@NAME@@ @@CMD@@: not yet implemented (see README 'Extending this app')")
    return 0'''

STUB_WIRING_TMPL = r'''    p_@@FN@@ = sub.add_parser(@@CMD_JSON@@, help=@@HELP_JSON@@)
    p_@@FN@@.set_defaults(func=cmd_@@FN@@)

'''

PKG_INIT_TMPL = r'''"""
@@PKG@@ -- @@TAGLINE@@

Package layer for @@NAME@@ (forged by xc-forge, category '@@CATEGORY@@').
The bindings shim below is the house pattern: vendored generated XC-Messages
bindings sit beside this package in a source checkout.
"""

import os
import sys

# make the vendored XC-Messages python bindings importable when running
# straight from a source checkout (bindings/python sits beside this package)
_BINDINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "bindings", "python")
if os.path.isdir(_BINDINGS) and _BINDINGS not in sys.path:
    sys.path.insert(0, _BINDINGS)

from .core import (CoreError, field_stats, load_vector, save_vector,  # noqa: E402
                   vector_info)

__version__ = "0.1.0"
'''

CORE_TMPL = r'''"""
@@PKG@@.core -- XC-Messages vector field I/O and reduction for @@NAME@@.

Plain-python records in, plain-python statistics out: message I/O lives behind
a lazy protobuf import so analysis paths keep working where the protobuf
runtime is absent (they raise CoreError with guidance instead of crashing at
import time).
"""
from __future__ import annotations

import math


class CoreError(RuntimeError):
    """Field I/O or reduction failed; the message carries the actionable fix."""


def _vector_pb2():
    """Lazily import the vendored Vector64 binding with install guidance."""
    try:
        import vector_pb2  # generated XC-Messages binding (see bindings/python)
        return vector_pb2
    except ImportError as exc:
        raise CoreError(
            "XC-Messages message I/O needs protobuf: pip install protobuf") from exc


def save_vector(values, path, name="", units="", components=0):
    """Write packed FP64 values to *path* as a Messages.Vector64 (.xco).

    Units are SI-preferred string literals the schema carries (e.g. "m s^-1");
    global quantities stay in SI per house policy while geometry-local length
    units, when present, travel with their own declarations.
    """
    vector_pb2 = _vector_pb2()
    msg = vector_pb2.Vector64()
    msg.name = name
    msg.units = units
    msg.components = int(components)
    msg.values.extend(float(v) for v in values)
    # the python runtime serializes to bytes (the C++ API's SerializeToOstream
    # has no python counterpart); write the contiguous IEEE-754 payload directly
    with open(path, "wb") as f:
        f.write(msg.SerializeToString())
    return len(values)


def load_vector(path):
    """Read a Vector64 file into a plain dict {name, units, components, values}."""
    vector_pb2 = _vector_pb2()
    msg = vector_pb2.Vector64()
    with open(path, "rb") as f:
        msg.ParseFromString(f.read())
    return {"name": msg.name, "units": msg.units,
            "components": int(msg.components), "values": list(msg.values)}


def field_stats(values):
    """count/min/max/mean/rms of a 1-D field; empty input is an error."""
    vals = [float(v) for v in values]
    if not vals:
        raise ValueError("empty field: nothing to reduce")
    n = len(vals)
    mean = math.fsum(vals) / n                             # same units as the field
    rms = math.sqrt(math.fsum(v * v for v in vals) / n)    # root-mean-square
    return {"count": n, "min": min(vals), "max": max(vals),
            "mean": mean, "rms": rms}


def vector_info(rec):
    """Formatted summary lines for a loaded record (units-aware display)."""
    st = field_stats(rec["values"]) if rec["values"] else None
    lines = [f"name      : {rec['name'] or '(unnamed)'}",
             f"units     : {rec['units'] or '(undeclared)'}",
             f"components: {rec['components'] or 'unspecified'}",
             f"samples   : {st['count'] if st else 0}"]
    if st:
        lines += [f"min/max   : {st['min']:g} / {st['max']:g}",
                  f"mean/rms  : {st['mean']:g} / {st['rms']:g}"]
    return lines
'''

SAMPLE_TMPL = r'''#!/usr/bin/env python3
"""Write sample XC-Messages data for @@NAME@@ demos and tests."""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from @@PKG@@ import CoreError, save_vector  # noqa: E402


def write_sample(path=None):
    """A 64-point sine probe signal in SI (m s^-1); returns (path, count)."""
    path = path or os.path.join(HERE, "data", "sample.xco")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = 64
    values = [math.sin(2.0 * math.pi * i / n) for i in range(n)]   # [-1, 1] m s^-1
    save_vector(values, path, name="@@NAME@@-sample", units="m s^-1")
    return path, n


if __name__ == "__main__":
    try:
        p, n = write_sample()
        print(f"wrote {n} samples -> {p}")
    except CoreError as exc:
        # no protobuf runtime: pure-python paths still work; say so and move on
        print(f"skipped: {exc}")
'''

TEST_TMPL = r'''"""Unit tests for @@NAME@@.

Pure-python reductions always run; XC-Messages round trips skip with a clear
reason when the protobuf runtime is unavailable (house graceful-degradation).
"""
import math
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from @@PKG@@ import (CoreError, field_stats, load_vector, save_vector,  # noqa: E402,F401
                     vector_info)


def _protobuf_available():
    try:
        import google.protobuf  # noqa: F401
        return True
    except ImportError:
        return False


class TestFieldStats(unittest.TestCase):
    def test_known_values(self):
        st = field_stats([1.0, 2.0, 3.0, 4.0])
        self.assertEqual(st["count"], 4)
        self.assertAlmostEqual(st["mean"], 2.5)
        self.assertAlmostEqual(st["min"], 1.0)
        self.assertAlmostEqual(st["max"], 4.0)
        self.assertAlmostEqual(st["rms"], math.sqrt(7.5))

    def test_empty_field_rejected(self):
        with self.assertRaises(ValueError):
            field_stats([])


class TestVectorRoundTrip(unittest.TestCase):
    @unittest.skipUnless(_protobuf_available(), "protobuf runtime not installed")
    def test_save_load_round_trip(self):
        values = [0.0, 1.5, -2.25, math.pi]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "rt.xco")
            save_vector(values, path, name="roundtrip", units="m s^-1")
            rec = load_vector(path)
        self.assertEqual(rec["name"], "roundtrip")
        self.assertEqual(rec["units"], "m s^-1")
        self.assertEqual(len(rec["values"]), len(values))
        for a, b in zip(rec["values"], values):
            self.assertAlmostEqual(a, b, places=12)

    def test_info_lines(self):
        rec = {"name": "x", "units": "m s^-1", "components": 0,
               "values": [1.0, -1.0]}
        text = "\n".join(vector_info(rec))
        self.assertIn("samples   : 2", text)


class TestSampleData(unittest.TestCase):
    @unittest.skipUnless(_protobuf_available(), "protobuf runtime not installed")
    def test_write_sample(self):
        from make_sample_data import write_sample
        with tempfile.TemporaryDirectory() as d:
            path, n = write_sample(os.path.join(d, "sample.xco"))
            rec = load_vector(path)
        self.assertEqual(len(rec["values"]), n)
        self.assertEqual(rec["units"], "m s^-1")   # SI per house policy


if __name__ == "__main__":
    unittest.main()
'''

RUN_TESTS_TMPL = r'''#!/bin/bash
# Test harness for @@NAME@@ (python package):
#   [1/2] python unit tests (unittest)
#   [2/2] XC-Messages round trip on generated sample data (skipped without protobuf)
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
RUN=$ROOT/test_runs
rm -rf "$RUN"
mkdir -p "$RUN"

echo "== [1/2] python unit tests"
(cd "$ROOT" && python3 -m unittest discover -s tests -v) 2>&1 | tee "$RUN/unit_tests.log"

if python3 -c "import google.protobuf" 2>/dev/null; then
    echo "== [2/2] XC-Messages round trip (sample -> info -> stats)"
    python3 "$ROOT/make_sample_data.py" 2>&1 | tee "$RUN/sample_data.log"
    python3 "$ROOT/@@NAME@@.py" info "$ROOT/data/sample.xco" 2>&1 | tee -a "$RUN/sample_data.log"
    python3 "$ROOT/@@NAME@@.py" stats "$ROOT/data/sample.xco" 2>&1 | tee -a "$RUN/sample_data.log"
else
    echo "== [2/2] skipped: protobuf runtime unavailable (pure-python tests still ran)"
fi

echo "ALL TEST RUNS PASSED"
'''

PROPOSALS_TMPL = r'''"""LLM-proposed test cases for @@NAME@@.

Adopted by xc-forge only after every acceptance gate stayed green with these
methods present; review proposals before trusting output from untrusted model
servers (they execute during `xc-forge test` and in tests/run_tests.sh).
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from @@PKG@@ import (CoreError, field_stats, load_vector, save_vector,  # noqa: E402,F401
                     vector_info)


class TestProposals(unittest.TestCase):
@@PROPOSAL_METHODS@@
'''


# ---------------------------------------------------------------------------
# render: spec (+ optional adopted LLM tests) -> a complete staged app tree
# ---------------------------------------------------------------------------

def _default_tagline(spec) -> str:
    return spec.tagline or f"a {spec.category} utility forged over XC-Messages"


def _command_rows(spec) -> tuple[str, list[dict]]:
    """Markdown table rows for every command; returns (rows, stub_specs)."""
    help_by_name = {c["name"]: c.get("help", "") for c in spec.commands}
    rows, stubs = [], []
    for name in spec.command_names():
        if name in BUILTIN_HELP:
            text = help_by_name.get(name) or BUILTIN_HELP[name]
            rows.append(f"| `{name}` | {text} |")
        else:
            text = help_by_name.get(name, "user command (stub)")
            rows.append(f"| `{name}` | *stub* -- {text} |")
            stubs.append({"name": name, "help": text})
    return "\n".join(rows), stubs


def _extend_notes(stubs: list[dict]) -> str:
    lines = [
        "- add subcommands in the entry script (argparse wiring) and logic in "
        "the package's `core.py`; keep tests beside them in `tests/`",
        "- extend beyond vectors with the vendored schema: `spatial.proto` "
        "(topologies), `concept.proto` (system setup), `meta.proto` (client visuals)",
    ]
    if stubs:
        names = ", ".join(f"`{s['name']}`" for s in stubs)
        lines.append(f"- honest stubs await implementation: {names} -- they compile "
                     "and run, printing a TODO; the spec asked for them before any "
                     "physics existed")
    return "\n".join(lines)


def render(spec, out_dir, extra_tests: list[dict] | None = None) -> list[str]:
    """Render the full app tree for *spec* into *out_dir*; returns written relpaths.

    *extra_tests* carries LLM-proposed test methods already validated by
    llm.validate_slots; they land only in tests/test_proposals.py, so rejecting
    them later is a file deletion plus a gate re-run -- the blueprint itself
    never depends on the model ("the model proposes, the blueprint disposes").
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pkg = spec.resolved_package()
    tagline = _default_tagline(spec)
    overview = (spec.overview or
                f"**{spec.name}** is a {spec.category} app over the open "
                f"XC-Messages schema: it reads and writes packed Vector64 fields "
                f"and reduces them with pure-python statistics.")
    oneliner = overview.split(". ")[0][:160].rstrip(".") + "."

    rows, stubs = _command_rows(spec)
    base = {"NAME": spec.name, "PKG": pkg, "CATEGORY": spec.category,
            "TAGLINE": tagline, "OVERVIEW": overview,
            "DATE": _dt.date.today().isoformat(),
            "COMMAND_ROWS": rows, "EXTEND_NOTES": _extend_notes(stubs),
            "STUB_HELP": "".join(f"  {s['name']:<9} {s['help']} (stub)\n"
                                 for s in stubs)}

    written: list[str] = []

    def write(rel: str, text: str) -> None:
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(str(Path(rel)))

    # README -- its first heading becomes the hypervisor deck card title
    write("README.md", _fill(README_TMPL, base))

    # entry script: shebang + module docstring (template fragment wrapped in
    # quotes) + body; stub pieces joined with explicit blank-line discipline
    blocks = [_fill(STUB_FUNC_TMPL, {"FN": _stub_fn(s["name"]), "CMD": s["name"],
                                     "NAME": spec.name}) for s in stubs]
    stub_funcs = ("".join(b + "\n\n\n" for b in blocks[:-1])
                  + (blocks[-1] + "\n\n" if blocks else ""))
    wiring = "".join(_fill(STUB_WIRING_TMPL,
                           {"FN": _stub_fn(s["name"]),
                            "CMD_JSON": json.dumps(s["name"]),
                            "HELP_JSON": json.dumps(s["help"])}) for s in stubs)
    doc = '"""\n' + _fill(ENTRY_DOCSTRING_TMPL,
                           {**base, "OVERVIEW_ONELINE": oneliner})
    if not doc.endswith("\n"):
        doc += "\n"
    entry = (ENTRY_TMPL + doc + '"""\n'
             + _fill(ENTRY_BODY_TMPL,
                     {**base, "STUB_FUNCS": stub_funcs, "STUB_WIRING": wiring}))
    write(f"{spec.name}.py", entry)

    # package layer, sample-data helper, tests (house harness style)
    write(f"{pkg}/__init__.py", _fill(PKG_INIT_TMPL, base))
    write(f"{pkg}/core.py", _fill(CORE_TMPL, base))
    write("make_sample_data.py", _fill(SAMPLE_TMPL, base))
    write(f"tests/test_{pkg}.py", _fill(TEST_TMPL, base))
    write("tests/run_tests.sh", _fill(RUN_TESTS_TMPL, base))

    # LLM-proposed tests: adopted proposals only (validated upstream; the
    # unittests gate re-runs green with them present before install)
    if extra_tests:
        methods = "\n\n".join(textwrap.indent(t["code"].strip("\n"), "    ")
                              for t in extra_tests)
        write("tests/test_proposals.py",
              _fill(PROPOSALS_TMPL, {**base, "PROPOSAL_METHODS": methods}))

    # vendor the canonical schema + pre-generated bindings (self-contained app)
    for sub in ("schema", "bindings"):
        src = FORGE_HOME / sub
        if src.is_dir():
            shutil.copytree(src, out / sub, dirs_exist_ok=True)
            written += [str(p.relative_to(out)) for p in sorted((out / sub).rglob("*"))
                        if p.is_file()]

    # executable bits where a terminal user would expect them
    for rel in (f"{spec.name}.py", "make_sample_data.py", "tests/run_tests.sh"):
        p = out / rel
        if p.exists():
            os.chmod(p, 0o755)
    return written
