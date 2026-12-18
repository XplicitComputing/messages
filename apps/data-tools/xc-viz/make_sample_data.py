#!/usr/bin/env python3
"""
make_sample_data -- generate the demo data set (all three layouts) over the
committed geometries.

    data/demo_geometry/ball.xcg      + _geometry_data/<it>/{temperature,velocity}.xco
    data/demo_points/ball_nodes.xcg  + _geometry_data/<it>/...
    data/demo_system/system.xcs      (+ ball.xcg copy) + _system_data/<it>/...

The carried fields follow the README's documented construction:

    T = 300 + 50 sin(2 pi x/Lx - 2 pi t/6) cos(2 pi y/Ly)   [K]
    v = ramp(r) * (sin phi, cos phi, 0)                     [m s^-1], |v| <= sqrt(2)

with the radial ramp in [0.15, 1] -- a constant-magnitude pulsation would
degenerate under the locked color scale; the ramp keeps the magnitude view
informative (and matches the original demo fields' convention).

The committed ball is the intentional compact demo solid (the "quarter-ball
cutaway" ball): a watertight faceted sphere, R ~ 0.05 m, whose skin and cells
split into two region ids across the x=0 plane (-x half = 0, +x half = 1) --
small enough to stream instantly, and it exercises the cell-derived boundary
extraction (interior faces cancel in pairs; owner ids feed the GPU region
filter) that explicit-face meshes bypass. The cutaway reading comes from the
region filter and crinkle clips over this solid.

Generated artifacts match the repository's gitignore patterns (*.xcs/*.xcg/
*.xco), so they never pollute version control. Idempotent: existing iteration
directories are left alone unless --force is given.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)

import numpy as np

DATA = os.path.join(_ROOT, "data")

N_ITERS = 24                 # iteration directories per layout (tests key off this)


# --------------------------------------------------------------------------- #
#  field synthesis                                                             #
# --------------------------------------------------------------------------- #

def wave_fields(x: np.ndarray, it: int):
    """(temperature [K], velocity [m s^-1]) for one iteration over nodes x [m].

    T = 300 + 50 sin(phase) cos(2 pi y/Ly), phase = 2 pi x/Lx - 2 pi t/6:
    the band [250, 350] is exact by construction (|sin*cos| <= 1). The velocity
    is the matching in-plane pulsation scaled by a radial ramp in [0.15, 1]:
    |v| <= 1 < sqrt(2), and the magnitude view keeps a meaningful range.
    """
    lx = float(np.ptp(x[:, 0])) or 1.0            # [m] sheet extent along x
    ly = float(np.ptp(x[:, 1])) or 1.0            # [m] ... and y
    phase = 2 * np.pi * x[:, 0] / lx - 2 * np.pi * it / 6.0
    T = 300.0 + 50.0 * np.sin(phase) * np.cos(2 * np.pi * x[:, 1] / ly)     # [K]
    c = 0.5 * (x.min(axis=0) + x.max(axis=0))     # ball center [m]
    r = np.linalg.norm(x - c, axis=1)             # [m]
    ramp = 0.15 + 0.85 * (r / (float(r.max()) or 1.0))   # in [0.15, 1]
    V = np.stack([ramp * np.sin(phase), ramp * np.cos(phase),
                  np.zeros(len(x))], axis=1)                   # [m s^-1]
    return T, V


def _write_vector64(path: str, name: str, units: str, values: np.ndarray,
                    components: int) -> None:
    """One Messages::Vector64: FP64 packed, per-node interleaved, size_hint set."""
    import vector_pb2
    msg = vector_pb2.Vector64()
    msg.name = name
    msg.components = int(components)
    if units:
        msg.units = units
    flat = np.asarray(values, dtype=np.float64).reshape(-1)
    msg.values.extend(flat.tolist())
    n = flat.size // components
    msg.size_hint.extend([int(n), int(components)])
    msg.interleaved = True                        # be explicit about the layout we write
    with open(path, "wb") as fout:
        fout.write(msg.SerializeToString())


def _write_iterations(geometry_path: str, data_root: str, force: bool,
                      n_iters: int | None = None) -> int:
    """Synthesize iteration directories beside a committed geometry.

    Shared by the CLI driver and make_screenshots.py (one field-construction
    source of truth). Returns the number of directories written."""
    from xcviz import load_topology
    mesh = load_topology(geometry_path)
    x = mesh.nodes_si                             # [m] -- SI stays consistent end to end
    n_iters = N_ITERS if n_iters is None else n_iters
    written = 0
    for it in range(1, n_iters + 1):
        d = os.path.join(data_root, str(it))
        if os.path.isdir(d) and not force:
            continue                              # idempotent: keep existing frames
        os.makedirs(d, exist_ok=True)
        T, V = wave_fields(x, it)
        _write_vector64(os.path.join(d, "temperature.xco"), "temperature", "K", T, 1)
        _write_vector64(os.path.join(d, "velocity.xco"), "velocity", "m s^-1", V, 3)
        written += 1
    return written


# --------------------------------------------------------------------------- #
#  system setup file                                                           #
# --------------------------------------------------------------------------- #

def write_system(path: str, geometry_sibling: str = "ball.xcg") -> None:
    """A Messages::System whose metadata exercises the System info view.

    Identity/models/constants mirror what the app's docs and tests describe:
    referenced geometry resolved from a sibling *.xcg, an advecting thermal
    model, and Record64 physical constants carried as Vector64 unit-tagged
    literals (steel-like density, J-based heat capacity).
    """
    import concept_pb2
    sysmsg = concept_pb2.System()
    m = sysmsg.meta
    m.name = "demo-ball-system"
    m.owner = "xc-viz demo"
    m.comments = ("synthesized by make_sample_data.py -- traveling-wave demo fields "
                  "over the committed quarter-ball cutaway solid")
    m.series = "_system_data"
    sysmsg.referenced_files.extend([geometry_sibling])

    model = sysmsg.models.add()
    model.name = "demo-thermal"
    model.dofs.extend(["temperature"])
    model.algorithms.extend(["advect", "diffuse"])

    consts = sysmsg.physical_constants.data       # Record64 -> repeated Vector64
    dens = consts.add()
    dens.name, dens.units = "density", "kg m^-3"
    dens.values.extend([7850.0])                  # steel-like [kg m^-3]
    cp = consts.add()
    cp.name, cp.units = "cp", "J kg^-1 K^-1"
    cp.values.extend([490.0])                     # [J kg^-1 K^-1]

    with open(path, "wb") as fout:
        fout.write(sysmsg.SerializeToString())


# --------------------------------------------------------------------------- #
#  driver                                                                       #
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--force", action="store_true",
                    help="regenerate iteration directories that already exist")
    args = ap.parse_args(argv)

    geom_src = os.path.join(DATA, "demo_geometry", "ball.xcg")
    pts_src = os.path.join(DATA, "demo_points", "ball_nodes.xcg")
    for p in (geom_src, pts_src):
        if not os.path.isfile(p):
            sys.exit(f"error: committed demo geometry is missing: {p}")

    # -- geometry mode --------------------------------------------------------#
    n1 = _write_iterations(geom_src, os.path.join(DATA, "demo_geometry", "_geometry_data"),
                           args.force)
    print(f"demo_geometry : {n1} iteration dir(s) written beside ball.xcg")

    # -- point-cloud layout ----------------------------------------------------#
    n2 = _write_iterations(pts_src, os.path.join(DATA, "demo_points", "_geometry_data"),
                           args.force)
    print(f"demo_points   : {n2} iteration dir(s) written beside ball_nodes.xcg")

    # -- system mode ------------------------------------------------------------#
    sys_dir = os.path.join(DATA, "demo_system")
    os.makedirs(sys_dir, exist_ok=True)
    sibling = os.path.join(sys_dir, "ball.xcg")
    if not os.path.isfile(sibling):
        shutil.copy(geom_src, sibling)            # referenced_files resolve beside the .xcs
    write_system(os.path.join(sys_dir, "system.xcs"))
    n3 = _write_iterations(sibling, os.path.join(sys_dir, "_system_data"), args.force)
    print(f"demo_system   : system.xcs + {n3} iteration dir(s) written")

    # -- sanity: the documented band must hold exactly ---------------------------#
    from xcviz import open_session
    s = open_session(system_path=os.path.join(sys_dir, "system.xcs"))
    assert s.iterations == list(range(1, N_ITERS + 1)), s.iterations
    for it in (1, N_ITERS // 2, N_ITERS):
        f = s.frame("temperature", it)
        v = f.values.ravel()
        assert v.min() >= 250.0 - 1e-9 and v.max() <= 350.0 + 1e-9, (it, v.min(), v.max())
    print(f"sanity        : session opens; T band [250, 350] K exact over sampled iterations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
