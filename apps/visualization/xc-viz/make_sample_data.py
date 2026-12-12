#!/usr/bin/env python3
"""
make_sample_data -- generate demo XC-Messages data for xc-viz.

Demo subject: **wiggles.xcg** -- a user-provided benchmark mesh adopted from
data_src/: 40,527 nodes, 183,292 TET4 cells plus an explicit 40,600-triangle
boundary face set carrying region ids 1..13 (sides / top / bottom / x-bands).
The viewer prefers the explicit face set for display (region-aware and fast);
the cell volume still feeds divergence-theorem checks.

One fix on adoption: the file's coordinates are in METERS (x up to 0.914) but
mesh_control.length_units is stamped 2 (= mm). Per the schema convention
("files written under the old enum must be re-stamped"), the adopted copy is
re-stamped to 0 (meters) so SI stays consistent end to end.

Produces (default output dir ./data), three session layouts:

    data/demo_system/
        wiggles.xcg                       referenced geometry
        system.xcs                        Messages::System setup file
        _system_data/1..6/*.xco           per-iteration fields
    data/demo_geometry/
        wiggles.xcg + _geometry_data/1..6/*.xco
    data/demo_points/
        wiggles_nodes.xcg                 node-only topology (no connectivity)
        _geometry_data/1..3/temperature.xco

Fields (nodal, per-node interleaved Vector64; coordinates in SI meters):
    temperature.xco   T = 300 + 50 sin(2 pi x/Lx - 2 pi t/6) cos(2 pi y/Ly) [K]
                      a traveling wave across the wiggly sheet; band [250, 350]
    velocity.xco      v = (cos(phi) sin(psi), sin(phi) cos(psi), 0)          [m/s]
                      matching in-plane pulsation, |v| <= 1; written as
                      Vector32 (client-side FP32) to keep the archive lean --
                      the loader's FP32 sniff picks it up transparently

The geometry-mode session carries temperature only; velocity is staged in the
system root (the vector-magnitude demo reads iteration 4 from there).
"""
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "bindings", "python"))

import numpy as np

import concept_pb2
import spatial_pb2
import vector_pb2

SOURCE_XCG = os.path.join(_ROOT, "data_src", "wiggles.xcg")
N_ITER = 24          # 20-30 points so the series chart shows wave evolution


def _write(path, msg):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fout:
        fout.write(msg.SerializeToString())
    print(f"wrote {path} ({os.path.getsize(path)} bytes)")


# --------------------------------------------------------------------------- #
#  geometry: adopt wiggles.xcg                                               #
# --------------------------------------------------------------------------- #

def load_wiggles():
    """Parse data_src/wiggles.xcg and re-stamp length units to meters."""
    with open(SOURCE_XCG, "rb") as fin:
        topo = spatial_pb2.Topology()
        topo.ParseFromString(fin.read())
    if topo.HasField("mesh_control"):
        # coords are meters; the stamp said mm -- fix per schema convention
        topo.mesh_control.length_units = 0
    return topo


def make_points_topology(topo):
    """Node-only topology (dimensionality-0 Elements) from the same nodes."""
    pts = spatial_pb2.Topology()
    pts.name = "wiggles-nodes"
    pts.ndim = topo.ndim
    pts.basis = topo.basis
    pts.nodes.element_centers.extend(topo.nodes.element_centers)
    if topo.HasField("mesh_control"):
        pts.mesh_control.length_units = 0
    return pts


# --------------------------------------------------------------------------- #
#  fields                                                                     #
# --------------------------------------------------------------------------- #

def _phases(pts_si):
    lx = float(pts_si[:, 0].max()) - float(pts_si[:, 0].min())   # [m]
    ly = float(pts_si[:, 1].max()) - float(pts_si[:, 1].min())   # [m]
    return lx, ly


def make_temperature(pts_si, t):
    """Traveling wave across the sheet: T [K], band [250, 350]."""
    lx, ly = _phases(pts_si)
    phi = 2.0 * np.pi * (pts_si[:, 0] / lx - t / N_ITER)
    psi = 2.0 * np.pi * pts_si[:, 1] / ly
    values = 300.0 + 50.0 * np.sin(phi) * np.cos(psi)

    v = vector_pb2.Vector64()
    v.name = "temperature"
    v.components = 1
    v.interleaved = True
    v.units = "K"
    v.comment = f"demo traveling wave, iteration {t}"
    v.size_hint.extend([len(values), 1])
    v.values.extend(values.tolist())
    return v


def make_velocity(pts_si, t):
    """Matching in-plane pulsation: v [m/s], |v| <= 1 (Vector32 / FP32)."""
    lx, ly = _phases(pts_si)
    phi = 2.0 * np.pi * (pts_si[:, 0] / lx - t / N_ITER)
    psi = 2.0 * np.pi * pts_si[:, 1] / ly
    values = np.stack([np.cos(phi) * np.sin(psi),
                       np.sin(phi) * np.cos(psi),
                       np.zeros_like(phi)], axis=1)               # (N, 3) [m/s]

    v = vector_pb2.Vector32()
    v.name = "velocity"
    v.components = 3
    v.interleaved = True
    v.units = "m / s"
    v.comment = f"demo pulsation, iteration {t}"
    v.size_hint.extend([len(values), 3])
    v.values.extend(values.reshape(-1).astype(np.float32).tolist())
    return v


# --------------------------------------------------------------------------- #
#  system setup file                                                          #
# --------------------------------------------------------------------------- #

def make_system():
    sysmsg = concept_pb2.System()
    sysmsg.meta.name = "demo-wiggles-system"
    sysmsg.meta.owner = "xc-viz sample data"
    sysmsg.meta.comments = ("traveling wave over the wiggles benchmark mesh; "
                            "see _system_data/1..6")
    sysmsg.referenced_files.extend(["wiggles.xcg"])
    model = sysmsg.models.add()
    model.name = "thermoelastic"
    model.dofs.extend(["T", "v"])
    model.algorithms.extend(["advect", "diffuse"])
    # physical constants as Record64 -> Vector64 literals with unit strings
    pc = sysmsg.physical_constants
    pc.name = "physics"
    dens = pc.data.add()
    dens.name = "density"
    dens.units = "kg / m^3"
    dens.values.extend([7850.0])
    cp = pc.data.add()
    cp.name = "cp"
    cp.units = "J / (kg K)"
    cp.values.extend([500.0])
    sysmsg.notes.extend(["generated by make_sample_data.py for xc-viz demo"])
    return sysmsg


# --------------------------------------------------------------------------- #

def main(out_dir="data"):
    topo = load_wiggles()
    pts_si = np.asarray(topo.nodes.element_centers).reshape(-1, 3)   # [m]
    print(f"wiggles mesh: {len(pts_si)} nodes, "
          f"{len(topo.cells.element_types)} TET4 cells, "
          f"{len(topo.faces.element_ids)} boundary faces")

    sys_dir = os.path.join(out_dir, "demo_system")
    _write(os.path.join(sys_dir, "wiggles.xcg"), topo)
    _write(os.path.join(sys_dir, "system.xcs"), make_system())

    geom_dir = os.path.join(out_dir, "demo_geometry")
    _write(os.path.join(geom_dir, "wiggles.xcg"), topo)

    pts_dir = os.path.join(out_dir, "demo_points")
    _write(os.path.join(pts_dir, "wiggles_nodes.xcg"), make_points_topology(topo))

    for t in range(1, N_ITER + 1):
        temp = make_temperature(pts_si, t)
        _write(os.path.join(sys_dir, "_system_data", str(t),
                            "temperature.xco"), temp)
        _write(os.path.join(geom_dir, "_geometry_data", str(t),
                            "temperature.xco"), temp)
        if t <= 3:   # the point-cloud session carries temperature only
            _write(os.path.join(pts_dir, "_geometry_data", str(t),
                                "temperature.xco"), temp)
        # velocity lives in the system root (FP32 keeps the archive lean)
        _write(os.path.join(sys_dir, "_system_data", str(t),
                            "velocity.xco"), make_velocity(pts_si, t))

    print(f"\ndemo ready: open {sys_dir}/system.xcs or {geom_dir}/wiggles.xcg in xc-viz")


if __name__ == "__main__":
    main(*sys.argv[1:])
