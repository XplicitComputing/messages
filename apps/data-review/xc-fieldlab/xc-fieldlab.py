#!/usr/bin/env python3
"""
xc-fieldlab -- CAE field post-processing & dimensional analysis over XC-Messages.

A terminal utility (XCOMPUTE taxonomy) that loads Topology (*.xcg) and
Vector64 (*.xco) data through the generated libxcmessages bindings and runs
post-processing with full unit handling. All derived quantities are computed
in SI; geometric local length units follow the file's length_units enum.

Commands
  info      mesh/field summary (units, bounds, element census)
  stats     field extrema and moments
  gradient  nodal WLS gradient -> new .xco
  divcurl   divergence + curl of a vector field -> two .xco files
  flux      per-face surface flux + net flux (Gauss check)
  slice     planar cut samples -> new .xco
  units     parse/compare/convert unit expressions
  demo      generate sample data and run the whole pipeline
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xclab import (AnalysisError, FieldError, MeshError, SessionError, UnitsError,
                   GEOMETRY_SERIES, LENGTH_UNIT_NAMES, __version__, curl, divergence,
                   discover, face_flux, field_stats, geometry_scale_audit,
                   length_unit_name, load_field, load_topology, make_report,
                   nodal_gradient, parse_units, resolve_length_units, slice_field,
                   write_report)


def _vec(s: str) -> list[float]:
    try:
        return [float(x) for x in s.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected comma-separated numbers, got {s!r}")


def _length_units(s: str) -> int:
    if s.isdigit():
        v = int(s)
        if 0 <= v < 9:
            return v
        raise argparse.ArgumentTypeError(f"length-units enum must be 0-8, got {v}")
    try:
        return LENGTH_UNIT_NAMES.index(s.lower())
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"unknown length unit {s!r} (choose from {', '.join(LENGTH_UNIT_NAMES)} or 0-8)")


def _resolve_units(args):
    """Length-unit enum to believe for this run, plus its provenance.

    An explicit --length-units always wins. Otherwise a *system* declaration is
    preferred over the topology's own control block only when an independent
    witness (global_transform) corroborates it and the two disagree: real client
    files leave mesh_control.length_units at the proto3 default of 0 (= meters)
    while the sibling .xcs says millimetres, and trusting the former silently
    scales every derived quantity by 1e3. Standalone files are untouched.
    """
    if getattr(args, "length_units", None) is not None:
        return args.length_units, "argument"

    mesh_path = getattr(args, "mesh", None)
    ev = resolve_length_units(mesh_path)
    if not ev.source.startswith("system:"):
        # no session header in play: the topology's own control block (or SI by
        # default) stands, and the 'units' line already reports its source.
        return None, ""
    if not ev.corroborated:
        return None, f"{ev.source} uncorroborated ({ev.note}); deferring to the file"
    # a corroborated system declaration outranks an empty control block
    return ev.enum, f"{ev.source}: {ev.note} [{length_unit_name(ev.enum)}, "\
                    f"{ev.m_per_unit:g} m/unit]"


def _load(args):
    units, provenance = _resolve_units(args)
    if provenance and not provenance.startswith(("argument", "no declaration")):
        print(f"units    : {provenance}")
    mesh = load_topology(args.mesh, length_units=units) if args.mesh else None
    field = load_field(args.field, mesh=mesh, layout=args.layout)
    return mesh, field


def _report(args, status, sections, inputs):
    if getattr(args, "report", None):
        write_report(args.report, make_report(status, inputs, sections))
        print(f"report: {args.report}")


def status_to_exit(code: int) -> int:
    """Map a platform Status code to the process exit code.

    The hypervisor deck reads only three outcomes -- 0 Complete, 3 Warning,
    anything else Error -- so a run that found something worth saying must not
    report success by exiting clean. Keeping this mapping in one place is what
    stops the JSON report and the console from disagreeing.
    """
    if code == 21:                       # Complete
        return 0
    if code == 3:                        # Warning
        return 3
    return 1                             # Error / anything else


def cmd_info(args):
    units, provenance = _resolve_units(args)
    mesh = load_topology(args.mesh, length_units=units)
    s = mesh.summary()
    print(f"mesh     : {s['name']}  ndim={s['ndim']}  nodes={s['nodes']}  cells={s['cells']}")
    print(f"units    : {s['length_units']} (enum {s['length_units_enum']}, "
          f"{s['m_per_unit']:g} m/unit, source: {s['length_units_source']})")
    if provenance and not provenance.startswith(("argument", "no declaration")):
        print(f"unit ctx : {provenance}")
    print(f"elements : {s['cell_types']}")
    print(f"bounds   : local min={s['bounds_local']['min']} max={s['bounds_local']['max']}")
    print(f"           SI    min={s['bounds_si_m']['min']} max={s['bounds_si_m']['max']} [m]")
    if s["volume_si_m3"] is not None:
        print(f"volume   : {s['volume_si_m3']:.6g} m^3")
    for note in s["notes"]:
        print(f"note     : {note}")
    fields = []
    audits = []
    for p in args.fields:
        f = load_field(p, mesh=mesh)
        fs = f.summary()
        fields.append(fs)
        print(f"field    : {fs['name']}  units={fs['units']} {fs['dimension']}  "
              f"components={fs['components']}  nodes={fs['nodes']}  layout={fs['layout']}")
        # a unit string is a claim; the mesh is evidence -- test it when both exist
        audit = geometry_scale_audit(mesh, f)
        if audit:
            audits.append(audit)
            print(f"audit    : {audit['note']}")
    # an unresolved unit claim is a Warning: the data loaded, but its magnitudes
    # do not agree with the units it declares
    status = 21 if all(a["verdict"] == "declared_si" for a in audits) else 3
    _report(args, status, {"mesh": s, "fields": fields, "audits": audits},
            [args.mesh] + args.fields)
    return status_to_exit(status)


def cmd_stats(args):
    mesh, field = _load(args)
    st = field_stats(field)
    print(f"field : {st['name']}  units={st['units']}")
    print(f"min   : {st['min']:.10g} at node {st['argmin_node']}")
    print(f"max   : {st['max']:.10g} at node {st['argmax_node']}")
    print(f"mean  : {st['mean']:.10g}   std={st['std']:.10g}   rms={st['rms']:.10g}")
    for i, pc in st["per_component"].items():
        print(f"c{i:<3d}: min={pc['min']:.10g}  max={pc['max']:.10g}  mean={pc['mean']:.10g}")
    _report(args, 21, {"stats": st}, [args.field] + ([args.mesh] if args.mesh else []))


def cmd_gradient(args):
    mesh, field = _load(args)
    G, under = nodal_gradient(mesh, field)
    out_units = (field.units / parse_units("m")).to_string()
    print(f"gradient of {field.name} [{field.units.to_string()}] -> [{out_units}]")
    g0 = G[0].reshape(field.components, mesh.ndim)
    for c in range(field.components):
        print(f"c{c} at node 0: {[f'{v:.10g}' for v in g0[c]]}")
    if under:
        print(f"warning: {under} node(s) had fewer than {mesh.ndim} neighbors; gradient left zero there")
    if args.output:
        from xclab import Field
        f = Field()
        f.name = f"{field.name}|grad"
        f.units = field.units / parse_units("m")
        f.components = G.shape[1]
        f.values = G
        with open(args.output, "wb") as fout:
            fout.write(f.to_message().SerializeToString())
        print(f"wrote {args.output} (components={G.shape[1]})")
    _report(args, 21, {"gradient": {"shape": list(G.shape), "units": out_units,
                                    "underdetermined_nodes": under}},
            [args.field, args.mesh])


def cmd_divcurl(args):
    mesh, field = _load(args)
    div = divergence(mesh, field)  # [unit/m]
    crl = curl(mesh, field)        # [unit/m]
    du = (field.units / parse_units("m")).to_string()
    print(f"divergence of {field.name}: min={div.min():.10g} max={div.max():.10g} [{du}]")
    print(f"curl          : min={crl.min():.10g} max={crl.max():.10g} [{du}]  (vector, per node)")
    print(f"at node 0     : div={div[0]:.10g}  curl={[f'{v:.10g}' for v in crl[0]]}")
    if args.output:
        from xclab import Field
        base = os.path.splitext(args.output)[0]
        for suffix, vals in (("div", div.reshape(-1, 1)), ("curl", crl)):
            f = Field()
            f.name = f"{field.name}|{suffix}"
            f.units = field.units / parse_units("m")
            f.components = vals.shape[1]
            f.values = vals
            p = f"{base}.{suffix}.xco"
            with open(p, "wb") as fout:
                fout.write(f.to_message().SerializeToString())
            print(f"wrote {p}")
    _report(args, 21, {"divergence": {"min": float(div.min()), "max": float(div.max())},
                       "curl": {"min": float(crl.min()), "max": float(crl.max())}},
            [args.field, args.mesh])


def cmd_flux(args):
    mesh, field = _load(args)
    res = face_flux(mesh, field, region_id=args.region)
    print(f"flux of {field.name} through {len(res.faces)} faces [{res.units.to_string()}]")
    print(f"surface: {'closed' if res.closed_surface else 'open'}  "
          f"total area={res.areas_si.sum():.10g} m^2")
    for i, (f, a) in enumerate(zip(res.faces, res.area_vecs_si)):
        print(f"face {i:<3d}: verts={f.tolist()}  A=({a[0]:+.6g},{a[1]:+.6g},{a[2]:+.6g}) m^2  "
              f"flux={res.flux[i]:+.10g}")
    print(f"NET_FLUX {res.net_flux:.15g} [{res.units.to_string()}]")
    if res.closed_surface:
        div = divergence(mesh, field)
        vol = mesh.volume_si()
        gauss = float(div.mean()) * vol  # exact for constant divergence
        print(f"gauss check: mean(div)*V = {gauss:.15g}  residual = "
              f"{res.net_flux - gauss:+.3e}")
    _report(args, 21, {"flux": res.summary()}, [args.field, args.mesh])


def cmd_slice(args):
    mesh, field = _load(args)
    res = slice_field(mesh, field, center_si=args.center, normal_si=args.normal)
    print(f"slice of {field.name} on plane through {args.center} n={args.normal}: "
          f"{res.values.shape[0]} samples from {res.n_edges_checked} edges")
    if res.values.size:
        for p, v in zip(res.points_si, res.values):
            print(f"  ({p[0]:+.10g}, {p[1]:+.10g}, {p[2]:+.10g}) m -> {v.tolist()}")
    if args.output:
        f = res.to_field(name=f"{field.name}|slice", units=field.units)
        with open(args.output, "wb") as fout:
            fout.write(f.to_message().SerializeToString())
        print(f"wrote {args.output}")
    _report(args, 21, {"slice": {"samples": int(res.values.shape[0]),
                                 "edges_checked": res.n_edges_checked}},
            [args.field, args.mesh])


def cmd_units(args):
    u = parse_units(args.expr)
    print(f"{args.expr!r:24s} -> {u.to_string():20s} {u.dimension_string()}")
    if args.check:
        v = parse_units(args.check)
        ok = u.is_consistent(v)
        print(f"consistent with {args.check!r}: {ok}")
        if not ok:
            sys.exit(2)
    if args.to:
        v = parse_units(args.to)
        k = u.conversion_to(v)
        print(f"1 {u.to_string()} = {k:.15g} {v.to_string()}")


def cmd_tree(args):
    """Discover a saved project tree and report systems, frames and fields.

    Read-only: nothing is parsed beyond system headers, so this is safe on very
    large sessions. Unit provenance is shown per system because that is where
    the local-vs-global length-unit story actually lives.
    """
    try:
        session = discover(args.project)
    except SessionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    root = session.root
    print(f"project  : {root.name}  ({len(session.nodes) + 1} systems, "
          f"series '{root.series}')")
    for node in session.walk():
        rel = os.path.relpath(node.path, root.path)
        rel = "." if rel == os.curdir else rel
        sys_frames = node.frames()
        geo_frames = node.frames(GEOMETRY_SERIES) if args.geometry else []
        print(f"  {rel}")
        print(f"      units    : {length_unit_name(node.length_units)} "
              f"(enum {node.length_units}, {node.m_per_unit:g} m/unit)")
        for note in node.notes:
            print(f"      note     : {note}")
        if sys_frames:
            last = sys_frames[-1]
            fields = node.frame_fields(last)
            print(f"      frames   : {len(sys_frames)} system "
                  f"[{sys_frames[0]}..{last}]"
                  + (f", fields@{last}: {', '.join(fields)}" if fields else ", no fields"))
        for it in geo_frames:
            print(f"      geometry : frame {it} -> {', '.join(node.frame_fields(it, GEOMETRY_SERIES))}")
    if session.skipped_snapshots:
        print(f"  (skipped {len(session.skipped_snapshots)} auto-save snapshot director"
              f"{'y' if len(session.skipped_snapshots) == 1 else 'ies'})")
    return 0


def cmd_demo(args):
    import make_sample_data
    outdir = args.outdir
    make_sample_data.make_all(outdir)
    d = lambda p: os.path.join(outdir, p)
    # NOTE: cube_tet.xcg stores mm in mesh_control.length_units = 2; the
    # loader would pick that up on its own, but we pass the units explicitly
    # here to exercise the override path (see README, 'length-unit resolution').
    print("\n=== info ===")
    a = argparse.Namespace(mesh=d("cube_tet.xcg"), fields=[d("linear_T.xco")],
                           length_units=2, report=None, layout="auto")
    cmd_info(a)
    print("\n=== stats (linear_T) ===")
    a = argparse.Namespace(field=d("linear_T.xco"), mesh=d("cube_tet.xcg"),
                           length_units=2, report=None, layout="auto")
    cmd_stats(a)
    print("\n=== gradient (linear_T on tet mesh; expect 10,20,30 K/m) ===")
    a = argparse.Namespace(field=d("linear_T.xco"), mesh=d("cube_tet.xcg"),
                           length_units=2, report=None, layout="auto", output=None)
    cmd_gradient(a)
    print("\n=== divcurl (rotation_v; expect div=0, curl=(0,0,10)) ===")
    a = argparse.Namespace(field=d("rotation_v.xco"), mesh=d("cube_hex.xcg"),
                           length_units=None, report=None, layout="auto", output=None)
    cmd_divcurl(a)
    print("\n=== flux (uniform_v on hex cube; per-face 1,-1,2,-2,3,-3; net 0) ===")
    a = argparse.Namespace(field=d("uniform_v.xco"), mesh=d("cube_hex.xcg"),
                           length_units=None, report=None, layout="auto", region=None)
    cmd_flux(a)
    print("\n=== flux (linear_v on hex cube; net must equal V = 1 m^3) ===")
    a = argparse.Namespace(field=d("linear_v.xco"), mesh=d("cube_hex.xcg"),
                           length_units=None, report=None, layout="auto", region=None)
    cmd_flux(a)
    print("\n=== slice (linear_T at x=0.5 m; expect T = 305 + 20y + 30z) ===")
    a = argparse.Namespace(field=d("linear_T.xco"), mesh=d("cube_hex.xcg"),
                           length_units=None, report=None, layout="auto",
                           center=[0.5, 0.5, 0.5], normal=[1.0, 0.0, 0.0], output=None)
    cmd_slice(a)
    print("\ndemo complete")


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="xc-fieldlab",
        description="CAE field post-processing & dimensional analysis over XC-Messages.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p, need_mesh=True):
        if need_mesh:
            p.add_argument("--mesh", required=True, help="topology file (*.xcg)")
        p.add_argument("--length-units", type=_length_units, default=None,
                       help="override length units (m cm mm um km in ft yd mi or 0-8)")
        p.add_argument("--layout", choices=["auto", "interleaved", "planar"],
                       default="auto", help="Vector64 value layout")
        p.add_argument("--report", metavar="PATH", help="write a JSON provenance report")

    p = sub.add_parser("info", help="mesh/field summary")
    p.add_argument("mesh"); p.add_argument("fields", nargs="*")
    common(p, need_mesh=False); p.set_defaults(fn=cmd_info)

    p = sub.add_parser("stats", help="field extrema and moments")
    p.add_argument("field"); p.add_argument("--mesh", required=False, default=None)
    common(p, need_mesh=False); p.set_defaults(fn=cmd_stats)

    p = sub.add_parser("gradient", help="nodal WLS gradient")
    p.add_argument("field"); common(p)
    p.add_argument("-o", "--output", help="write result as a new .xco")
    p.set_defaults(fn=cmd_gradient)

    p = sub.add_parser("divcurl", help="divergence and curl of a vector field")
    p.add_argument("field"); common(p)
    p.add_argument("-o", "--output", help="write <base>.div.xco and <base>.curl.xco")
    p.set_defaults(fn=cmd_divcurl)

    p = sub.add_parser("flux", help="surface flux + net flux (Gauss check)")
    p.add_argument("field"); common(p)
    p.add_argument("--region", type=int, default=None, help="restrict to a region id")
    p.set_defaults(fn=cmd_flux)

    p = sub.add_parser("slice", help="planar cut samples")
    p.add_argument("field"); common(p)
    p.add_argument("--center", type=_vec, required=True, help="plane point x,y,z [m]")
    p.add_argument("--normal", type=_vec, required=True, help="plane normal x,y,z [m]")
    p.add_argument("-o", "--output", help="write samples as a new .xco")
    p.set_defaults(fn=cmd_slice)

    p = sub.add_parser("units", help="parse/compare/convert unit expressions")
    p.add_argument("expr"); p.add_argument("--check", help="consistency check against EXPR2")
    p.add_argument("--to", help="conversion factor to EXPR2")
    p.set_defaults(fn=cmd_units)

    p = sub.add_parser("tree", help="discover a saved project tree (systems, frames, fields)")
    p.add_argument("project", help="project directory holding <Name>.xcs")
    p.add_argument("--geometry", action="store_true",
                   help="list _geometry_data frames as well as the system series")
    p.set_defaults(fn=cmd_tree)

    p = sub.add_parser("demo", help="generate sample data and run the pipeline")
    p.add_argument("outdir", nargs="?", default="data")
    p.set_defaults(fn=cmd_demo)

    args = ap.parse_args(argv)
    try:
        # a command may report its own status (0 Complete, 3 Warning); honour it
        rc = args.fn(args)
        return int(rc) if rc else 0
    except (MeshError, FieldError, AnalysisError, UnitsError, SessionError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
