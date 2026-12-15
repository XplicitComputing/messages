#!/usr/bin/env python3
"""
make_synthetic_session -- build a solved xcompute project tree for testing.

Real client sessions (see the Demo4a reference) are directory trees: every
system owns ``<Name>.xcs`` plus a ``_system_data/<iteration>/`` series, and
geometry-bearing leaves also carry ``_geometry_data/<iteration>/``. This
generator produces that same shape with *solved* fields whose exact answers are
known analytically, so post-processing operators can be checked against truth
rather than against other code.

Per-frame system header (the convention this tool establishes)
-------------------------------------------------------------
Each frame directory receives a copy of its system's ``.xcs`` with
``meta.iteration`` set to that frame's index, making every snapshot
self-describing: a reader who opens only ``_system_data/7/`` can still tell
which system it belongs to, in what units, and at what iteration.

Analytic fields (coordinates in SI meters, n = iteration index)
--------------------------------------------------------------
    r        decay/growth ratio per iteration
    T_n(x)   = 300 + (10x + 20y + 30z) * r**n          [K]
    grad T_n = (10, 20, 30) * r**n                     [K/m]   exact for WLS
    v_n(x)   = (x, 0, 0) * r**n                        [m/s]
    div v_n  = r**n                                    [1/s]
    flux     = V * r**n                                [m^3/s] exact via Gauss

Geometry frames store nodal-accumulated boundary area vectors -- the same
convention real client output uses (verified against Demo4a to 2e-15).
"""
from __future__ import annotations

import json
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "bindings", "python"))

import numpy as np

import concept_pb2
import spatial_pb2
import vector_pb2

HEX8 = 45                 # element_types.h
LENGTH_UNITS_MM = 2       # spatial.proto enum: m cm mm um km in ft yd mi
MM_PER_M = 1e3            # local units per SI meter (geometry is authored in mm)

# HEX8 vertex convention shared with make_sample_data.py:
# bottom face CCW (0-3), then top face (4-7) in the same rotational order.
_UNIT_CORNERS = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                          [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.float64)

# field definitions: (property-key, unit string, components, callable)
_GRADIENT_K_PER_M = np.array([10.0, 20.0, 30.0])   # [K/m] at r**n = 1


def ratio(system: str, n: int) -> float:
    """Per-iteration amplitude factor: converging (<1) or diverging (>1)."""
    return 0.8 ** n if system == "Block" else 1.15 ** n


def temperature(xyz_m: np.ndarray, n: int) -> np.ndarray:
    """T_n(x) [K] -- linear in space, amplitude r**n."""
    xyz_m = np.atleast_2d(xyz_m)
    return 300.0 + (xyz_m @ _GRADIENT_K_PER_M) * ratio("Block", n)


def temperature_diverging(xyz_m: np.ndarray, n: int) -> np.ndarray:
    """Same shape on the diverging system's own ratio."""
    xyz_m = np.atleast_2d(xyz_m)
    return 300.0 + (xyz_m @ _GRADIENT_K_PER_M) * ratio("Plug", n)


def velocity_x(xyz_m: np.ndarray, n: int, system: str = "Block") -> np.ndarray:
    """v_n(x) [m/s] -- unidirectional, amplitude r**n."""
    xyz_m = np.atleast_2d(xyz_m)
    out = np.zeros((xyz_m.shape[0], 3))
    out[:, 0] = xyz_m[:, 0] * ratio(system, n)
    return out


# --------------------------------------------------------------------------- #
#  mesh                                                                       #
# --------------------------------------------------------------------------- #

def hex_grid(n_cells: int = 4, size_mm: float = 20.0):
    """Structured HEX8 grid over a cube of ``size_mm`` millimetres.

    Returns (points_local_mm, cell_connectivity). Node indexing is
    i + (nx+1)*(j + (ny+1)*k), cells follow the shared HEX8 corner order, so
    every cell has positive volume and the union is exactly the cube.
    """
    n = int(n_cells)
    h = size_mm / n                                    # [mm per cell edge]
    g = n + 1
    pts = np.array([[i * h, j * h, k * h] for k in range(g) for j in range(g) for i in range(g)],
                   dtype=np.float64)                   # [mm]

    def node(i: int, j: int, k: int) -> int:
        return i + g * (j + g * k)

    conn = []
    for k in range(n):
        for j in range(n):
            for i in range(n):
                base = [node(i + _UNIT_CORNERS[c, 0], j + _UNIT_CORNERS[c, 1],
                             k + _UNIT_CORNERS[c, 2]) for c in range(8)]
                conn.append(base)
    return pts, np.asarray(conn, dtype=np.int64), h       # h [mm]


def write_topology(path: str, name: str, pts_mm: np.ndarray, conn: np.ndarray,
                   length_units_in_control: bool = False) -> None:
    """Write a Topology (*.xcg).

    ``length_units_in_control`` defaults to False on purpose: real client files
    leave mesh_control empty (proto3 default 0 == meters) even when the geometry
    is millimetres, which is exactly the trap xclab.session resolves. Set it
    True to produce a self-declaring file instead.
    """
    topo = spatial_pb2.Topology()
    topo.name = name
    topo.ndim = 3
    topo.basis = 0
    topo.nodes.element_centers.extend(pts_mm.reshape(-1).tolist())
    topo.nodes.node_indices.extend(range(len(pts_mm)))
    topo.cells.element_indices.extend(range(len(conn)))
    topo.cells.element_types.extend([HEX8] * len(conn))
    topo.cells.node_indices.extend(conn.reshape(-1).tolist())
    if length_units_in_control:
        topo.mesh_control.length_units = LENGTH_UNITS_MM
    _write(path, topo)


def boundary_area_vectors(pts_mm: np.ndarray, conn: np.ndarray):
    """Nodal-accumulated outward area vectors of a closed HEX8 mesh.

    Each cell face contributes its area vector split equally among its nodes;
    interior faces cancel in pairs, leaving the boundary sum -- the convention
    Demo4a's ``Area|Normal.xco`` follows. Returned in (local unit)^2 unless
    scaled by the caller.
    """
    acc = np.zeros((len(pts_mm), 3))
    quads = []
    for cell in conn:
        # six faces of a HEX8, ordered so normals point outward
        for face in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                     (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            quads.append([cell[i] for i in face])

    for q in quads:
        p = pts_mm[q]                                   # [mm]
        # Newell's method: orientation- and planarity-robust area vector
        n_vec = np.zeros(3)
        m = len(p)
        for i in range(m):
            a, b = p[i], p[(i + 1) % m]
            n_vec[0] += (a[1] - b[1]) * (a[2] + b[2])
            n_vec[1] += (a[2] - b[2]) * (a[0] + b[0])
            n_vec[2] += (a[0] - b[0]) * (a[1] + b[1])
        area = 0.5 * n_vec                              # [mm^2], outward by RH rule
        for idx in q:
            acc[idx] += area / m
    return acc, np.asarray(quads, dtype=np.int64)


def write_field(path: str, name: str, units: str, values: np.ndarray,
                interleaved: bool = True) -> None:
    """Write a Vector64 (*.xco); ``values`` is (N, C), per-node interleaved."""
    msg = vector_pb2.Vector64()
    msg.name = name
    msg.components = int(np.asarray(values).shape[1])
    msg.units = units
    msg.interleaved = interleaved
    msg.size_hint.extend([int(np.asarray(values).shape[0]), int(np.asarray(values).shape[1])])
    msg.values.extend(np.asarray(values, dtype=np.float64).reshape(-1).tolist())
    _write(path, msg)


def write_system_header(path: str, name: str, uid: int, directory: str,
                        iteration: int = 0, length_units: int = LENGTH_UNITS_MM,
                        global_scale: float = 1.0 / MM_PER_M, children=(),
                        referenced_files=()) -> concept_pb2.System:
    """Build (and write) a System message mirroring the client's header shape."""
    msg = concept_pb2.System()
    m = msg.meta
    m.name = name
    m.uid = uid
    m.directory = directory
    m.owner = "synthetic@xplicitcomputing.com"
    m.series = "_system_data"
    m.iteration = int(iteration)
    m.save_interval = 1
    m.enabled = True
    m.auto_save = True
    m.length_units = int(length_units)
    if global_scale != 1.0:
        # row-major double16 uniform scale: local units -> SI meters
        m.global_transform.extend([global_scale, 0, 0, 0,
                                   0, global_scale, 0, 0,
                                   0, 0, global_scale, 0,
                                   0, 0, 0, 1])
    msg.children.extend(list(children))
    msg.referenced_files.extend(list(referenced_files))
    _write(path, msg)
    return msg


def _write(path: str, msg) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fout:
        fout.write(msg.SerializeToString())


def _sidecar(system_msg, path: str) -> None:
    """JSON mirror of a System message, matching the client's sidecar shape."""
    try:
        from google.protobuf import json_format
        payload = json_format.MessageToDict(system_msg, preserving_proto_field_name=False)
    except Exception:                                   # noqa: BLE001 - optional nicety
        return
    with open(path, "w", encoding="utf-8") as fout:
        json.dump(payload, fout, indent=2)


# --------------------------------------------------------------------------- #
#  tree assembly                                                              #
# --------------------------------------------------------------------------- #

def make_session(outdir: str = "synthetic_session", iterations: int = 12,
                 n_cells: int = 4, size_mm: float = 20.0,
                 legacy_geometry_units: bool = False) -> dict:
    """Generate a two-leaf project tree and return its manifest.

    Block  converges (r = 0.8^n); Plug diverges (r = 1.15^n). Both leaves share
    one structured HEX8 mesh so flux/Gauss checks have an exact reference value.
    """
    outdir = os.path.abspath(outdir)
    pts_mm, conn, h_mm = hex_grid(n_cells, size_mm)     # [mm], [mm]
    volume_m3 = (size_mm * 1e-3) ** 3                   # [m^3]
    area_acc_mm2, _quads = boundary_area_vectors(pts_mm, conn)   # [mm^2]

    manifest = {"project": os.path.basename(outdir), "iterations": iterations,
                "n_cells": n_cells, "size_mm": size_mm, "cell_edge_mm": h_mm,
                "volume_m3": volume_m3, "nodes": int(len(pts_mm)),
                "cells": int(len(conn)), "systems": {}}

    root_name = manifest["project"]
    root_header = write_system_header(os.path.join(outdir, f"{root_name}.xcs"), root_name,
                                      uid=1, directory=f"{root_name}/", children=("Block", "Plug"))
    _sidecar(root_header, os.path.join(outdir, f"{root_name}.json"))

    for sysname in ("Block", "Plug"):
        sdir = os.path.join(outdir, sysname)
        mesh_file = f"{sysname.lower()}_mesh.xcg"
        write_topology(os.path.join(sdir, mesh_file), f"{sysname}-{n_cells}^3-hex",
                       pts_mm, conn, length_units_in_control=False)

        header = write_system_header(
            os.path.join(sdir, f"{sysname}.xcs"), sysname, uid=2 if sysname == "Block" else 3,
            directory=f"{root_name}/{sysname}/", iteration=iterations - 1,
            referenced_files=(mesh_file,))
        _sidecar(header, os.path.join(sdir, f"{sysname}.json"))

        # geometry frame: nodal boundary area vectors (Demo4a convention)
        gdir = os.path.join(sdir, "_geometry_data", "0")
        scale = 1.0 if legacy_geometry_units else (1e-3 ** 2)   # mm^2 -> m^2
        units_label = "m^2" if not legacy_geometry_units else "m^2"
        write_field(os.path.join(gdir, "Area|Normal.xco"), "Area|Normal", units_label,
                    area_acc_mm2 * scale)

        frames = []
        for n in range(iterations):
            fdir = os.path.join(sdir, "_system_data", str(n))
            # per-frame system header: same setup, this frame's iteration
            write_system_header(os.path.join(fdir, f"{sysname}.xcs"), sysname,
                                uid=header.meta.uid, directory=f"{root_name}/{sysname}/",
                                iteration=n)
            xyz_m = pts_mm * 1e-3                       # [m] SI positions of nodes
            T = (temperature(xyz_m, n) if sysname == "Block"
                 else temperature_diverging(xyz_m, n))   # [K]
            write_field(os.path.join(fdir, "Temperature|Value.xco"), "Temperature|Value", "K",
                        T.reshape(-1, 1))
            write_field(os.path.join(fdir, "Velocity|Value.xco"), "Velocity|Value", "m/s",
                        velocity_x(xyz_m, n, sysname))
            frames.append(n)

        manifest["systems"][sysname] = {
            "mesh": mesh_file, "frames": frames,
            "ratio_per_iteration": (0.8 if sysname == "Block" else 1.15),
            "expected_gradient_K_per_m": [_GRADIENT_K_PER_M.tolist(), ],
            "expected_divergence_1_per_s": ratio(sysname, iterations - 1),
            "expected_net_flux_m3_per_s": volume_m3 * ratio(sysname, iterations - 1),
        }

    with open(os.path.join(outdir, "synthetic_manifest.json"), "w", encoding="utf-8") as fout:
        json.dump(manifest, fout, indent=2)
    print(f"synthetic session: {outdir}")
    print(f"  nodes={manifest['nodes']} cells={manifest['cells']} "
          f"volume={volume_m3:.6g} m^3 iterations={iterations}")
    return manifest


if __name__ == "__main__":
    # usage: make_synthetic_session.py [outdir] [iterations] [--legacy]
    #   --legacy reproduces the observed client pattern (local-unit magnitudes
    #   under an SI unit label) so the dimensional audit has a positive control.
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    legacy = "--legacy" in sys.argv
    out = args[0] if len(args) > 0 else "synthetic_session"
    iters = int(args[1]) if len(args) > 1 else 12
    make_session(out, iters, legacy_geometry_units=legacy)
