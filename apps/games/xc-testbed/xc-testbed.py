#!/usr/bin/env python3
"""xc-testbed -- play a virtual XC invention, then promote it to a real study.

End-to-end demonstration of the pipeline this app is built around:

    physics kernel  ->  event detection  ->  concept.proto boundary conditions
                   ->  session snapshot (content-hashed, isolated from any live server)

Nothing here touches xcompute-server; that hand-off happens through ClientProvider once its
RPC surface is confirmed. Run with --help for options.
"""
from __future__ import annotations
import argparse
import json
import os
import shutil
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import numpy as np                       # noqa: E402  specimen generation is vectorised

import xctb_bindings                     # noqa: E402  canonical bindings on sys.path
import xctb_physics as phys              # noqa: E402  needs numpy only

# The protobuf-dependent modules are imported defensively: a missing runtime should produce an
# actionable message, not a traceback from inside generated code. --doctor works regardless.
_IMPORT_ERROR = None
try:
    xctb_bindings.runtime_version()      # raises BindingsUnavailable with install guidance
    import xctb_events as ev             # noqa: E402
    import xctb_session as sess          # noqa: E402
except Exception as exc:                 # noqa: BLE001  surfaced to the user, then exit non-zero
    _IMPORT_ERROR = str(exc)


# Element type codes from xcompute-server common/element_types.h. Specimens cycle through the
# same three implicit primitives the browser renders (SPHERE2, TET4, HEX8).
ELEMENT_TYPES = {60: "SPHERE2", 30: "TET4", 45: "HEX8"}
ZONE_BY_CODE   = {60: 5, 30: 6, 45: 7}          # each element type is instrumented separately
MASS_KG        = 12.0                            # [kg] common test-article mass
ALTITUDE_M     = 25.0                            # [m] release altitude
DEFAULT_ELEMENTS = 100                           # demo default, per project direction
BENCH_SIZES      = (10, 100, 1_000, 10_000, 100_000, 1_000_000)


def make_specimens(n: int) -> dict:
    """Deterministic specimen set for n elements, built with vectorised numpy.

    A Python loop over a million tuples would cost more than the physics it feeds, so every
    field is an array. Positions spread on a grid with seeded jitter; the seed is fixed so a
    session -- and therefore its benchmark -- reproduces exactly.
    """
    rng   = np.random.default_rng(20261215)
    codes = np.array([60, 30, 45])[np.arange(n) % 3]              # element type per body [-]

    cols  = int(np.ceil(np.sqrt(max(n, 1))))
    idx   = np.arange(n)
    col, row = idx % cols, idx // cols
    x = (col - (cols - 1) / 2.0) * 2.5 + rng.uniform(-0.4, 0.4, n)   # [m] grid spacing
    z = (row - (cols - 1) / 2.0) * 2.5 + rng.uniform(-0.4, 0.4, n)   # [m]

    is_sphere = codes == 60
    is_tetra  = codes == 30
    area = np.where(is_sphere, 0.45, np.where(is_tetra, 0.50, 0.55))     # [m^2]
    cd   = np.where(is_sphere, 0.35, np.where(is_tetra, 0.45, 0.55))     # [-]
    rad  = np.where(is_sphere, 0.60, np.where(is_tetra, 0.70, 0.60))     # [m]
    zone = np.array([ZONE_BY_CODE[c] for c in codes])                    # Zone.id per body

    return {"codes": codes, "x": x, "z": z, "area": area, "cd": cd, "rad": rad, "zone": zone}


def build_world(n: int, specs: dict) -> phys.World:
    """Fill kernel state from specimen arrays in one vectorised pass."""
    w = phys.World(n)
    pos = np.column_stack([specs["x"],                            # [m]
                           np.full(n, ALTITUDE_M),                # [m]
                           specs["z"]])                           # [m]
    w.pos[:]  = pos
    w.vel[:]  = 0.0                                               # [m/s] released from rest
    w.mass[:] = MASS_KG                                           # [kg]
    w.area[:] = specs["area"]                                     # [m^2]
    w.cd[:]   = specs["cd"]                                       # [-]
    w.cl[:]   = 0.05                                              # [-]
    w.rad[:]  = specs["rad"]                                      # [m]
    return w


def simulate_release(n: int = DEFAULT_ELEMENTS, steps: int = 900, record: bool = True) -> tuple:
    """Release n test articles and (optionally) record each impact speed.

    Magnitudes come from the simulation, never from hand-typed constants -- that is what makes
    promotion to a numerical study meaningful. Impact detection is vectorised so cost stays
    proportional to the kernel rather than to a Python loop over bodies.
    """
    specs = make_specimens(n)
    w = build_world(n, specs)
    impacts = {}                                 # index -> impact speed [m/s]

    for _ in range(steps):
        if record:
            vy_before = w.vel[:, 1].copy()       # [m/s] vertical velocity before the step
        w.step()
        if record:
            struck = np.nonzero((vy_before < 0.0) & (w.vel[:, 1] >= 0.0))[0]
            for i in struck:
                impacts.setdefault(int(i), abs(float(vy_before[i])))
            if len(impacts) == n:                # every article has landed
                break
    return w, impacts, specs


def run_demo(out_dir: str, references=(), elements: int = DEFAULT_ELEMENTS) -> int:
    world, impacts, specs = simulate_release(elements)
    if not impacts:
        print("no impact detected within the step budget", file=sys.stderr)
        return 1

    # boundary conditions from what actually happened in the session
    events = [ev.Event(ev.EventKind.IMPACT, zone_id=int(specs["zone"][i]),
                       magnitude=-speed, units="m/s",
                       name=f"{ELEMENT_TYPES[int(specs['codes'][i])]} impact at {world.time:.2f}s")
              for i, speed in sorted(impacts.items())]
    events.append(ev.Event(ev.EventKind.GUST, zone_id=3, magnitude=850.0, units="Pa"))
    refs = tuple(references) if references else ("geometry.xcg",)
    system = ev.build_system("xc-testbed-demo", events, referenced_files=refs)

    # Stage the session source: the definition itself plus any referenced geometry we can
    # actually resolve. In production these arrive from xcompute-client; here a local
    # directory stands in, so the isolation and hashing logic is exercised for real.
    staging = os.path.join(out_dir, "session_source")
    os.makedirs(staging, exist_ok=True)
    xcs_name = "demo_session.xcs"
    ev.promote(system, os.path.join(staging, xcs_name))

    repo_provider  = sess.LocalProvider(_HERE)
    available, missing = [], []
    for name in system.referenced_files:
        if repo_provider.exists(name):
            shutil.copyfile(repo_provider.root and os.path.join(repo_provider.root, name),
                            os.path.join(staging, os.path.basename(name)))
            available.append(os.path.basename(name))
        else:
            missing.append(name)

    # isolate the session: hashed snapshot of exactly those files
    workspace = os.path.join(out_dir, "session_workspace")
    with sess.SessionSnapshot(workspace, sess.LocalProvider(staging)) as snap:
        closure = snap.resolve_children(system, lambda _name: None)
        declared = {xcs_name} | {os.path.basename(c) for c in closure}
        present  = set(os.listdir(staging))          # what the provider can actually serve
        captured = sorted(declared & present)        # snapshot only resolvable files
        snap.capture(captured)
        ok = not snap.verify()
        manifest_path = os.path.join(workspace, sess.MANIFEST)
        manifest = json.load(open(manifest_path)) if os.path.isfile(manifest_path) else {}

    codes = specs["codes"]
    counts = {c: int((codes == c).sum()) for c in (60, 30, 45)}
    print("xc-testbed demo")
    print(f"  elements            {elements} "
          f"(SPHERE2 {counts[60]}, TET4 {counts[30]}, HEX8 {counts[45]})")
    print(f"  simulated time      {world.time:.3f} s over {world.steps} steps "
          f"(dt={phys.DT*1e3:.2f} ms)")

    # summarise per element type: listing every impact would bury the output at scale
    for code in (60, 30, 45):
        speeds = [impacts[i] for i in impacts if codes[i] == code]
        zone   = ZONE_BY_CODE[code]
        if speeds:
            arr = np.array(speeds)                                # [m/s]
            print(f"  {ELEMENT_TYPES[code]:<9} zone {zone}   n={len(speeds):>3}  "
                  f"impact min/med/max {arr.min():6.2f}/{np.median(arr):5.2f}/{arr.max():6.2f} m/s")
        else:
            print(f"  {ELEMENT_TYPES[code]:<9} zone {zone}   n=  0  (no impact in budget)")
    # summarise by condition kind; listing every name is unreadable past a handful of elements
    kinds: dict = {}
    for cmd in system.conditions:
        kinds[cmd.function.name] = kinds.get(cmd.function.name, 0) + 1
    tally = ", ".join(f"{name} x{n}" for name, n in sorted(kinds.items()))
    print(f"  boundary conditions {len(system.conditions)} ({tally})")
    print(f"  physical constants  " + ", ".join(
        f"{c.name}={c.values[0]} {c.units}" for c in system.physical_constants.data))
    print(f"  session snapshot    {len(manifest.get('files', {}))} file(s), "
          f"integrity={'OK' if ok else 'FAILED'}")
    # prefer a path relative to the app so long absolute paths do not wrap in captures
    shown = os.path.relpath(os.path.join(staging, xcs_name), _HERE)
    print(f"  artifact            {shown} ({os.path.getsize(os.path.join(staging, xcs_name))} bytes)")

    # Unresolvable references are a Warning, not an error: the platform Status convention
    # reserves exit code 3 for exactly this (see apps/README.md).
    if missing:
        print(f"  warning             unresolved reference(s): {', '.join(missing)}")
    return (0 if ok else 1) if not missing else (3 if ok else 1)


def run_benchmark(out_dir: str, target_seconds: float = 1.5) -> int:
    """Sweep element counts and report kernel throughput against a 60 fps frame budget.

    Measures the physics kernel alone: impact detection lives in the demo layer, not the step,
    so it is excluded here (contact resolution inside the kernel *is* included). Step count per
    size is calibrated from a short warm-up so every row costs roughly the same wall time.
    """
    import resource
    import time

    os.makedirs(out_dir, exist_ok=True)
    frame_budget_us = 1e6 / 60.0            # [us] one frame at 60 fps
    substeps = 4                            # physics substeps per rendered frame (240 Hz)

    print("xc-testbed benchmark -- pseudo-physics kernel")
    print(f"  fixed step dt = {phys.DT*1e6:.2f} us, target ~{target_seconds:.1f}s wall per size\n")
    print(f"{'elements':>9} {'steps':>6} {'us/step':>10} {'body-steps/s':>14} "
          f"{'state':>10} {'peak RSS MB':>12} {'fits 60fps x4':>14}")

    rows = []
    for n in BENCH_SIZES:
        specs = make_specimens(n)
        t_build = time.perf_counter()
        w = build_world(n, specs)
        build_s = time.perf_counter() - t_build            # [s] vectorised state fill

        for _ in range(3):                                 # warm the arrays into cache
            w.step()
        cal_steps = 16
        t0 = time.perf_counter()
        for _ in range(cal_steps):
            w.step()
        est = (time.perf_counter() - t0) / cal_steps       # [s/step]

        steps = max(5, int(target_seconds / max(est, 1e-9)))
        t0 = time.perf_counter()
        for _ in range(steps):
            w.step()
        wall = time.perf_counter() - t0                    # [s]

        us_per_step = wall / steps * 1e6                   # [us/step]
        throughput  = n / (wall / steps)                   # [body-steps/s]
        state_mb    = sum(a.nbytes for a in (w.pos, w.vel, w.mass,
                                            w.area, w.cd, w.cl, w.rad)) / 2**20
        rss_mb      = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0   # [MB]
        frame_us    = us_per_step * substeps               # [us] physics per rendered frame
        fits        = "yes" if frame_us <= frame_budget_us else f"no ({frame_us/1e3:.1f}ms)"

        # show KiB below 1 MiB so small runs do not round to a misleading 0.0
        state_str = f"{state_mb*1024:8.1f}K" if state_mb < 1.0 else f"{state_mb:8.1f}M"
        print(f"{n:>9,} {steps:>6} {us_per_step:>10.1f} {throughput:>14,.0f} "
              f"{state_str:>10} {rss_mb:>12.1f} {fits:>14}")
        rows.append({"elements": n, "steps_run": steps, "us_per_step": round(us_per_step, 3),
                     "body_steps_per_s": int(throughput), "state_mb": round(state_mb, 2),
                     "build_s": round(build_s, 4), "fits_60fps_x4": frame_us <= frame_budget_us})

    results = os.path.join(out_dir, "benchmark.json")
    with open(results, "w") as fh:
        json.dump({"dt_s": phys.DT, "substeps_per_frame": substeps,
                   "frame_budget_us": frame_budget_us, "rows": rows}, fh, indent=2)

    max_n = max(r["elements"] for r in rows if r["fits_60fps_x4"])
    print(f"\n  largest size sustaining {substeps} substeps inside a 60 fps frame: "
          f"{max_n:,} elements")
    print(f"  state fill is vectorised ({rows[-1]['build_s']:.3f}s for {rows[-1]['elements']:,}); "
          f"boundary-condition build stays O(impacts), not O(elements)")
    print(f"  results written to {os.path.relpath(results, _HERE)}")
    return 0


def serve_web(port: int = 8790) -> int:
    """Serve web/ locally so the test cell can be opened from a browser.

    Loopback only, and read-only static files -- this is convenience, not an application
    server. Opening web/index.html directly with file:// works just as well.
    """
    import functools
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    root = os.path.join(_HERE, "web")
    if not os.path.isfile(os.path.join(root, "index.html")):
        print(f"no web/index.html under {root}", file=sys.stderr)
        return 1

    handler = functools.partial(SimpleHTTPRequestHandler, directory=root)
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"xc-testbed test cell: http://127.0.0.1:{port}/index.html  (ctrl-c to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(_HERE, "_runs"),
                    help="output directory for demo artifacts (default: ./_runs)")
    ap.add_argument("--reference", action="append", default=None,
                    help="XC geometry file to reference (repeatable); omitting it leaves an "
                         "unresolved reference, which exits 3 (Warning) by design")
    ap.add_argument("--serve-web", action="store_true",
                    help="serve the offline WebGL test cell on 127.0.0.1 and exit after ctrl-c")
    ap.add_argument("--port", type=int, default=8790, help="port for --serve-web (default 8790)")
    ap.add_argument("--doctor", action="store_true",
                    help="report what this environment can run and why something is missing")
    ap.add_argument("--elements", type=int, default=DEFAULT_ELEMENTS,
                    help=f"number of test articles to release (default {DEFAULT_ELEMENTS})")
    ap.add_argument("--benchmark", action="store_true",
                    help=f"sweep element counts {BENCH_SIZES} and report kernel throughput")
    ap.add_argument("--bench-target", type=float, default=1.5,
                    help="target wall seconds per benchmark size (default 1.5)")
    args = ap.parse_args(argv)

    if args.doctor:
        return xctb_bindings.doctor()

    # Serving the browser test cell needs no Python dependencies at all.
    if args.serve_web:
        return serve_web(args.port)

    if _IMPORT_ERROR is not None:
        print(_IMPORT_ERROR, file=sys.stderr)
        print("\nrun 'python3 xc-testbed.py --doctor' for a full environment report", file=sys.stderr)
        return 1

    if args.benchmark:
        return run_benchmark(args.out, target_seconds=args.bench_target)

    os.makedirs(args.out, exist_ok=True)
    return run_demo(args.out, args.reference or (), args.elements)


if __name__ == "__main__":
    raise SystemExit(main())
