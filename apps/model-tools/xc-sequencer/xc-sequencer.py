#!/usr/bin/env python3
"""
xc-sequencer -- instruction sequences as connected graphs, over XC-Messages.

A Messages::System already stores its solver as a graph: Script.sequence is the spine and
Command.before/after compose optional sub-solvers around it (author semantics: called once before
and/or after the sequence at hand, making pipelines recursive or iterative at a high level). This app
reads that structure, derives property-key dataflow across it, gates both deterministically, and
reports what an engineer needs to see.

It solves no physics. It is the *authoring* complement to xc-modelqa's auditing gate: modelqa checks
a system field-by-field; this shows and edits the instruction graph itself.

Commands
  info      census: nodes, edges by class, depth, algorithm vocabulary
  check     run the G-code gates (exit 0 Complete / 3 Warning / other Error)
  order     show the computed execution order; conflicts are reported, never rewritten
  demo      run info+check over the bundled stress fixture and a small clean system
"""
import argparse
import collections
import os
import sys

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(APP, "bindings", "python"))

from xcseq import (EditError, SequencerError, add_to_sequence, bind_region, build_graph,
                   declare_port, execution_order, exit_status, layout, load_system, nest,
                   remove, render, run_gates, save_system, severities_by_path,
                   __version__)  # noqa: E402

# Bundled fixtures first; sibling-app copies are a development fallback only.
REPO = os.path.abspath(os.path.join(APP, "..", "..", ".."))


def _first_existing(*candidates):
    for c in candidates:
        if os.path.isfile(c):
            return c
    return candidates[0]


STRESS = _first_existing(os.path.join(APP, "data/meshgen_stress.json"),
                         os.path.join(REPO,
                                      "apps/visualization/xc-viz/data/demo_system/.demo_system.json"))
CLEAN = _first_existing(os.path.join(APP, "data/clean_system.xcs"),
                        os.path.join(REPO, "apps/model-check/xc-modelqa/data/clean_system.xcs"))

SEV_LABEL = {"E": "ERROR", "W": "WARN ", "I": "INFO "}


def _census(graph) -> dict:
    """Structural summary: the numbers that tell a user what they are looking at."""
    cmds = graph.commands()
    algos = collections.Counter(n.algorithm for n in cmds if n.algorithm)
    return {
        "commands": len(cmds),
        "control_edges": sum(1 for e in graph.edges if e.kind == "control"),
        "dataflow_edges": sum(1 for e in graph.edges if e.kind == "dataflow"),
        "max_depth": max((n.depth for n in cmds), default=0),
        "distinct_algorithms": len(algos),
        "top_algorithms": algos.most_common(5),
    }


def cmd_info(args) -> int:
    system = load_system(args.file)
    graph = build_graph(system)
    c = _census(graph)
    print(f"{args.file}")
    print(f"  commands            {c['commands']}")
    print(f"  control edges       {c['control_edges']}   (stored: sequence order + before/after)")
    print(f"  dataflow edges      {c['dataflow_edges']}   (derived from property keys)")
    print(f"  max nesting depth   {c['max_depth']}")
    print(f"  distinct algorithms {c['distinct_algorithms']}")
    if c["top_algorithms"]:
        print("  most repeated       " + ", ".join(f"{a}×{n}" for a, n in c["top_algorithms"]))
    return 0


def _check_file(path: str) -> int:
    """Gate one file and print the verdict; returns house Status (0/3/1)."""
    system = load_system(path)
    graph = build_graph(system)
    findings = run_gates(graph, system)
    if not findings:
        print(f"{path}: no findings")
        return exit_status(findings)

    counts = collections.Counter(f.sev for f in findings)
    for f in sorted(findings, key=lambda f: ({"E": 0, "W": 1, "I": 2}[f.sev], f.code)):
        print(f"[{SEV_LABEL[f.sev]}] {f.code}  {f.message}" + (f"   @{f.path}" if f.path else ""))
    print(f"\n{len(findings)} finding(s): "
          f"{counts.get('E', 0)} error, {counts.get('W', 0)} warning, {counts.get('I', 0)} info")
    return exit_status(findings)


def cmd_check(args) -> int:
    return _check_file(args.file)


def cmd_order(args) -> int:
    system = load_system(args.file)
    graph = build_graph(system)
    order = execution_order(graph)
    print(f"computed execution order ({len(order)} steps; report-only, nothing rewritten):")
    for i, path in enumerate(order[:args.limit]):
        node = graph.nodes[path]
        extra = f"  exec_count={node.command.exec_count}" if node.command else ""
        print(f"  {i + 1:3d}. {node.algorithm or '<script>'}{extra}")
    if len(order) > args.limit:
        print(f"  ... {len(order) - args.limit} more (use --limit)")
    return 0


# --------------------------------------------------------------------------- #
#  editing verbs (M3): apply one mutation, then report what it cost            #
# --------------------------------------------------------------------------- #

def _commit(system, change, out: str | None) -> int:
    """Report an applied edit; persist only when --out names a file.

    Dry-run by default is deliberate: editing a solver definition should never happen by accident,
    and the caller sees both the change and its gate consequences before anything is written.
    """
    print(f"applied {change}")
    if not out:
        print("  (dry run -- pass --out FILE to write)")
        return 0
    save_system(system, out)
    print(f"  wrote {out}")
    # gates on the result: an edit that introduces a dangling port should say so immediately
    status = _check_file(out)
    return 3 if status else 0


def cmd_add(args) -> int:
    system = load_system(args.file)
    change = add_to_sequence(system, args.algorithm, script=args.script, at=args.at)
    return _commit(system, change, args.out)


def cmd_nest(args) -> int:
    system = load_system(args.file)
    change = nest(system, args.parent, args.algorithm, slot=args.slot, at=args.at)
    return _commit(system, change, args.out)


def cmd_rm(args) -> int:
    system = load_system(args.file)
    graph = build_graph(system)
    # containment is nesting: deleting a container deletes its whole subsequence (§M6 hazard)
    owned = len(graph.descendants(args.path))
    if owned and not args.yes:
        print(f"error: {args.path} owns {owned} nested instruction(s); "
              f"removing it removes them too. Re-run with --yes to confirm.", file=sys.stderr)
        return 1
    change = remove(system, args.path)
    if owned:
        print(f"warning: removing this container also removed {owned} nested instruction(s)")
    return _commit(system, change, args.out)


def cmd_link(args) -> int:
    system = load_system(args.file)
    change = declare_port(system, args.path, args.port, args.pk)
    return _commit(system, change, args.out)


def cmd_bind(args) -> int:
    system = load_system(args.file)
    change = bind_region(system, args.path, args.region_type, args.region_id)
    return _commit(system, change, args.out)


def cmd_render(args) -> int:
    """Draw the instruction graph as SVG -- headless, deterministic, no display needed."""
    system = load_system(args.file)
    graph = build_graph(system)
    findings = run_gates(graph, system)

    lay = layout(graph,
                 collapse=None if args.collapse is None else not args.no_collapse,
                 severities=severities_by_path(findings))
    census = _census(graph)
    note = (f"{census['commands']} instructions | depth {census['max_depth']} | "
            f"{census['distinct_algorithms']} algorithms")
    if lay.collapsed_count:
        note += (f" | overview: {lay.collapsed_count} subtree(s) folded, "
                 f"{lay.hidden_nodes} hidden -- see G501")

    svg = render(lay,
                 title=args.title or os.path.basename(args.file),
                 subtitle=note,
                 show_dataflow=not args.no_dataflow)
    with open(args.out, "w") as fh:
        fh.write(svg)
    print(f"wrote {args.out} ({len(svg)} bytes): {len(lay.boxes)} boxes, "
          f"{len(lay.edges)} edges"
          + (f", {lay.collapsed_count} folded" if lay.collapsed_count else ""))
    return 0


def cmd_tui(args) -> int:
    """Keyboard-driven terminal view -- the SSH-friendly front end (curses, standard keys)."""
    from xcseq.tui import TUIUnavailable, run as tui_run

    try:
        return tui_run(args.file)
    except TUIUnavailable as exc:
        print(f"error: terminal view unavailable ({exc})", file=sys.stderr)
        return 1


def cmd_serve(args) -> int:
    """Open a loopback view of the graph in the browser (stdlib HTTP, no framework)."""
    from xcseq.server import serve

    try:
        httpd, url = serve(args.file, port=args.port)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"serving {args.file} at {url}  (Ctrl-C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
    return 0


def cmd_demo(args) -> int:
    """End-to-end over real systems: a complex outlier and a small clean one."""
    status = 0
    for label, path in (("stress fixture", STRESS), ("clean system", CLEAN)):
        if not os.path.isfile(path):
            print(f"skip ({label}): {path}")
            continue
        print(f"== {label}: {os.path.basename(path)}")
        status = max(status, _check_file(path))
        print()
    return status


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="xc-sequencer",
                                description=__doc__.splitlines()[1],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"xc-sequencer {__version__}")
    sub = p.add_subparsers(dest="verb", required=True)

    for verb, fn, help_text in (("info", cmd_info, "graph census"),
                                ("check", cmd_check, "run the G-code gates"),
                                ("order", cmd_order, "show computed execution order")):
        sp = sub.add_parser(verb, help=help_text)
        if verb != "demo":
            sp.add_argument("file", help="*.xcs or *.json system file")
        if verb == "order":
            sp.add_argument("--limit", type=int, default=25,
                            help="how many steps to print (default 25)")
        sp.set_defaults(fn=fn)

    # editing verbs: one mutation per invocation, dry-run unless --out is given
    def edit_parser(verb, fn, help_text):
        sp = sub.add_parser(verb, help=help_text)
        sp.add_argument("file", help="*.xcs or *.json system file")
        sp.add_argument("--out", default=None,
                        help="write the edited system here (default: dry run)")
        return sp

    ap = edit_parser("add", cmd_add, "append an instruction to a script sequence")
    ap.add_argument("algorithm", help="algorithm name (lowercase_with_underscores)")
    ap.add_argument("--script", type=int, default=0, help="target script index (default 0)")
    ap.add_argument("--at", type=int, default=None, help="insert position (default: append)")
    ap.set_defaults(fn=cmd_add)

    ap = edit_parser("nest", cmd_nest, "compose an instruction under another via before/after")
    ap.add_argument("parent", help="path of the enclosing instruction")
    ap.add_argument("algorithm", help="algorithm name to compose in")
    ap.add_argument("--slot", choices=("before", "after"), default="before",
                    help="which side runs around the parent (default before)")
    ap.add_argument("--at", type=int, default=None, help="insert position (default: append)")
    ap.set_defaults(fn=cmd_nest)

    ap = edit_parser("rm", cmd_rm, "remove one instruction")
    ap.add_argument("path", help="structural path of the instruction to remove")
    ap.add_argument("--yes", action="store_true",
                    help="confirm removal even if it owns nested instructions")
    ap.set_defaults(fn=cmd_rm)

    ap = edit_parser("link", cmd_link, "declare a property-key port on an instruction")
    ap.add_argument("path", help="structural path of the instruction")
    ap.add_argument("port", choices=("inputs", "outputs", "constants", "to_be_defined"),
                    help="which Function port list to declare on")
    ap.add_argument("pk", help="property key, e.g. 'Distance|Gradient'")
    ap.set_defaults(fn=cmd_link)

    ap = edit_parser("bind-region", cmd_bind, "attach a Zone (region_type:region_id) to an instruction")
    ap.add_argument("path", help="structural path of the instruction")
    ap.add_argument("--type", dest="region_type", type=int, required=True,
                    help="Zone dimensionality 0-3 (node/edge/face/cell)")
    ap.add_argument("--id", dest="region_id", type=int, required=True, help="zone id")
    ap.set_defaults(fn=cmd_bind)

    sp = sub.add_parser("tui", help="keyboard-driven terminal view (works over SSH)")
    sp.add_argument("file", help="*.xcs or *.json system file")
    sp.set_defaults(fn=cmd_tui)

    sp = sub.add_parser("serve", help="open a loopback browser view of the graph")
    sp.add_argument("file", help="*.xcs or *.json system file")
    sp.add_argument("--port", type=int, default=8770,
                    help="loopback port (default 8770; binds 127.0.0.1 only)")
    sp.set_defaults(fn=cmd_serve)

    sp = sub.add_parser("render", help="draw the graph as SVG (headless)")
    sp.add_argument("file", help="*.xcs or *.json system file")
    sp.add_argument("--out", default="graph.svg", help="output path (default graph.svg)")
    sp.add_argument("--title", default=None, help="title text (default: file name)")
    grp = sp.add_mutually_exclusive_group()
    grp.add_argument("--no-collapse", action="store_true",
                     help="draw every node, however many (full detail)")
    grp.add_argument("--collapse", action="store_true",
                     help="force overview mode even for small graphs")
    sp.add_argument("--no-dataflow", action="store_true", help="omit derived edges")
    sp.set_defaults(fn=cmd_render)

    sub.add_parser("demo", help="run check over bundled fixtures").set_defaults(
        fn=lambda a: cmd_demo(a))

    # No verb given: run the demo, so a bare launch (as the hypervisor's default command does)
    # demonstrates the app instead of printing usage.
    parsed = list(sys.argv[1:] if argv is None else argv)
    args = p.parse_args(parsed or ["demo"])
    try:
        return args.fn(args)
    except (SequencerError, EditError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
