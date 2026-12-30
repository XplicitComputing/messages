"""xc-crosstalk command line: load, check, view, make, and edit couplings.

    python3 xc-crosstalk.py info <project>
    python3 xc-crosstalk.py list <project>
    python3 xc-crosstalk.py show <project> <coupling>
    python3 xc-crosstalk.py regions <project> <system>
    python3 xc-crosstalk.py check <project> [--standard strict|relaxed] [--json F --csv F --md F]
    python3 xc-crosstalk.py score <project> [coupling]
    python3 xc-crosstalk.py add <project> [--guided | --source-system ... --mode ...]
    python3 xc-crosstalk.py edit <project> <coupling> [--guided | --mode ...]
    python3 xc-crosstalk.py enable|disable|remove <project> <coupling>
    python3 xc-crosstalk.py annotate <project>
    python3 xc-crosstalk.py evidence <project> [--verify]

Exit codes: 0 Complete, 3 Warning, 1 Error (platform convention).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, annotate as annotate_mod, editor, evidence as evidence_mod
from .codes import exit_code
from .couplings import all_views
from .modes import DIM_NAMES, mode_name
from .report import coupling_table, findings_csv, findings_json, findings_md, sorted_findings
from .rules import run_checks
from .score import score_coupling
from .xcschema import find_system, iter_systems, load_tree


def _load(root: str):
    path = Path(root)
    if not path.is_dir():
        print(f"error: project directory not found: {root}", file=sys.stderr)
        raise SystemExit(1)
    return load_tree(path)


def _scores(views, findings):
    return {v.name: score_coupling(v, findings) for v in views}


def cmd_info(args) -> int:
    tree = _load(args.project)
    print(f"project: {args.project}  (root system '{tree.name}')")
    for node in iter_systems(tree):
        topo = f", topology {node.topology_path.name}" if node.topology_path else ""
        src = f" [{node.source_kind}]" if node.source_kind else " [no .xcs]"
        print(f"  {node.name:<20} dir={node.directory}{src}{topo} couplings={len(node.couplings)}")
    return 0


def cmd_list(args) -> int:
    tree = _load(args.project)
    views, findings = run_checks(tree, args.standard)
    print(coupling_table(views, _scores(views, findings)))
    return exit_code(findings)


def cmd_show(args) -> int:
    tree = _load(args.project)
    views, findings = run_checks(tree, args.standard)
    view = next((v for v in views if v.name == args.coupling), None)
    if view is None:
        print(f"error: no coupling named '{args.coupling}'", file=sys.stderr)
        return 1
    c = view.coupling
    print(editor.format_coupling(c))
    print(f"  declared on: {view.owner.name}")
    for label, node, g in (("source", view.source_node, view.src_geom),
                           ("target", view.target_node, view.tgt_geom)):
        if node is None:
            print(f"  {label}: system '{getattr(c, label + '_system')}' NOT FOUND")
        elif g is None:
            print(f"  {label}: zone does not resolve in '{node.name}'")
        else:
            h = f", h~{g.characteristic_h:.4g}" if g.characteristic_h else ""
            print(f"  {label}: resolved in '{node.name}' via {g.source} -- {g.count} elements{h}")
    for key, value in view.metrics.items():
        if value is not None:
            print(f"  metric {key}: {value:.6g}" if isinstance(value, float) else f"  metric {key}: {value}")
    score, verdict = score_coupling(view, findings)
    print(f"  readiness: {score}/100 ({verdict})")
    mine = [f for f in sorted_findings(findings) if f.subject == view.name]
    if mine:
        print("\nfindings:")
        for f in mine:
            print(f"  [{f.code}] {f.severity}: {f.message}")
            if f.recommendation:
                print(f"      -> {f.recommendation}")
    return exit_code(mine)


def cmd_regions(args) -> int:
    tree = _load(args.project)
    node = find_system(tree, args.system)
    if node is None:
        print(f"error: no system named '{args.system}'", file=sys.stderr)
        return 1
    regions = editor.list_regions(node)
    if not regions:
        print(f"system '{node.name}' exposes no resolvable zones")
        return 3
    for r in regions:
        print(f"  {DIM_NAMES[r['dimensionality']]:<12} id={r['id']:<4} elements={r['count']}")
    return 0


def cmd_check(args) -> int:
    tree = _load(args.project)
    views, findings = run_checks(tree, args.standard)
    scores = _scores(views, findings)
    print(coupling_table(views, scores))
    print()
    if not findings:
        print("No findings. Every coupling resolves and passes its mode checks.")
    for f in sorted_findings(findings):
        print(f"[{f.code}] {f.severity} ({f.subject}): {f.message}")
        if f.recommendation:
            print(f"      -> {f.recommendation}")
    if args.json:
        Path(args.json).write_text(findings_json(findings))
        print(f"\nwrote {args.json}")
    if args.csv:
        Path(args.csv).write_text(findings_csv(findings))
        print(f"wrote {args.csv}")
    if args.md:
        Path(args.md).write_text(findings_md(findings, views, scores))
        print(f"wrote {args.md}")
    return exit_code(findings)


def cmd_score(args) -> int:
    tree = _load(args.project)
    views, findings = run_checks(tree, args.standard)
    for v in sorted(views, key=lambda v: v.name):
        if args.coupling and v.name != args.coupling:
            continue
        score, verdict = score_coupling(v, findings)
        print(f"{v.name:<28} {score:>3}/100  {verdict:<11} mode={mode_name(v.mode)}")
    return exit_code(findings)


def cmd_add(args) -> int:
    tree = _load(args.project)
    try:
        editor.add_coupling(
            tree, owner_name=args.owner, source_system=args.source_system,
            source_dim=args.source_dim, source_zone_id=args.source_zone_id,
            target_system=args.target_system, target_dim=args.target_dim,
            target_zone_id=args.target_zone_id, mode=args.mode,
            dofs=[d.strip() for d in args.dofs.split(",") if d.strip()] if args.dofs else None,
            enabled=not args.disabled, forward=not args.no_forward, reverse=args.reverse,
            name=args.name, interactive=args.guided or sys.stdin.isatty(),
            assume_yes=args.yes)
    except (ValueError, SystemExit) as exc:
        if isinstance(exc, SystemExit):
            raise
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("coupling written")
    return 0


def cmd_edit(args) -> int:
    tree = _load(args.project)
    try:
        editor.edit_coupling(
            tree, args.coupling, mode=args.mode,
            source_zone_id=args.source_zone_id, target_zone_id=args.target_zone_id,
            dofs=[d.strip() for d in args.dofs.split(",") if d.strip()] if args.dofs else None,
            enabled=None if args.enabled is None else args.enabled == "on",
            forward=None if args.forward is None else args.forward == "on",
            reverse=None if args.reverse is None else args.reverse == "on",
            interactive=args.guided or sys.stdin.isatty(), assume_yes=args.yes)
    except (ValueError, SystemExit) as exc:
        if isinstance(exc, SystemExit):
            raise
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("coupling updated")
    return 0


def cmd_enable(args) -> int:
    tree = _load(args.project)
    try:
        editor.set_enabled(tree, args.coupling, enabled=(args.command == "enable"))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"'{args.coupling}' {'enabled' if args.command == 'enable' else 'disabled'}")
    return 0


def cmd_remove(args) -> int:
    tree = _load(args.project)
    try:
        editor.remove_coupling(tree, args.coupling, assume_yes=args.yes)
    except (ValueError, SystemExit) as exc:
        if isinstance(exc, SystemExit):
            raise
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"'{args.coupling}' removed")
    return 0


def cmd_annotate(args) -> int:
    tree = _load(args.project)
    views, findings = run_checks(tree, args.standard)
    n = annotate_mod.annotate(tree, views, _scores(views, findings))
    print(f"annotated {n} system(s) with [xc-crosstalk] readiness blocks")
    return exit_code(findings)


def cmd_evidence(args) -> int:
    if args.verify:
        ok, problems = evidence_mod.verify_evidence(Path(args.project))
        for problem in problems:
            print(f"  {problem}")
        print("evidence verified" if ok else "evidence verification FAILED")
        return 0 if ok else 1
    tree = _load(args.project)
    views, findings = run_checks(tree, args.standard)
    dest = evidence_mod.write_evidence(Path(args.project), views, findings,
                                       _scores(views, findings))
    print(f"wrote evidence record: {dest}")
    return exit_code(findings)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="xc-crosstalk", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"xc-crosstalk {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    def add(name, help_text):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("project")
        return p

    add("info", "census of systems, topologies, and couplings")
    p = add("list", "table of all couplings with readiness scores"); p.add_argument(
        "--standard", choices=["strict", "relaxed"], default="strict")
    p = add("show", "detail view of one coupling"); p.add_argument("coupling")
    p.add_argument("--standard", choices=["strict", "relaxed"], default="strict")
    p = add("regions", "list resolvable zones of a system"); p.add_argument("system")
    p = add("check", "run the I8xx rule engine over every coupling")
    p.add_argument("--standard", choices=["strict", "relaxed"], default="strict")
    p.add_argument("--json"); p.add_argument("--csv"); p.add_argument("--md")
    p = add("score", "readiness score per coupling"); p.add_argument("coupling", nargs="?")
    p.add_argument("--standard", choices=["strict", "relaxed"], default="strict")

    p = add("add", "create a coupling (guided wizard or flags)")
    p.add_argument("--owner"); p.add_argument("--name")
    p.add_argument("--source-system"); p.add_argument("--source-dim", type=int)
    p.add_argument("--source-zone-id", type=int)
    p.add_argument("--target-system"); p.add_argument("--target-dim", type=int)
    p.add_argument("--target-zone-id", type=int)
    p.add_argument("--mode"); p.add_argument("--dofs")
    p.add_argument("--disabled", action="store_true"); p.add_argument("--no-forward", action="store_true")
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--guided", action="store_true"); p.add_argument("--yes", action="store_true")

    p = add("edit", "change an existing coupling (guided or flags)"); p.add_argument("coupling")
    p.add_argument("--mode"); p.add_argument("--dofs")
    p.add_argument("--source-zone-id", type=int); p.add_argument("--target-zone-id", type=int)
    for flag in ("enabled", "forward", "reverse"):
        p.add_argument(f"--{flag}", choices=["on", "off"])
    p.add_argument("--guided", action="store_true"); p.add_argument("--yes", action="store_true")

    for name in ("enable", "disable"):
        p = add(name, f"{name} a coupling"); p.add_argument("coupling")
    p = add("remove", "delete a coupling (previous file kept as fallback)")
    p.add_argument("coupling"); p.add_argument("--yes", action="store_true")

    p = add("annotate", "write [xc-crosstalk] readiness blocks into System.notes")
    p.add_argument("--standard", choices=["strict", "relaxed"], default="strict")
    p = add("evidence", "write (or --verify) _crosstalk_data evidence records")
    p.add_argument("--verify", action="store_true")
    p.add_argument("--standard", choices=["strict", "relaxed"], default="strict")
    return ap


_COMMANDS = {"info": cmd_info, "list": cmd_list, "show": cmd_show, "regions": cmd_regions,
             "check": cmd_check, "score": cmd_score, "add": cmd_add, "edit": cmd_edit,
             "enable": cmd_enable, "disable": cmd_enable, "remove": cmd_remove,
             "annotate": cmd_annotate, "evidence": cmd_evidence}


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return _COMMANDS[args.command](args)
