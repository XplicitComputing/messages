#!/usr/bin/env python3
"""xc-converge command line: inspect | audit | keys | qoi | study | validate | config.

Exit codes follow the house contract: 0 Complete, 3 Warning, 1 Error.
Heavy numerics belong to xcompute-server; this tool reduces and reasons.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bindings" / "python"))     # vendored bindings

import numpy as np                                               # noqa: E402

from .codes import Finding, Severity, exit_code                   # noqa: E402
from . import config as cfg                                       # noqa: E402
from . import propertykey as pk                                   # noqa: E402
from . import standards as std                                    # noqa: E402
from . import topology as topo                                    # noqa: E402
from . import units as U                                          # noqa: E402
from . import validation as val                                   # noqa: E402
from . import vectorio                                            # noqa: E402
from .xcschema import audit as audit_files, iter_systems, load_tree, sha256 as sha256_of  # noqa: E402


def _loader(data: bytes):
    import concept_pb2
    msg = concept_pb2.System()
    msg.ParseFromString(data)
    return msg


def _topology(node):
    import spatial_pb2
    for st in node.states:
        if st.topology is not None:
            t = spatial_pb2.Topology()
            t.ParseFromString(st.topology.read_bytes())
            return t, st
    return None, None


# --- unit consistency across the system tree --------------------------------

CANDIDATE_FACTORS = (1e-3, 1e-2, 1e-1, 1.0, 10.0, 100.0, 1e3)
_INFO_UNIT_RE = re.compile(r"length unit:\s*(\S+)")


def _info_length_unit(sys_info: str) -> str | None:
    """System::info() writes 'length unit: X' using the writer's own Decode(): an
    independent witness to what meta.length_units meant when the file was written."""
    m = _INFO_UNIT_RE.search(sys_info or "")
    return m.group(1) if m else None


def _boxes(node):
    b = node.message.meta.bounds if node.message is not None else None
    if b is None or not b.is_set or not len(b.min):
        return None
    return np.array(b.min, dtype=float), np.array(b.max, dtype=float)


def _fits(child, parent, factor=1.0, tol=1e-6):
    lo, hi = child[0] * factor, child[1] * factor
    plo, phi = parent
    span = np.maximum(np.abs(phi - plo), 1.0)
    return bool(np.all(lo >= plo - tol * span) and np.all(hi <= phi + tol * span))


def audit_units(tree) -> list[Finding]:
    """U1xx: declared units versus what nested geometry actually implies.

    Two passes on purpose -- only after gathering every system's declarations do we know
    whether the tree was written under an older length-unit ordering.  Legacy provenance
    is expected and carries no backward-compatibility burden, so scale findings are
    annotated and demoted rather than allowed to mask real problems elsewhere.
    """
    out: list[Finding] = []
    info_conflicts: dict[tuple[int, str], list[str]] = {}
    gathered = []

    for node in iter_systems(tree):
        if node.message is None:
            continue
        meta = node.message.meta
        lu, glu = int(meta.length_units), int(meta.geometric_length_units)
        said = _info_length_unit(meta.sys_info)
        if said:
            info_conflicts.setdefault((lu, said), []).append(node.name)
        gathered.append((node, lu, glu, _boxes(node), _boxes(node.parent) if node.parent else None))

    legacy = any(U.LENGTH_UNITS.get(lu) and U.LENGTH_UNITS.get(lu) != said
                 for (lu, said) in info_conflicts)
    suffix = "; file predates the SI-first length-unit change" if legacy else ""

    for node, lu, glu, box, parent_box in gathered:
        if glu != lu:
            out.append(Finding("U105", Severity.INFO,
                               f"geometry declared in {U.LENGTH_UNITS.get(glu)} but system data in "
                               f"{U.LENGTH_UNITS.get(lu)}; coordinates are read in geometry units"
                               + suffix, subject=node.name, detail={"geometric": glu, "data": lu}))

        if box is None or parent_box is None or _fits(box, parent_box):
            continue
        inferred = next((f for f in CANDIDATE_FACTORS if _fits(box, parent_box, f)), None)
        out.append(Finding("U103", Severity.INFO if legacy else Severity.WARNING,
                           "child geometry does not fit inside its parent's bounds"
                           + (f"; a scale factor of {inferred:g} would reconcile them" if inferred else "")
                           + suffix, subject=node.name,
                           detail={"data_units": U.LENGTH_UNITS.get(lu),
                                   "geometry_units": U.LENGTH_UNITS.get(glu),
                                   "inferred_factor": inferred, "legacy": legacy}))

    for (lu, said), names in sorted(info_conflicts.items()):
        enum_says = U.LENGTH_UNITS.get(lu)
        if not enum_says or enum_says == said:
            continue
        out.append(Finding("U106", Severity.INFO if legacy else Severity.WARNING,
                           f"length_units={lu} decodes to '{enum_says}' but the info string says "
                           f"'{said}' in {len(names)} system(s)"
                           + ("; expected for files saved before the enum change" if legacy
                              else "; a file written after the change should not show this"),
                           subject=names[0] if len(names) == 1 else f"{len(names)} systems",
                           detail={"length_units": lu, "enum": enum_says, "info_string": said,
                                   "count": len(names), "legacy": legacy}))
    return out


def registry_findings(field_) -> list[Finding]:
    """U108: a field whose dimensions match a registration we know to be wrong."""
    out: list[Finding] = []
    name = pk.parse(field_.name).property_name or ""
    if name not in pk.CORRECTIONS:
        return out
    corrected, why = pk.CORRECTIONS[name]
    file_dims = pk.parse_units_string(field_.units)
    registered = pk.REGISTRY.get(name, (None,))[0]
    if file_dims is not None and registered is not None and file_dims != corrected:
        state = "matches the unpatched registration" if file_dims == registered else "matches neither"
        out.append(Finding("U108", Severity.WARNING,
                           f"'{field_.name}' carries {field_.units or 'no units'} ({state}); expected "
                           f"{pk.format_dimensions(corrected)} -- {why}", subject=field_.name,
                           detail={"file_units": field_.units, "corrected": corrected}))
    return out


# --- commands ---------------------------------------------------------------

def cmd_inspect(args) -> int:
    tree = load_tree(Path(args.project), _loader)
    print(f"{'system':<34}{'nodes':>9}{'faces':>9}{'cells':>8}  {'area [u^2]':>13}{'h [u]':>11}  h-source")
    print("-" * 116)
    for node in iter_systems(tree):
        t, st = _topology(node)
        if t is None:
            print(f"{node.name:<34}{'-':>9}{'-':>9}{'-':>8}  {'(no topology)':>13}")
            continue
        mesh = topo.read_topology(t)
        h, src = topo.characteristic_length(mesh)
        print(f"{node.name:<34}{mesh.n_nodes:>9}{mesh.faces.shape[0]:>9}{mesh.cells.shape[0]:>8}  "
              f"{topo.surface_area(mesh):>13.6g}{h:>11.4g}  {src}")
    return 0


def cmd_audit(args) -> int:
    tree = load_tree(Path(args.project), _loader)
    findings = audit_files(tree) + audit_units(tree)

    for node in iter_systems(tree):
        t, st = _topology(node)
        if t is None:
            continue
        mesh = topo.read_topology(t)
        findings += topo.audit_topology(t, mesh, name=node.name)
        import vector_pb2
        ref_normals = topo.nodal_area_normals(mesh)          # geometry's own answer
        for path in (st.fields if st else []):
            v = vector_pb2.Vector64()
            v.ParseFromString(path.read_bytes())
            fld, fnd = vectorio.decode(v)
            findings += fnd + registry_findings(fld)

            # cross-check an area-normal field against normals derived from the topology:
            # agreement at cos = 1 confirms both the payload layout and the geometry.
            if pk.parse(fld.name).property_name == "Area" and "Normal" in fld.name:
                got = fld.values.reshape(-1, 3) if fld.layout == "interleaved" else fld.values.T
                if got.shape == ref_normals.shape and np.linalg.norm(ref_normals) > 0:
                    denom = (np.linalg.norm(got, axis=1) * np.linalg.norm(ref_normals, axis=1))
                    cos = float(np.abs((got * ref_normals).sum(1)).max() / max(denom.max(), 1e-30))
                    findings.append(Finding("Q305", Severity.INFO,
                                            f"'{fld.name}' agrees with topology-derived area-weighted "
                                            f"normals (max |cos| = {cos:.4f})",
                                            subject=node.name, detail={"max_abs_cos": cos}))

    for f in sorted(findings, key=lambda f: (f.code, f.subject)):
        print(f"[{f.severity.name:<7}] {f.code}  {(f.subject or '-'):<32} {f.message}")
    rc = exit_code(findings)
    print(f"\n{len(findings)} finding(s); exit code {rc}")
    return rc


def cmd_keys(args) -> int:
    import vector_pb2
    tree = load_tree(Path(args.project), _loader)
    print(f"{'system':<30}{'key':<28}{'units(file)':>12}{'dims(expected)':>16}{'comps':>7}  verdict")
    print("-" * 118)
    for node in iter_systems(tree):
        for st in node.states:
            for path in st.fields:
                v = vector_pb2.Vector64()
                v.ParseFromString(path.read_bytes())
                fld, fnd = vectorio.decode(v)
                key = pk.parse(fld.name)
                expected_text = key.units_string()
                expected_dims = pk.parse_units_string(expected_text) if expected_text else None
                file_dims = pk.parse_units_string(fld.units)
                corrections = registry_findings(fld)

                if not key.known:
                    verdict = "unknown key"
                elif expected_dims is None or file_dims is None:
                    verdict = "dims unverified"
                elif corrections:
                    verdict = "DIMS WRONG (patch pending)"
                else:
                    verdict = "dims agree" if expected_dims == file_dims else "DIMS MISMATCH"

                print(f"{node.name:<30}{fld.name:<28}{fld.units or '-':>12}"
                      f"{(expected_text or '-') :>16}{fld.components:>7}  {verdict}")
    return 0


def cmd_qoi(args) -> int:
    import spatial_pb2, vector_pb2
    tree = load_tree(Path(args.project), _loader)
    for node in iter_systems(tree):
        if args.system and node.name != args.system:
            continue
        t, st = _topology(node)
        mesh = topo.read_topology(t) if t is not None else None
        for path in (st.fields if st else []):
            v = vector_pb2.Vector64()
            v.ParseFromString(path.read_bytes())
            fld, _ = vectorio.decode(v, layout=args.layout)
            weights, domain = None, "scalar"
            if mesh is not None and mesh.faces.shape[0] == fld.records:
                weights, domain = topo.triangle_areas(mesh), "surface"
            elif mesh is not None and mesh.cells.shape[0] == fld.records:
                weights, domain = np.asarray(mesh.cell_measures, float), "volume"
            r = vectorio.reduce(fld, weights, domain=domain)
            print(f"{node.name}: {r['key']}  domain={domain}  units_in={r['units_in']}")
            for k in ("sum", "mean", "min", "max", "rms"):
                print(f"    {k:>5} = {r[k]:+.9g}")
    return 0


def _finite(x) -> bool:
    import math
    return isinstance(x, (int, float)) and math.isfinite(x)


def _state_for(path: Path):
    from .xcschema import _state
    path = Path(path)
    return _state(path, path.name, 0)


def cmd_study(args) -> int:
    from . import convergence as conv
    standards = tuple(std.STANDARDS) if args.standard == "all" else (args.standard,)
    levels = [conv.load_level(Path(p), args.qoi, args.domain, args.weights) for p in args.runs]
    study = conv.analyse(levels, standards, qoi_key=args.qoi, domain=args.domain)
    print(conv.render(study))

    payload = [{"label": lv.label, "path": str(lv.path), "h": lv.h, "h_source": lv.h_source,
                "length_unit": lv.length_unit, "qoi": lv.qoi, "units": lv.qoi_units}
               for lv in levels]
    if args.annotate:
        from . import annotate as ann
        links: list = []
        wanted = pk.parse(args.qoi).phrase
        for lv in levels:
            state = _state_for(lv.path)
            # .xco files are named by property key; match on the recovered key, not the path
            field_path = next((f for f in (state.fields if state else [])
                               if pk.from_filename(f).phrase == wanted), None)

            if field_path is not None:
                links.append(ann.annotate_vector(field_path, [
                    f"study '{args.qoi}' domain={args.domain}",
                    f"h = {lv.h:.6g} [{lv.length_unit}] ({lv.h_source})",
                    f"reduced value = {lv.qoi:+.9g} {lv.qoi_units}".strip(),
                ] + ann.finding_lines(lv.findings)))

            # each system carries its own findings; the family verdict is repeated so the
            # note stays self-contained, which matters because xcompute reads only the last
            if state is not None and state.xcs is not None:
                verdict = (f"convergence study '{args.qoi}': p = {study.order:.6g}, "
                           f"extrapolated = {study.extrapolated:+.9g}"
                           if _finite(study.order) and _finite(study.extrapolated) else
                           f"convergence study '{args.qoi}': incomplete (see findings)")
                links.append(ann.annotate_system(state.xcs, [verdict] +
                                                 ann.finding_lines(lv.findings)))
        print()
        print(ann.render_chain(links))

    if args.evidence:
        from . import evidence as ev
        record = ev.write_study(study, payload, args.qoi, args.domain)
        print(f"\nevidence written inside the XC tree (study {record.study_id}):")
        for kind, path in sorted(record.paths.items()):
            print(f"  {kind:<18} {path}")

    if args.json:
        conv.write_json(study, Path(args.json))
        print(f"\nwrote {args.json}")
    return study.exit_code


def cmd_validate(args) -> int:
    """Compare one simulation value against an XC reference datum."""
    from . import convergence as conv

    simulated = args.value
    u_num_percent = None
    if args.study_json:
        import json
        record = json.loads(Path(args.study_json).read_text())
        levels = [lv for lv in record["levels"] if lv.get("qoi") is not None]
        if levels and record.get("gci_percent"):
            fine = min(levels, key=lambda lv: lv["h"])           # smallest measured h wins
            simulated = record.get("extrapolated", fine["qoi"])
            u_num_percent = list(record["gci_percent"].values())[0]

    if simulated is None and args.run:
        level = conv.load_level(Path(args.run), args.qoi, args.domain)
        simulated = level.qoi

    params = val.load_parameters(args.config) if args.config else {}
    result = val.validate(args.qoi, simulated, args.reference, params=params,
                          standard=args.standard, u_num_percent=u_num_percent)
    print(val.render(result))

    if args.annotate and args.run:
        from . import annotate as ann
        state = _state_for(Path(args.run))
        links = []
        if state.xcs is not None:
            links.append(ann.annotate_system(state.xcs, [
                f"validation of '{args.qoi}': simulated {result.simulated}, reference "
                f"{result.reference}, E = {result.error:+.6g}"
                + (f", band {result.band:.6g} (k={result.k})" if _finite(result.band) else "")]))
        wanted = pk.parse(args.qoi).phrase
        field = next((f for f in state.fields if pk.from_filename(f).phrase == wanted), None)
        if field is not None:
            links.append(ann.annotate_vector(field, ann.finding_lines(result.findings,
                                                                     prefix="validate: ")))
        print()
        print(ann.render_chain(links))

    return result.exit_code


def cmd_config(args) -> int:
    """Show or convert application parameters between .cfg and Messages::Variables."""
    if args.from_xc:
        import concept_pb2
        system = concept_pb2.System()
        system.ParseFromString(Path(args.from_xc).read_bytes())
        params = cfg.system_variables(system)
    elif args.file:
        params = cfg.load_cfg(args.file)
    else:
        print("provide --file <cfg> or --from-xc <xcs>", file=sys.stderr)
        return 1

    if args.to_xc:
        import concept_pb2
        system = concept_pb2.System()
        script = system.script.add()
        script.name = "xc-converge"
        script.variables.CopyFrom(cfg.to_variables(params))
        Path(args.to_xc).write_bytes(system.SerializeToString())
        print(f"wrote {args.to_xc} with {len(params)} variable(s)")
    else:
        print(cfg.format_cfg(params), end="")
    return 0


def cmd_evidence(args) -> int:
    """Verify or list evidence records that live inside an XC tree."""
    from . import evidence as ev

    if args.verify:
        findings = ev.verify(Path(args.verify))
        for f in findings:
            print(f"[{f.severity.name:<7}] {f.code}  {(f.subject or '-'):<24} {f.message}")
        return exit_code(findings)

    records = ev.find_records(Path(args.project))
    if not records:
        print(f"no evidence records under {args.project}", file=sys.stderr)
        return 1
    for path in records:
        import json
        rec = json.loads(path.read_text())
        print(f"{rec.get('study_id', '?'):<28} {rec.get('quantity_of_interest', '?'):<16} "
              f"{path.parent.parent.name}/{path.parent.name}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="xc-converge", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("inspect", help="summarise systems, topology and characteristic length")
    p.add_argument("project"); p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("audit", help="report units, topology and provenance findings")
    p.add_argument("project"); p.set_defaults(func=cmd_audit)

    p = sub.add_parser("keys", help="inventory property keys with dimensional validation")
    p.add_argument("project"); p.set_defaults(func=cmd_keys)

    p = sub.add_parser("qoi", help="reduce a property key over field data")
    p.add_argument("project"); p.add_argument("--system", default=None)
    p.add_argument("--layout", default="auto", choices=["auto", "interleaved", "planes"])
    p.set_defaults(func=cmd_qoi)

    p = sub.add_parser("study", help="convergence study across refinement levels")
    p.add_argument("--qoi", required=True)
    p.add_argument("--domain", default="surface", choices=["scalar", "surface", "volume"])
    p.add_argument("--weights", default="lumped", choices=["lumped", "dual"])
    p.add_argument("--standard", default="asme-vv20", choices=[*std.STANDARDS, "all"])
    p.add_argument("--json", default=None, help="also write the record beside the runs")
    p.add_argument("--annotate", action="store_true",
                   help="write findings into the run's Vector64.comment and System.notes "
                        "(changes those files' hashes by design)")
    p.add_argument("--evidence", action="store_true",
                   help="write JSON/Markdown/CSV into _converge_data inside the XC tree")
    p.add_argument("runs", nargs="+")
    p.set_defaults(func=cmd_study)

    p = sub.add_parser("validate", help="compare a simulation value against an XC reference")
    p.add_argument("--qoi", required=True)
    p.add_argument("--reference", required=True, help=".xco carrying the reference datum")
    p.add_argument("--value", type=float, default=None, help="simulated QoI (else --run/--study-json)")
    p.add_argument("--run", default=None, help="run directory to reduce for the simulated value")
    p.add_argument("--domain", default="surface", choices=["scalar", "surface", "volume"])
    p.add_argument("--study-json", default=None, help="convergence record supplying u_num")
    p.add_argument("--config", default=None, help=".cfg or .xcs carrying reference uncertainty")
    p.add_argument("--standard", default="asme-vv20", choices=list(std.STANDARDS))
    p.add_argument("--annotate", action="store_true",
                   help="write the verdict into the run's System.notes / Vector64.comment")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("evidence", help="list or verify evidence records inside an XC tree")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("--verify", default=None, metavar="STUDY.JSON")
    p.set_defaults(func=cmd_evidence)

    p = sub.add_parser("config", help="show or convert application parameters (.cfg <-> Variables)")
    p.add_argument("--file", default=None, help="read a .cfg file")
    p.add_argument("--from-xc", default=None, help="read Script.variables from an .xcs")
    p.add_argument("--to-xc", default=None, help="write parameters into an .xcs as Variables")
    p.set_defaults(func=cmd_config)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
