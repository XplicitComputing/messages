#!/usr/bin/env python3
"""
xc-modelqa -- model quality assurance over the open XC-Messages schema.

A terminal utility (XCOMPUTE IEE taxonomy) that audits a System (*.xcs,
concept.proto) before it goes to a solver: structural integrity, reference
resolution, IEEE-754 sanity, and whole-system dimensional analysis of the
unit string literals the schema carries. No physics is solved here:
xc-modelqa is the pre-solve *model gate* that stands between interchange
(xc-xfer) / mesh gating (xc-meshqa) and xcompute-server, and pairs with
xc-fieldlab (post-processing) on the other side of the run.

Commands
  info      system census (scripts, models, variables, vectors, couplings)
  check     full audit: structure + references + dimensional + IEEE-754
  demo      build clean/defective systems in memory, run the pipeline,
            verify exact finding counts, print PASS/FAIL

Exit codes mirror the platform Status codes: 0 = Complete (clean),
3 = Warning (soft issues only), 1 = Error (hard defects).
"""
import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcmq import __version__, SystemError, load_system, load_topology, run_audit  # noqa: E402
from xcmq.audit import SEV_ERROR, SEV_INFO, SEV_WARNING  # noqa: E402
from xcmq.report import STATUS_NAMES, make_report, write_report  # noqa: E402
from xcmq.units import length_unit_name  # noqa: E402

SEV_TAG = {SEV_ERROR: "ERROR", SEV_WARNING: "WARNING", SEV_INFO: "INFO"}


# --------------------------------------------------------------------------- #
#  info                                                                        #
# --------------------------------------------------------------------------- #

def cmd_info(args) -> int:
    view = load_system(args.system)
    sys_ = view.system
    m = view.meta
    print(f"system   : {m.name or '(unnamed)'}   ({os.path.basename(view.path)})")
    print(f"meta     : uid={m.uid} owner={m.owner or '-'} series={m.series or '-'} "
          f"rev={m.revision.major_rev}.{m.revision.minor_rev}")
    lu = view.length_units_enum
    if lu is None:
        print(f"units    : SI meters (assumed; source: {view.length_units_source})")
    else:
        print(f"units    : {length_unit_name(lu)} (enum {lu}, source: {view.length_units_source})")
    print(f"scripts  : {len(view.scripts)}")
    for sv in view.scripts:
        print(f"  [{sv.index}] {sv.name or '(unnamed)':<20s} commands={sv.n_commands:<4d} "
              f"vars: int={sv.var_int} bool={sv.var_bool} double={sv.var_double} string={sv.var_string}")
    print(f"models   : {len(view.models)}")
    for mv in view.models:
        algs = ",".join(mv.algorithms) if mv.algorithms else "-"
        print(f"  [{mv.index}] {mv.path:<14s} {mv.name or '(unnamed)':<20s} dofs={mv.n_dofs} algorithms: {algs}")
    print(f"commands : {view.n_commands} total; conditions: {view.n_conditions}")
    v = view.vectors
    n_ann = sum(1 for x in v if x.units.strip())
    print(f"vectors  : {len(v)} (Vector64/32 reachable) -- annotated={n_ann} unannotated={len(v) - n_ann} "
          f"distinct names={len({x.name for x in v if x.name})}")
    print(f"couplings: {view.n_couplings}")
    for k, cp in enumerate(sys_.couplings):
        flags = ("on " if cp.enabled else "off") + ("fwd" if cp.forward else "-") + ("rev" if cp.reverse else "-")
        print(f"  [{k}] {cp.source_system or '?'} -> {cp.target_system or '?'}  mode={cp.sampling_mode} {flags}")
    if view.children:
        print(f"children : {', '.join(view.children)}")
    if view.referenced_files:
        print(f"files    : {', '.join(view.referenced_files)}")
    return 0


# --------------------------------------------------------------------------- #
#  check                                                                       #
# --------------------------------------------------------------------------- #

def cmd_check(args) -> int:
    view = load_system(args.system)
    geometry = load_topology(args.geometry) if args.geometry else None
    res = run_audit(view, geometry=geometry, check_files=args.check_files)

    m = view.meta
    print(f"system   : {m.name or '(unnamed)'}   ({os.path.basename(view.path)})")
    lu = view.length_units_enum
    units_s = "SI meters (assumed)" if lu is None else f"{length_unit_name(lu)} (enum {lu})"
    print(f"units    : {units_s}  [source: {view.length_units_source}]")
    vs = res.summary.get("vectors", {})
    print(f"vectors  : {vs.get('total', 0)} total, {vs.get('annotated', 0)} annotated, "
          f"{vs.get('distinct_names', 0)} distinct names")

    print(f"\naudit: {res.n_error} error(s), {res.n_warning} warning(s), {res.n_info} info note(s)")
    if not res.findings:
        print("  ok       : no findings")
    for f in res.findings:
        loc = f"  [{f.location}]" if f.location else ""
        print(f"  {SEV_TAG[f.severity]:<7s} {f.code}{loc}: {f.message}")

    status = res.status_code
    print(f"\nstatus   : {STATUS_NAMES[status]} ({status})")

    if args.report:
        payload = make_report(
            status,
            [args.system] + ([args.geometry] if args.geometry else []),
            {
                "system": {
                    "name": m.name, "path": os.path.abspath(args.system),
                    "length_units_enum": lu,
                    "length_units_source": view.length_units_source,
                    "scripts": len(view.scripts), "models": len(view.models),
                    "commands": view.n_commands, "couplings": view.n_couplings,
                },
                "summary": res.summary,
                "findings": [f.to_dict() for f in res.findings],
            },
            tool_version=__version__,
        )
        write_report(args.report, payload)
        print(f"report   : {args.report}")
    if args.csv:
        with open(args.csv, "w", newline="") as fout:
            w = csv.writer(fout)
            w.writerow(["severity", "code", "location", "message"])
            for f in res.findings:
                w.writerow([f.severity, f.code, f.location, f.message])
        print(f"csv      : {args.csv}")
    return 0 if status == 21 else (3 if status == 3 else 1)


# --------------------------------------------------------------------------- #
#  demo                                                                        #
# --------------------------------------------------------------------------- #

def cmd_demo(args) -> int:
    from xcmq.demo import run_demo
    outdir = args.outdir
    return run_demo(outdir)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="xc-modelqa", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="system census")
    p_info.add_argument("system", help="path to a *.xcs file (Messages::System)")
    p_info.set_defaults(func=cmd_info)

    p_check = sub.add_parser("check", help="full model audit")
    p_check.add_argument("system", help="path to a *.xcs file (Messages::System)")
    p_check.add_argument("--geometry", help="optional *.xcg to cross-check length units")
    p_check.add_argument("--check-files", action="store_true",
                         help="verify referenced_files exist on disk")
    p_check.add_argument("--report", metavar="JSON", help="write a JSON provenance report")
    p_check.add_argument("--csv", metavar="CSV", help="write findings to CSV")
    p_check.set_defaults(func=cmd_check)

    p_demo = sub.add_parser("demo", help="self-test against exact finding counts")
    p_demo.add_argument("outdir", nargs="?", default=None, help="directory for demo artifacts")
    p_demo.set_defaults(func=cmd_demo)

    args = parser.parse_args()
    try:
        return args.func(args)
    except SystemError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())