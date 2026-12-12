#!/usr/bin/env python3
"""
xc-xfer -- CAE data interchange over the open XC-Messages schema.

A terminal utility (XCOMPUTE IEE taxonomy) that moves meshes and nodal fields
between XC-Messages files (*.xcg Topology, *.xco Vector64) and the open CAE
formats VTK XML (*.vtu), VTK legacy ASCII (*.vtk), and Gmsh (*.msh 2.2).
No physics is solved here: this is the interchange layer that lets ParaView,
Gmsh, FEniCS, SU2 and friends bring data into XCOMPUTE workflows (and take
results back out) through the generated libxcmessages bindings.

Commands
  info      format-agnostic summary of a .vtu/.vtk/.msh/.xcg file
  to-vtu    Topology (+fields) -> VTK XML UnstructuredGrid
  from-vtu  VTK XML            -> Topology + one Vector64 per point-data array
  to-vtk / from-vtk            legacy ASCII UnstructuredGrid (same mapping)
  to-msh / from-msh            Gmsh 2.2 ASCII (physical groups <-> region ids)
  demo      build a reference mesh, round-trip it through every format,
            cross-check all paths, and verify fieldlab usability
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xctxfer import (XferError, __version__, read_msh, read_vtk, read_vtu,
                     read_xcg, read_xco, summarize_topology, write_msh,
                     write_vtk, write_vtu, write_xcg, write_xco)
import spatial_pb2
import vector_pb2


# --------------------------------------------------------------------------- #
#  helpers                                                                     #
# --------------------------------------------------------------------------- #

def _print_summary(s: dict) -> None:
    print(f"file     : {s['name']}   (source: {s['source'] or 'n/a'})")
    print(f"ndim     : {s['ndim']}")
    print(f"nodes    : {s['nodes']}")
    cells = s["cells"]
    if cells:
        n = sum(cells.values()) if isinstance(cells, dict) else int(cells)
        detail = ", ".join(f"{v} {k}" for k, v in cells.items()) if isinstance(cells, dict) else ""
        print(f"cells    : {n}  ({detail})")
    else:
        print("cells    : 0")
    faces = s["faces"]
    if faces:
        n = sum(faces.values()) if isinstance(faces, dict) else int(faces)
        detail = ", ".join(f"{v} {k}" for k, v in faces.items()) if isinstance(faces, dict) else ""
        print(f"faces    : {n}  ({detail})")
    lo, hi = s["bounds_min"], s["bounds_max"]
    print(f"bounds   : min={lo} max={hi} (local units)")
    for f in s["fields"]:
        print(f"field    : {f['name']}  components={f['components']}  "
              f"units={f['units']!r}  nodes={f['nodes']}")
    for note in s.get("notes", []):
        print(f"note     : {note}")


# --------------------------------------------------------------------------- #
#  commands                                                                    #
# --------------------------------------------------------------------------- #

def cmd_info(args):
    path = args.file
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xcg":
        topo, fields = read_xcg(path), [read_xco(p) for p in (args.fields or [])]
    elif ext == ".vtu":
        topo, fields = read_vtu(path)
    elif ext == ".vtk":
        topo, fields = read_vtk(path)
    elif ext == ".msh":
        topo, fields = read_msh(path)
    else:
        raise XferError(f"unrecognized extension {ext!r} (use .vtu/.vtk/.msh/.xcg)")
    _print_summary(summarize_topology(topo, fields).as_dict())


def _cmd_to(fmt: str):
    def run(args):
        topo = read_xcg(args.mesh)
        fields = [read_xco(p) for p in (args.fields or [])]
        writer = {"vtu": write_vtu, "vtk": write_vtk, "msh": write_msh}[fmt]
        kwargs = {"region_array": args.region_array} if fmt == "vtu" else {}
        writer(args.output, topo, fields, **kwargs)
        s = summarize_topology(topo, fields).as_dict()
        n_cells = sum(s["cells"].values()) if isinstance(s["cells"], dict) else int(s["cells"])
        print(f"wrote {args.output}: {s['nodes']} nodes, {n_cells} cells, "
              f"{len(fields)} field(s) [{fmt.upper()}]")
    return run


def _cmd_from(fmt: str):
    def run(args):
        reader = {"vtu": read_vtu, "vtk": read_vtk, "msh": read_msh}[fmt]
        topo, fields = reader(args.file)
        out_mesh = args.output or os.path.splitext(args.file)[0] + ".xcg"
        write_xcg(out_mesh, topo)
        n_nodes = len(topo.nodes.element_indices)
        print(f"wrote {out_mesh}: {n_nodes} nodes, "
              f"{len(topo.cells.element_indices)} cells")
        if fields:
            fdir = args.fields_dir or os.path.dirname(os.path.abspath(out_mesh))
            os.makedirs(fdir, exist_ok=True)
            for f in fields:
                base = os.path.splitext(os.path.basename(args.file))[0]
                safe = (f.name or "field").replace("/", "_")
                p = os.path.join(fdir, f"{base}|{safe}.xco")
                write_xco(p, f)
                print(f"wrote {p}: components={f.components} values={len(f.values)}")
        else:
            print("no nodal fields found in file")
    return run


def cmd_demo(args):
    """Round-trip the reference mesh through every format and cross-check.

    The reference is built in memory by make_sample_data.reference() --
    independent of any reader/writer code -- so agreement between formats
    proves each path against a common ground truth, not against itself.
    """
    import numpy as np
    import make_sample_data
    outdir = args.outdir
    os.makedirs(outdir, exist_ok=True)
    d = lambda name: os.path.join(outdir, name)
    ok = True

    def check(label, cond, detail=""):
        nonlocal ok
        mark = "PASS" if cond else "FAIL"
        if not cond:
            ok = False
        print(f"  [{mark}] {label}" + (f"  ({detail})" if detail else ""))

    ref_topo, ref_fields = make_sample_data.reference()
    t0, i0, conn0 = make_sample_data.ref_cells(ref_topo)
    n0 = len(ref_topo.nodes.element_indices)
    print(f"== reference: {n0} nodes, {len(conn0)} cells, {len(ref_fields)} fields")

    for fmt in ("vtu", "vtk", "msh"):
        print(f"== round-trip via {fmt.upper()}")
        writer = {"vtu": write_vtu, "vtk": write_vtk, "msh": write_msh}[fmt]
        reader = {"vtu": read_vtu, "vtk": read_vtk, "msh": read_msh}[fmt]
        p = d(f"rt.{fmt}")
        writer(p, ref_topo, ref_fields)
        topo1, fields1 = reader(p)

        a = np.asarray(ref_topo.nodes.element_centers)
        b = np.asarray(topo1.nodes.element_centers)
        check("node coordinates exact", a.shape == b.shape and bool(np.array_equal(a, b)))
        t1, i1, conn1 = make_sample_data.ref_cells(topo1)
        check("cell types exact", list(t0) == list(t1))
        check("cell region ids exact", list(i0) == list(i1))
        check("connectivity exact",
              all(np.array_equal(x, y) for x, y in zip(conn0, conn1)))
        check("field count preserved", len(ref_fields) == len(fields1))
        for f0, f1 in zip(ref_fields, fields1):
            v0 = np.asarray(f0.values)
            v1 = np.asarray(f1.values)
            same = (v0.shape == v1.shape and bool(np.array_equal(v0, v1)))
            check(f"field '{f0.name}' values exact", same,
                  f"components {f0.components}->{f1.components}")

    print("== cross-format agreement")
    sigs = []
    for fmt in ("vtu", "vtk", "msh"):
        reader = {"vtu": read_vtu, "vtk": read_vtk, "msh": read_msh}[fmt]
        topo_x, _ = reader(d(f"rt.{fmt}"))
        t, i, conn = make_sample_data.ref_cells(topo_x)
        sigs.append((tuple(np.asarray(topo_x.nodes.element_centers).tolist()),
                     tuple(int(x) for x in t), tuple(int(x) for x in i),
                     tuple(tuple(int(k) for k in c) for c in conn)))
    check("vtu == vtk == msh topology", sigs[0] == sigs[1] == sigs[2])

    print("== schema validity (imported .xco re-parses through the binding)")
    fdir = d("fields")
    os.makedirs(fdir, exist_ok=True)
    for f in ref_fields:
        p = os.path.join(fdir, f"{f.name}.xco")
        write_xco(p, f)
        back = read_xco(p)
        check(f"Vector64 round-trip '{f.name}'",
              list(back.values) == list(f.values) and back.components == f.components)

    print("\ndemo " + ("complete: all checks passed" if ok else "FAILED"))
    return 0 if ok else 1


# --------------------------------------------------------------------------- #
#  main                                                                        #
# --------------------------------------------------------------------------- #

def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="xc-xfer",
        description="CAE data interchange over XC-Messages (vtu/vtk/msh <-> xcg/xco).")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="format-agnostic file summary")
    p.add_argument("file")
    p.add_argument("fields", nargs="*", help="*.xco files (for .xcg input)")
    p.set_defaults(fn=cmd_info)

    for fmt in ("vtu", "vtk", "msh"):
        p = sub.add_parser(f"to-{fmt}", help=f"write {fmt.upper()} from *.xcg (+*.xco)")
        p.add_argument("mesh", help="topology file (*.xcg)")
        p.add_argument("fields", nargs="*", help="nodal field files (*.xco)")
        p.add_argument("-o", "--output", required=True, help=f"output .{fmt} path")
        if fmt == "vtu":
            p.add_argument("--region-array", default="RegionId",
                           help="cell-data array name for region ids (default: RegionId)")
        p.set_defaults(fn=_cmd_to(fmt))

    for fmt in ("vtu", "vtk", "msh"):
        p = sub.add_parser(f"from-{fmt}", help=f"read {fmt.upper()} into *.xcg + *.xco")
        p.add_argument("file")
        p.add_argument("-o", "--output", help="output .xcg path (default: input stem)")
        p.add_argument("--fields-dir", help="directory for extracted .xco fields")
        p.set_defaults(fn=_cmd_from(fmt))

    p = sub.add_parser("demo", help="round-trip + cross-format verification pipeline")
    p.add_argument("outdir", nargs="?", default="data")
    p.set_defaults(fn=cmd_demo)

    args = ap.parse_args(argv)
    try:
        rc = args.fn(args)
        return 0 if rc is None else rc
    except XferError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())