#!/usr/bin/env python3
"""
xc-fatigue -- fatigue & damage reduction from time-history fields.

A terminal utility (XCOMPUTE taxonomy) that loads Vector64 (*.xco)
histories and S-N curves through the generated libxcmessages bindings,
rainflow-counts them, corrects for mean stress, and accumulates Miner
damage. It solves no physics -- xcompute-server does the heavy work; this
is the post-solve, pre-certification gate.

Commands
  info      history summary (units, samples, extrema)
  rainflow  cycle spectrum only
  damage    Miner damage + life for one block (exit 0/3/1 by thresholds)
  assess    damage with JSON/CSV/Markdown reports and a damage .xco
  (no args) self-check: bindings import + counting sanity, exit 0

Exit codes: 0 Complete, 3 Warning (damage >= --warn-damage), 1 Error
(damage >= --limit, unassessable cycles, or any hard defect).
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcfatigue import __version__  # noqa: E402
from xcfatigue.damage import assess_history, correct_amplitude  # noqa: E402
from xcfatigue.io import IOError_, load_vector64, read_history, read_sn_curve, write_damage_vector  # noqa: E402
from xcfatigue.rainflow import aggregate, rainflow_count  # noqa: E402
from xcfatigue.spatial import (assess_nodes, load_topology, node_ids, rank_hotspots,  # noqa: E402
                               read_history_bundle, resolve_zones, zone_summary)
from xcfatigue.report import (EXIT_TO_STATUS, make_report, write_csv_spectrum,  # noqa: E402
                              write_json, write_markdown)
from xcfatigue.units import UnitsError, to_si  # noqa: E402

_VALUE_UNIT = re.compile(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(\S*)\s*$")


def _parse_quantity(text: str, dimension: str) -> float:
    """Parse '900MPa' / '1.2e9 Pa' / bare number (assumed SI) to SI value."""
    m = _VALUE_UNIT.match(text)
    if not m:
        raise argparse.ArgumentTypeError(f"cannot parse quantity {text!r}")
    value, unit = float(m.group(1)), m.group(2)
    return value if not unit else to_si(value, unit, dimension)


def _su(text: str) -> float:
    try:
        return _parse_quantity(text, "stress")
    except UnitsError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _status_for(result, warn: float, limit: float) -> int:
    if result.unassessable or result.damage_per_block >= limit:
        return 1
    if result.damage_per_block >= warn:
        return 3
    return 0


def cmd_info(args) -> int:
    msg = load_vector64(args.file)
    n = len(msg.values)
    print(f"file: {args.file}")
    print(f"name: {msg.name or '(unnamed)'}")
    print(f"components: {msg.components}  interleaved: {msg.interleaved}")
    print(f"units: {msg.units or '(none)'}  comment: {msg.comment or '-'}")
    print(f"values: {n}" + (f"  ({n // msg.components} samples)" if msg.components else ""))
    if n:
        vals = msg.values
        print(f"min: {min(vals):.6g}  max: {max(vals):.6g}  mean: {sum(vals) / n:.6g}")
    return 0


def cmd_rainflow(args) -> int:
    hist = read_history(args.history)
    cycles = aggregate(rainflow_count(hist.values_pa, tolerance=args.tolerance,
                                      residual=args.residual))
    print(f"{len(cycles)} distinct cycle(s) from {hist.n_samples} samples "
          f"({hist.units_raw} -> Pa)")
    for c in cycles:
        print(f"  range={c.range:12.6g} Pa  mean={c.mean:12.6g} Pa  count={c.count:g}")
    if args.json:
        write_json(args.json, make_report(EXIT_TO_STATUS[0], [args.history], {
            "spectrum": [{"range_Pa": c.range, "mean_Pa": c.mean, "count": c.count}
                         for c in cycles]}))
    return 0


def _cycle_rows(result, table, args):
    rows = []
    for c in result.spectrum:
        sa_eq = correct_amplitude(0.5 * c.range, c.mean, args.method,
                                  su=args.su, gamma=args.gamma)
        n_fail = table.life(sa_eq) if sa_eq is not None else None
        dmg = (c.count * args.repeats / (n_fail / args.scatter)
               if n_fail and n_fail != float("inf") else 0.0)
        rows.append({"range_Pa": c.range, "mean_Pa": c.mean, "count": c.count,
                     "sa_eq_Pa": sa_eq, "N_fail": n_fail, "damage": dmg})
    return rows


def _run_assessment(args) -> int:
    hist = read_history(args.history)
    table = read_sn_curve(args.curve)
    result = assess_history(hist.values_pa, table, method=args.method, su=args.su,
                            gamma=args.gamma, tolerance=args.tolerance,
                            residual=args.residual, repeats=args.repeats,
                            scatter=args.scatter)
    status = _status_for(result, args.warn_damage, args.limit)
    print(f"damage per block: {result.damage_per_block:.6g}")
    print(f"life (blocks):    {result.life_blocks if result.life_blocks is None else format(result.life_blocks, '.6g')}")
    print(f"cycles counted:   {len(result.spectrum)}  unassessable: {result.unassessable}")
    print(f"status:           {status} ({'Complete' if status == 0 else 'Warning' if status == 3 else 'Error'})")
    payload = make_report(EXIT_TO_STATUS[status], [args.history, args.curve], {
        "results": {
            "damage_per_block": result.damage_per_block,
            "life_blocks": result.life_blocks,
            "method": args.method, "su_Pa": args.su, "gamma": args.gamma,
            "repeats": args.repeats, "scatter": args.scatter,
            "tolerance_Pa": args.tolerance, "residual": args.residual,
            "unassessable": result.unassessable,
            "history_units_raw": hist.units_raw,
        },
        "spectrum": [{"range_Pa": c.range, "mean_Pa": c.mean, "count": c.count}
                     for c in aggregate(result.spectrum)],
    }, tool_version=__version__)
    if args.json:
        write_json(args.json, payload)
    if args.csv:
        write_csv_spectrum(args.csv, _cycle_rows(result, table, args))
    if getattr(args, "md", None):
        write_markdown(args.md, payload)
    if getattr(args, "out", None) and status != 1:
        write_damage_vector(args.out, result.damage_per_block)
    return status


def cmd_hotspots(args) -> int:
    topo = load_topology(args.mesh)
    ids = node_ids(topo)
    histories = read_history_bundle(args.histories, ids)
    table = read_sn_curve(args.curve)
    results = assess_nodes(histories, table, method=args.method, su=args.su,
                           gamma=args.gamma, tolerance=args.tolerance,
                           residual=args.residual, repeats=args.repeats,
                           scatter=args.scatter)
    worst = max(r.damage_per_block for r in results)
    status = 1 if any(r.unassessable for r in results) or worst >= args.limit else \
        3 if worst >= args.warn_damage else 0
    hot = rank_hotspots(results, top=args.top)
    print(f"{len(results)} node(s) assessed; worst damage {worst:.6g} "
          f"(node {hot[0].node_id})")
    for r in hot:
        print(f"  node {r.node_id:>6}: D={r.damage_per_block:.6g}  "
              f"life={r.life_blocks if r.life_blocks is None else format(r.life_blocks, '.6g')}")
    sections = {
        "results": {"worst_damage": worst, "worst_node": hot[0].node_id,
                    "method": args.method, "su_Pa": args.su},
        "hotspots": [{"node_id": r.node_id, "damage_per_block": r.damage_per_block,
                      "life_blocks": r.life_blocks, "unassessable": r.unassessable}
                     for r in hot],
    }
    zones, zone_source = resolve_zones(topo, meta_path=args.meta)
    if zones:
        sections["zone_source"] = zone_source
        sections["zones"] = zone_summary(zones, results)
    payload = make_report(EXIT_TO_STATUS[status], [args.mesh, args.curve], sections,
                          tool_version=__version__)
    if args.json:
        write_json(args.json, payload)
    if args.out and status != 1:
        import vector_pb2
        msg = vector_pb2.Vector64()
        msg.name = os.path.basename(args.out)
        msg.components = 1
        msg.interleaved = True
        msg.units = "damage/block"
        msg.comment = f"per-node Miner damage, mesh {topo.name or args.mesh}"
        by_id = {r.node_id: r.damage_per_block for r in results}
        msg.values.extend(by_id[i] for i in ids)  # mesh node order
        from xcfatigue.io import save_vector64
        save_vector64(msg, args.out)
    return status


def _add_assessment_args(p: argparse.ArgumentParser, with_history: bool = True) -> None:
    if with_history:
        p.add_argument("history")
    p.add_argument("--curve", required=True,
                   help="S-N curve .xco (components=2 interleaved [N, S]) -- never defaulted")
    p.add_argument("--method", choices=["none", "goodman", "gerber", "walker"],
                   default="goodman")
    p.add_argument("--su", type=_su, help="ultimate strength, e.g. 900MPa (required for goodman/gerber)")
    p.add_argument("--gamma", type=float, default=0.5, help="Walker exponent")
    p.add_argument("--tolerance", type=float, default=0.0, help="reversal filter, Pa")
    p.add_argument("--residual", choices=["half", "full", "discard"], default="half")
    p.add_argument("--repeats", type=float, default=1.0)
    p.add_argument("--scatter", type=float, default=1.0)
    p.add_argument("--warn-damage", type=float, default=0.7)
    p.add_argument("--limit", type=float, default=1.0)
    p.add_argument("--json")
    p.add_argument("--csv")


def _self_check() -> int:
    import vector_pb2  # noqa: F401  (bindings import check)
    cycles = rainflow_count([0.0, 10.0, 0.0])
    assert len(cycles) == 2 and all(c.range == 10.0 and c.count == 0.5 for c in cycles)
    print(f"xc-fatigue {__version__} -- self-check OK (bindings + rainflow)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fatigue & damage reduction over XC-Messages.")
    sub = parser.add_subparsers(dest="command")
    p_info = sub.add_parser("info", help="history summary")
    p_info.add_argument("file")
    p_rf = sub.add_parser("rainflow", help="cycle spectrum only")
    p_rf.add_argument("history")
    p_rf.add_argument("--tolerance", type=float, default=0.0)
    p_rf.add_argument("--residual", choices=["half", "full", "discard"], default="half")
    p_rf.add_argument("--json")
    p_dmg = sub.add_parser("damage", help="Miner damage + life")
    _add_assessment_args(p_dmg)
    p_as = sub.add_parser("assess", help="damage with full reports")
    _add_assessment_args(p_as)
    p_as.add_argument("--md")
    p_as.add_argument("--out", help="write scalar damage Vector64 (.xco)")
    p_hs = sub.add_parser("hotspots", help="per-node damage over a mesh")
    p_hs.add_argument("mesh")
    p_hs.add_argument("--histories", required=True,
                      help="directory of <node_id>.xco stress histories")
    _add_assessment_args(p_hs, with_history=False)
    p_hs.add_argument("--meta", help=".xcm Meta file: explicit Visual.region zones override implicit element_ids derivation")
    p_hs.add_argument("--top", type=int, default=10)
    p_hs.add_argument("--out", help="write per-node damage Vector64 (.xco)")

    args = parser.parse_args(argv)
    if not args.command:
        return _self_check()
    try:
        if args.command == "info":
            return cmd_info(args)
        if args.command == "rainflow":
            return cmd_rainflow(args)
        if args.command == "hotspots":
            return cmd_hotspots(args)
        return _run_assessment(args)
    except (IOError_, UnitsError, ValueError, OSError) as exc:
        print(f"xc-fatigue: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
