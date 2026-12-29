"""xc-xpress command line: info | inventory | build | check | diff | demo.

Output format is selected by --format flags (repeatable, comma-separated:
text|markdown|html|json); when no flag is given the cfg format.* keys decide,
defaulting to all formats. Exit codes follow platform Status semantics:
0 Complete, 3 Warning, anything else Error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

from . import render_html, render_json, render_md, render_text
from .check import check_bundle
from .codes import exit_code
from .diff import diff_bundles
from .inventory import inventory
from .loaders import LoadError
from .manifest import write_manifest
from .spec import ReportSpec, load_spec, resolve_formats

_RENDERERS = {"text": render_text, "markdown": render_md, "html": render_html}
_MASTER = {"text": "report.txt", "markdown": "report.md", "html": "report.html"}


def _print_findings(findings) -> None:
    for f in findings:
        print(f"[{f.code}] sev={int(f.severity)} {f.subject}: {f.message}")


def cmd_info(args) -> int:
    model = inventory(Path(args.root))
    print(f"root: {model.root_path}  nodes: {len(model.nodes)}  inputs: {len(model.inputs)}")
    for node in model.nodes:
        print(f"  {node.structural_path}: scripts={len(node.scripts)} "
              f"geometry={len(node.geometry)} fields={len(node.fields)}")
    _print_findings(model.findings)
    return exit_code(model.findings)


def cmd_inventory(args) -> int:
    model = inventory(Path(args.root))
    print(json.dumps(render_json.model_to_dict(model), sort_keys=True, indent=2))
    return exit_code(model.findings)


def build_bundle(root: Path, spec: ReportSpec, out_dir: Path,
                 cli_formats: list[str] | None = None,
                 spec_digest: str = "no-spec") -> int:
    formats = resolve_formats(cli_formats, spec)
    model = inventory(Path(root))
    if not model.nodes:
        _print_findings(model.findings)
        print("xc-xpress: no systems inventoried; nothing written", file=sys.stderr)
        return 1
    out_dir = Path(out_dir).resolve()
    for inp in model.inputs:
        if out_dir == inp.path.parent.resolve():
            print(f"xc-xpress: refusing to write into input directory {out_dir}",
                  file=sys.stderr)
            return 1
    (out_dir / "systems").mkdir(parents=True, exist_ok=True)
    for fmt in formats:
        if fmt == "json":
            render_json.write_json(model, out_dir / "report.json")
            continue
        renderer = _RENDERERS[fmt]
        (out_dir / _MASTER[fmt]).write_text(
            renderer.render_master(model, spec, out_dir), encoding="utf-8")
        for node in model.nodes:
            from .links import page_name
            page = out_dir / "systems" / page_name(node.structural_path, fmt)
            page.write_text(renderer.render_node(model, node, spec, out_dir),
                            encoding="utf-8")
    write_manifest(out_dir, model, spec_digest, formats)
    print(f"wrote {out_dir} (formats: {', '.join(formats)}; nodes: {len(model.nodes)})")
    _print_findings(model.findings)
    return exit_code(model.findings)


def cmd_build(args) -> int:
    spec, spec_findings = load_spec(Path(args.spec)) if args.spec else (ReportSpec(), [])
    root = Path(args.root) if args.root else spec.root
    if root is None:
        print("xc-xpress: build needs a root (.xcs or directory) or report.root in the spec",
              file=sys.stderr)
        return 1
    digest = hashlib.sha256(Path(args.spec).read_bytes()).hexdigest() if args.spec else "no-spec"
    code = build_bundle(root, spec, Path(args.out), args.format, spec_digest=digest)
    for f in spec_findings:
        print(f"[{f.code}] sev={int(f.severity)} {f.subject}: {f.message}")
    return max(code, exit_code(spec_findings)) if spec_findings else code


def cmd_check(args) -> int:
    findings = check_bundle(Path(args.bundle))
    _print_findings(findings)
    print("check: OK" if not findings else f"check: {len(findings)} finding(s)")
    return exit_code(findings)


def cmd_diff(args) -> int:
    try:
        lines = diff_bundles(Path(args.a), Path(args.b))
    except (FileNotFoundError, KeyError, json.JSONDecodeError) as exc:
        print(f"xc-xpress: cannot diff bundles ({exc})", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    if not lines:
        print("(identical)")
    return 3 if lines else 0


def cmd_demo(args) -> int:
    from .sample import build_sample_tree
    with tempfile.TemporaryDirectory(prefix="xc-xpress-demo-") as tmp:
        tree = Path(tmp) / "Demo"
        build_sample_tree(tree)
        out = Path(tmp) / "_reports" / "demo"
        code = build_bundle(tree, ReportSpec(), out)
        print("--- report.txt ---")
        print((out / "report.txt").read_text(encoding="utf-8"))
    return code


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="xc-xpress",
                                 description="Assemble reports from XC-Messages systems.")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("info", help="census a system tree")
    p.add_argument("root"); p.set_defaults(func=cmd_info)
    p = sub.add_parser("inventory", help="print the ReportModel as JSON")
    p.add_argument("root"); p.set_defaults(func=cmd_inventory)
    p = sub.add_parser("build", help="assemble a report bundle")
    p.add_argument("root", nargs="?", help=".xcs file or system directory (or report.root in spec)")
    p.add_argument("--spec", help="report.cfg (<key>=<value> pairs)")
    p.add_argument("--out", required=True, help="bundle output directory")
    p.add_argument("--format", action="append", default=None,
                   help="text|markdown|html|json (repeatable or comma-separated); "
                        "overrides cfg format.* keys; default: all formats")
    p.set_defaults(func=cmd_build)
    p = sub.add_parser("check", help="verify a bundle: digests + link integrity")
    p.add_argument("bundle"); p.set_defaults(func=cmd_check)
    p = sub.add_parser("diff", help="compare two bundles' report.json inventories")
    p.add_argument("a"); p.add_argument("b"); p.set_defaults(func=cmd_diff)
    p = sub.add_parser("demo", help="run over bundled synthetic fixtures")
    p.set_defaults(func=cmd_demo)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except LoadError as exc:
        print(f"xc-xpress: {exc}", file=sys.stderr)
        return 1
