#!/usr/bin/env python3
"""xc-world -- planet generator, asset writer and validator for XC-Messages worlds.

Exit codes follow the platform Status convention used across apps/:
    0 Complete | 3 Warning | anything else Error. Piped runs must preserve status.

Subcommands:
    generate        build a deterministic world package (.xcs + .xcg + .xco fields)
    info            dump topology/tree statistics and field summaries from a package
    validate        run the package gate; 0 clean, 3 warnings, 1 errors
    render-preview  CPU sphere-trace the package to a PNG (offline proof of assets)
    dump-fixture    emit parity fixtures (program + points + expected distances) for tests
    serve-web       convenience static server for web/ (viewer + editor)
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import xcw_sdf as S
from xcw_gen import generate_world, DEFAULT_PARAMS
from xcw_assets import (write_package, validate_package, read_xcg, read_xco,
                        read_xcs, GEOM_DIR)

EXIT_OK, EXIT_WARN, EXIT_ERR = 0, 3, 1


def _pkg_paths(pkg):
    """Accept a package dir or a bare .xcg/.xcs path; return (dir, xcg_path)."""
    if os.path.isdir(pkg):
        gdir = os.path.join(pkg, GEOM_DIR)
        xcgs = sorted(f for f in os.listdir(gdir) if f.endswith(".xcg")) if os.path.isdir(gdir) else []
        return pkg, (os.path.join(gdir, xcgs[0]) if xcgs else None)
    return os.path.dirname(os.path.abspath(pkg)), os.path.abspath(pkg)


def cmd_generate(args):
    params = {}
    for key in DEFAULT_PARAMS:
        val = getattr(args, key.replace("-", "_"), None)
        if val is not None:
            params[key] = val
    topo, meta = generate_world(args.seed, params or None)
    paths = write_package(args.out, args.name or f"world_{args.seed}", topo, meta,
                          n_dirs=args.dirs)
    print(f"[1/3] generated seed={args.seed}: {meta['node_count']} nodes / "
          f"{meta['leaf_count']} leaves; relief={meta['relief_m']/1e3:.1f} km")
    for rel in paths.values():
        size = os.path.getsize(os.path.join(args.out, rel))
        print(f"      {rel}  ({size:,} bytes)")
    errors, warnings = validate_package(args.out)
    for w in warnings:
        print(f"[warn] {w}")
    for e in errors:
        print(f"[error] {e}", file=sys.stderr)
    if errors:
        return EXIT_ERR
    print("[3/3] validate: " + ("OK" if not warnings else f"{len(warnings)} warning(s)"))
    return EXIT_OK if not warnings else EXIT_WARN


def cmd_info(args):
    pkg_dir, xcg_path = _pkg_paths(args.target)
    if xcg_path is None:
        print("[error] no .xcg found", file=sys.stderr)
        return EXIT_ERR
    topo = read_xcg(xcg_path)
    ctx = S.leaf_centers_and_params(topo)
    prog = S.flatten_shape(topo.implicit_shape, ctx)
    hist = {}
    for nd in prog["nodes"]:
        name = S.OP_NAMES.get(nd["op"], f"op{nd['op']}")
        hist[name] = hist.get(name, 0) + 1
    print(f"topology : {topo.name}  (ndim={topo.ndim}, nodes={len(topo.nodes.element_types)})")
    print(f"info     : {topo.info}")
    print(f"tree     : {len(prog['nodes'])} flattened nodes, post-order verified")
    for name in sorted(hist, key=lambda k: -hist[k]):
        print(f"           {name:>18} x {hist[name]}")
    gdir = os.path.join(pkg_dir, GEOM_DIR)
    if os.path.isdir(gdir):
        for fn in sorted(os.listdir(gdir)):
            if fn.endswith(".xco"):
                vec = read_xco(os.path.join(gdir, fn))
                comp = vec.components or 1
                print(f"field    : {fn}  Vector64 name={vec.name!r} "
                      f"[{len(vec.values)//comp} x {comp}] units={vec.units!r} "
                      f"size_hint={list(vec.size_hint)}")
    return EXIT_OK


def cmd_validate(args):
    errors, warnings = validate_package(args.target)
    for w in warnings:
        print(f"[warn] {w}")
    for e in errors:
        print(f"[error] {e}", file=sys.stderr)
    if errors:
        print(f"validate: FAIL ({len(errors)} error(s), {len(warnings)} warning(s))")
        return EXIT_ERR
    if warnings:
        print(f"validate: PASS with {len(warnings)} warning(s)")
        return EXIT_WARN
    print("validate: PASS (no findings)")
    return EXIT_OK


def cmd_render(args):
    from xcw_render import render_preview, continent_dirs_from_package
    look = None
    if args.look_at_continent is not None or args.auto_aim:
        dirs, _meta = continent_dirs_from_package(args.target)
        if dirs:
            i = 0 if args.look_at_continent is None else args.look_at_continent
            look = dirs[i % len(dirs)]
        elif args.look_at_continent is not None:
            print("[warn] package carries no recoverable continent dirs; using manual camera",
                  file=sys.stderr)
    stats = render_preview(args.target, args.out, width=args.width, height=args.height,
                           yaw=args.yaw, pitch=args.pitch, steps=args.steps, look_at_dir=look)
    print(f"rendered {stats['hits']}/{stats['rays']} rays hit "
          f"({100*stats['hit_fraction']:.1f}%) -> {args.out}")
    return EXIT_OK


def cmd_dump_fixture(args):
    """Emit the parity fixture consumed by tests/parity_test.mjs (node)."""
    import numpy as np
    if args.seed:
        topo, meta = generate_world(args.seed)
    else:
        _, xcg_path = _pkg_paths(args.target)
        topo = read_xcg(xcg_path)
        meta = {"seed": "fixture", "radius_m": 6371000.0}
    ctx = S.leaf_centers_and_params(topo)
    prog = S.flatten_shape(topo.implicit_shape, ctx)

    # deterministic sample points: seeded grid + fibonacci shell (no wall clock)
    rng = np.random.default_rng(20261223)
    pts_grid = rng.uniform(-1.4e7, 1.4e7, size=(args.points // 2, 3))
    g = 3.141592653589793 * (3 - 5 ** 0.5)
    shell = []
    n = args.points - len(pts_grid)
    for i in range(n):
        y = 1 - 2 * (i + 0.5) / n
        r = max(0.0, 1 - y * y) ** 0.5
        th = g * i
        shell.append([np.cos(th) * r * 7e6, y * 7e6, np.sin(th) * r * 7e6])
    pts = np.vstack([pts_grid, np.asarray(shell)])
    d = S.eval_flat(prog, pts)

    fixture = {
        "meta": {"kind": "xc-world-parity-v1", "seed": meta.get("seed"),
                 "node_count": len(prog["nodes"])},
        "program": prog,
        "points": pts.tolist(),
        "expected": d.tolist(),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(fixture, f)
    print(f"fixture: {len(prog['nodes'])} nodes x {len(pts)} points -> {args.out}")
    return EXIT_OK


def cmd_serve_web(args):
    import http.server
    import functools
    root = os.path.dirname(os.path.abspath(__file__))
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=root)
    with http.server.ThreadingHTTPServer(("", args.port), handler) as httpd:
        print(f"serving {root} at http://localhost:{args.port}/web/  (ctrl-c to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return EXIT_OK


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xc-world", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="build a deterministic world package")
    g.add_argument("--seed", required=True)
    g.add_argument("--name")
    g.add_argument("--out", default=os.path.join("data", "worlds"))
    g.add_argument("--dirs", type=int, default=20480, help="sampling directions for .xco fields")
    g.add_argument("--radius-m", dest="radius_m", type=float)
    g.add_argument("--continents", type=int)
    g.add_argument("--mountain-chains", dest="mountain_chains", type=int)
    g.add_argument("--craters", type=int)
    g.add_argument("--canyons", type=int)
    g.add_argument("--boulders", type=int)
    g.set_defaults(func=cmd_generate)

    i = sub.add_parser("info", help="dump topology/tree/field statistics")
    i.add_argument("target", help="package dir or .xcg path")
    i.set_defaults(func=cmd_info)

    v = sub.add_parser("validate", help="run the package gate (0 ok / 3 warn / 1 err)")
    v.add_argument("target", help="package dir")
    v.set_defaults(func=cmd_validate)

    r = sub.add_parser("render-preview", help="CPU sphere-trace a PNG preview")
    r.add_argument("target", help="package dir")
    r.add_argument("--out", default="preview.png")
    r.add_argument("--width", type=int, default=960)
    r.add_argument("--height", type=int, default=540)
    r.add_argument("--yaw", type=float, default=0.6)
    r.add_argument("--pitch", type=float, default=0.25)
    r.add_argument("--steps", type=int, default=192)
    r.add_argument("--look-at-continent", dest="look_at_continent", type=int, default=None,
                   help="aim the camera at continent i (recovered deterministically from .xcs notes)")
    r.add_argument("--auto-aim", dest="auto_aim", action="store_true",
                   help="aim at continent 0 when recoverable")
    r.set_defaults(func=cmd_render)

    f = sub.add_parser("dump-fixture", help="emit parity fixtures for the JS mirror tests")
    f.add_argument("target", nargs="?", help="package dir (or use --seed)")
    f.add_argument("--seed")
    f.add_argument("--points", type=int, default=4096)
    f.add_argument("--out", default=os.path.join("tests", "fixtures", "parity.json"))
    f.set_defaults(func=cmd_dump_fixture)

    w = sub.add_parser("serve-web", help="static server for web/ (viewer + editor)")
    w.add_argument("--port", type=int, default=8471)
    w.set_defaults(func=cmd_serve_web)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except BrokenPipeError:
        # house rule: piped runs preserve status -- a closed stdout (| head) is not an error
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except OSError:
            pass
        return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
