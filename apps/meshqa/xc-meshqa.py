#!/usr/bin/env python3
"""
xc-meshqa -- mesh quality assurance over the open XC-Messages schema.

A terminal utility (XCOMPUTE IEE taxonomy) that audits a Topology (*.xcg)
for topology integrity and per-element geometric quality before it goes to a
solver. No physics is solved here: xc-meshqa is the pre-solve gate that
stands between interchange (xc-xfer) and xcompute-server, and pairs with
xc-fieldlab (post-processing) on the other side of the run.

Commands
  check     topology audit + geometric quality metrics + criteria evaluation
  info      mesh census (counts, types, bounds, length units)
  demo      build sample meshes with known quality, run the pipeline,
            verify exact metric values, print PASS/FAIL

Exit codes mirror the platform Status codes: 0 = Complete, 3 = Warning
(criteria violations / soft topology issues), 1 = Error (hard defects).
"""
import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcmeshqa import __version__, Criteria, MeshError, load_topology, write_report
from xcmeshqa.pipeline import (run_check, STATUS_COMPLETE, STATUS_WARNING, STATUS_ERROR)
from xcmeshqa.quality import METRIC_UNITS


def _length_units(s: str) -> int:
    names = {"m": 0, "cm": 1, "mm": 2, "um": 3, "km": 4,
             "in": 5, "ft": 6, "yd": 7, "mi": 8}
    if s in names:
        return names[s]
    v = int(s)
    if not 0 <= v <= 8:
        raise argparse.ArgumentTypeError(f"length units must be 0-8 or a name, got {s!r}")
    return v


# --------------------------------------------------------------------------- #
#  commands                                                                    #
# --------------------------------------------------------------------------- #

def print_report(mesh_path: str, status: int, payload: dict, table, worst_n: int) -> None:
    """Render the full check result to the console (all printing lives here)."""
    s = payload["mesh"]
    audit = payload["topology_audit"]
    verdict = payload["criteria"]

    print(f"mesh     : {s['name']}   ({os.path.basename(mesh_path)})")
    print(f"units    : {s['length_units']} (enum {s['length_units_enum']}, "
          f"{s['m_per_unit']:g} m/unit, source: {s['length_units_source']})")
    print(f"nodes    : {s['nodes']}")
    for key, label in (("cell_types", "cells"), ("face_types", "faces"), ("edge_types", "edges")):
        if s[key]:
            detail = ", ".join(f"{v} {k}" for k, v in s[key].items())
            print(f"{label:8s}: {sum(s[key].values())}  ({detail})")
    lo, hi = s["bounds_si_m"]["min"], s["bounds_si_m"]["max"]
    print(f"bounds   : min=({lo[0]:g}, {lo[1]:g}, {lo[2]:g}) "
          f"max=({hi[0]:g}, {hi[1]:g}, {hi[2]:g})  [m]")
    for note in s["notes"]:
        print(f"note     : {note}")

    print("\ntopology audit")
    if not (audit["out_of_range"] or audit["duplicate_nodes"] or audit["orphan_nodes"]
            or audit["nonmanifold_edges"] or audit["duplicate_elements"]
            or audit["components"]["count"] > 1):
        print("  ok       : no topology defects")
    for item in audit["out_of_range"]:
        print(f"  ERROR    : {item['set']}[{item['index']}] {item['type']} "
              f"references out-of-range nodes {item['bad_nodes']} (n_nodes={s['nodes']})")
    for item in audit["duplicate_nodes"]:
        print(f"  ERROR    : {item['set']}[{item['index']}] {item['type']} has repeated node indices "
              f"{item['conn']} (degenerate)")
    if audit["orphan_nodes"]:
        shown = audit["orphan_nodes"][:10]
        print(f"  WARNING  : {len(audit['orphan_nodes'])} orphan nodes (unused): "
              f"{shown}{' ...' if len(audit['orphan_nodes']) > 10 else ''}")
    for item in audit["nonmanifold_edges"]:
        who = "cells" if "cells" in item else "faces"
        print(f"  WARNING  : non-manifold edge {item['edge']} shared by {len(item[who])} {who}: "
              f"{item[who][:8]}{' ...' if len(item[who]) > 8 else ''}")
    for item in audit["duplicate_elements"]:
        print(f"  WARNING  : duplicate element {item['set']}[{item['index']}] {item['type']} "
              f"(x{item['count']})")
    if audit["components"]["count"] > 1:
        print(f"  WARNING  : {audit['components']['count']} connected components, "
              f"sizes {audit['components']['sizes']}")

    print("\nquality metrics (SI)")
    stats = payload["quality"]["statistics"]
    if not stats:
        print("  (no auditable elements)")
    for name, st in stats.items():
        unit = f" [{METRIC_UNITS[name]}]" if name in METRIC_UNITS else ""
        print(f"  {name:<15s}: min={st['min']:.6g}  max={st['max']:.6g}  "
              f"mean={st['mean']:.6g}{unit}  (n={st['n']})")
    for name in stats:
        worst = table.worst(name, worst_n)
        if not worst:
            continue
        low_is_bad = name in ("jacobian_ratio", "min_angle")
        tag = "worst" if low_is_bad else "highest"
        head = ", ".join(f"{w['set']}[{w['index']}]={w['value']:.6g}" for w in worst[:3])
        print(f"  {tag} {name:<10s}: {head}")

    if verdict["limits"]:
        print("\ncriteria")
        active = {k: v for k, v in verdict["limits"].items()
                  if any(x is not None for x in v.values())}
        if not active:
            print("  (disabled)")
        else:
            for metric, lim in active.items():
                bound = "; ".join(f"{k} {v}" for k, v in lim.items() if v is not None)
                n = verdict["counts"].get(metric, 0)
                print(f"  {metric:<15s}: {bound:<24s} violations: {n}")
            shown = verdict["violations"][:worst_n]
            for v in shown:
                print(f"  WARNING  : {v['set']}[{v['index']}] {v['type']} "
                      f"{v['metric']}={v['value']:.6g} (limit {v['limit']})")
            if len(verdict["violations"]) > worst_n:
                print(f"  ... and {len(verdict['violations']) - worst_n} more violations")

    for d in payload["quality"]["defects"]:
        sev = "ERROR" if set(d["defects"]) & {"zero_measure", "inverted"} else "WARNING"
        print(f"  {sev:<8s}: {d['set']}[{d['index']}] {d['type']} defect: {'+'.join(d['defects'])}")


def cmd_check(args) -> int:
    crit = Criteria(
        jacobian_min=None if args.no_criteria else (None if args.jacobian is None else args.jacobian),
        skew_max=None if args.no_criteria else (None if args.skew is None else args.skew),
        warp_deg_max=None if args.no_criteria else (None if args.warp_deg is None else args.warp_deg),
        aspect_max=None if args.no_criteria else (None if args.aspect is None else args.aspect),
        min_angle_min=None if args.no_criteria else (None if args.min_angle is None else args.min_angle),
        max_angle_max=None if args.no_criteria else (None if args.max_angle is None else args.max_angle),
    )
    try:
        status, payload, table = run_check(args.mesh, args.length_units, crit, args.worst)
    except MeshError as e:
        print(f"error: {e}", file=sys.stderr)
        return STATUS_ERROR
    print_report(args.mesh, status, payload, table, args.worst)
    if args.csv:
        from xcmeshqa.quality import METRIC_ORDER
        cols = ["set", "index", "type", "region_id"] + METRIC_ORDER + ["defects"]
        with open(args.csv, "w", newline="") as fout:
            w = csv.writer(fout)
            w.writerow(cols)
            for r in table.results:
                w.writerow([r.set, r.index, r.type, r.region_id]
                           + [f"{r.metrics[c]:.10g}" if c in r.metrics else ""
                              for c in METRIC_ORDER]
                           + [";".join(r.defects)])
        print(f"\nwrote {args.csv} ({len(table.results)} element rows)")
    if args.report:
        write_report(args.report, payload)
        print(f"wrote {args.report} (status: {payload['status']['name']} "
              f"({payload['status']['code']}))")
    return status


def cmd_info(args) -> int:
    try:
        mesh = load_topology(args.mesh, length_units=args.length_units)
    except MeshError as e:
        print(f"error: {e}", file=sys.stderr)
        return STATUS_ERROR
    s = mesh.summary()
    print(f"file     : {args.mesh}")
    print(f"name     : {s['name']}")
    print(f"ndim     : {s['ndim']}")
    print(f"units    : {s['length_units']} (enum {s['length_units_enum']}, "
          f"{s['m_per_unit']:g} m/unit, source: {s['length_units_source']})")
    print(f"nodes    : {s['nodes']}")
    for key, label in (("cell_types", "cells"), ("face_types", "faces"), ("edge_types", "edges")):
        if s[key]:
            detail = ", ".join(f"{v} {k}" for k, v in s[key].items())
            print(f"{label:8s}: {sum(s[key].values())}  ({detail})")
    lo, hi = s["bounds_local"]["min"], s["bounds_local"]["max"]
    print(f"bounds   : min=({lo[0]:g}, {lo[1]:g}, {lo[2]:g}) "
          f"max=({hi[0]:g}, {hi[1]:g}, {hi[2]:g})  (local units)")
    for note in s["notes"]:
        print(f"note     : {note}")
    return STATUS_COMPLETE


def cmd_demo(args) -> int:
    from demo import run_demo
    return run_demo(args.outdir)


# --------------------------------------------------------------------------- #
#  main                                                                        #
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="xc-meshqa", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p, need_mesh=True):
        if need_mesh:
            p.add_argument("mesh", help="*.xcg Topology file")
        p.add_argument("--length-units", type=_length_units, default=None,
                       metavar="U", help="local length units 0-8 or m/cm/mm/um/km/in/ft/yd/mi "
                                        "(overrides the file's control block)")

    p = sub.add_parser("check", help="topology audit + quality metrics + criteria")
    common(p)
    p.add_argument("--report", metavar="PATH", help="write a JSON provenance report")
    p.add_argument("--csv", metavar="PATH", help="write the per-element metric table (CSV)")
    p.add_argument("--worst", type=int, default=5, metavar="N",
                   help="number of worst elements / violations to print (default 5)")
    p.add_argument("--no-criteria", action="store_true", help="skip criteria evaluation")
    p.add_argument("--jacobian", type=float, default=None, metavar="V",
                   help="minimum jacobian_ratio (default 0.5; None disables)")
    p.add_argument("--skew", type=float, default=None, metavar="V",
                   help="maximum skewness (default 0.5; None disables)")
    p.add_argument("--warp-deg", type=float, default=None, metavar="V",
                   help="maximum warp in degrees (default 15; None disables)")
    p.add_argument("--aspect", type=float, default=None, metavar="V",
                   help="maximum aspect ratio (default 5; None disables)")
    p.add_argument("--min-angle", type=float, default=None, metavar="V",
                   help="minimum angle in degrees (default 20; None disables)")
    p.add_argument("--max-angle", type=float, default=None, metavar="V",
                   help="maximum angle in degrees (default 135; None disables)")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("info", help="mesh census")
    common(p)
    p.set_defaults(fn=cmd_info)

    p = sub.add_parser("demo", help="build sample meshes and verify the pipeline")
    p.add_argument("outdir", nargs="?", default="demo_out",
                   help="output directory for demo meshes and logs (default demo_out)")
    p.set_defaults(fn=cmd_demo)

    args = ap.parse_args(argv)
    rc = args.fn(args)
    # platform Status codes -> process exit codes (0 = Complete, 3 = Warning,
    # 1 = Error); the full status is carried in the JSON report
    return {STATUS_COMPLETE: 0, STATUS_WARNING: 3, STATUS_ERROR: 1}.get(rc, rc)


if __name__ == "__main__":
    sys.exit(main())
