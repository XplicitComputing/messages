#!/usr/bin/env python3
"""
make_sample_data.py -- write the xc-copilot reference fixture set.

Every fixture is constructed so its review outcome is known in advance:

  flat_plate.xcg          2D QUAD4 grid, 1.0 m x 0.4 m, regions: 0 interior,
                          1 inlet (left), 2 outlet (right), 3 wall (bottom);
                          grid_control declares meters
  cavity.xcg              8x8 QUAD4 grid on the unit square, all region 0
  plate_flow_partial.xcs  partial system: skeleton model (no dofs), valueless
                          variables -> the SETUP target
  plate_flow_complete.xcs fully populated air-over-plate definition ->
                          review must come back Complete (exit 0)
  twin_project/           a two-system digital twin (flow + thermal) with a
                          resolved flow->thermal coupling -> exit 0
  broken_project/         missing reference, system/geometry unit mismatch,
                          duplicate + non-finite variables, dangling coupling
                          -> review must come back Error (exit 1)
"""

from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
_BINDINGS = os.path.join(HERE, "bindings", "python")
if os.path.isdir(_BINDINGS):
    sys.path.insert(0, _BINDINGS)

import numpy as np  # noqa: E402

import concept_pb2   # generated XC-Messages binding (see bindings/python)
import spatial_pb2  # generated XC-Messages binding (see bindings/python)

QUAD4 = 24
NODE1 = 1


def write_quad_grid(path: str, name: str, nx: int, ny: int,
                    extent: tuple[float, float] = (1.0, 1.0),
                    region_fn=None, length_units: int | None = None) -> None:
    """Uniform 2D QUAD4 grid; node stride 2 (x, y); quads stored in faces.

    region_fn(i, j) -> region id for the cell at column i, row j (default 0).
    length_units: when given, stamped into grid_control (enum 0-7).
    """
    sx, sy = extent
    s = nx + 1
    nodes = np.array([[i * sx / nx, j * sy / ny]
                      for j in range(ny + 1) for i in range(nx + 1)])

    topo = spatial_pb2.Topology(name=name, ndim=2)
    nset = topo.nodes
    nset.element_indices.extend(range(len(nodes)))
    nset.element_types.extend([NODE1] * len(nodes))
    nset.element_ids.extend([0] * len(nodes))
    nset.element_centers.extend(float(v) for p in nodes for v in p)

    if length_units is not None:
        topo.grid_control.length_units = int(length_units)

    cset = topo.faces
    pos = 0
    for j in range(ny):
        for i in range(nx):
            b = j * s + i
            conn = [b, b + 1, b + s + 1, b + s]
            cset.element_indices.append(pos)
            cset.element_types.append(QUAD4)
            cset.element_ids.append(region_fn(i, j) if region_fn else 0)
            cset.node_indices.extend(conn)
            pos += len(conn)

    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fout:
        fout.write(topo.SerializeToString())


def _plate_regions(i: int, j: int, nx: int, ny: int) -> int:
    if i == 0:
        return 1      # inlet (left face)
    if i == nx - 1:
        return 2      # outlet (right face)
    if j == 0:
        return 3      # wall (bottom face)
    return 0          # interior


def _add_condition(sys_msg: concept_pb2.System, function: str,
                   region_type: int, region_id: int) -> None:
    c = sys_msg.conditions.add()
    c.function.name = function
    c.region_type = region_type   # 2 = face-surface (Zone.dimensionality)
    c.region_id = region_id


def _script_variables(sys_msg: concept_pb2.System):
    """Variables live on the script(s), not on the System (house convention:
    one solver per system, variables on the first script)."""
    scr = sys_msg.script[0] if len(sys_msg.script) else sys_msg.script.add()
    return scr.variables


def _add_double(sys_msg: concept_pb2.System, name: str, value: float | None,
                desc: str = "") -> None:
    v = _script_variables(sys_msg)
    v.double_names.append(name)
    if value is not None:
        v.double_values.append(float(value))
    if desc:
        v.double_descriptions.append(desc)


def _add_constant(sys_msg: concept_pb2.System, pk: str, value: float) -> None:
    vec = sys_msg.physical_constants.data.add()
    vec.name = pk
    vec.values.append(float(value))


def write_partial_system(path: str) -> None:
    """The setup target: a skeleton with named-but-valueless parameters."""
    s = concept_pb2.System()
    s.meta.name = "flat_plate_2d"
    s.meta.comments = ("2D incompressible external flow of air over a flat plate; "
                       "inlet left, outlet right, adiabatic no-slip wall below")
    s.meta.series = "copilot-demo"
    s.meta.length_units = 2  # m
    s.referenced_files.append("flat_plate.xcg")

    m = s.models.add()
    m.name = "incompressible_flow"   # dofs/algorithms intentionally empty

    _add_double(s, "U_inf", None, "freestream velocity, m/s")
    _add_double(s, "L_plate", None, "plate length, m")
    with open(path, "wb") as fout:
        fout.write(s.SerializeToString())


def write_complete_system(path: str, name: str = "flat_plate_2d",
                          geometry: str = "flat_plate.xcg") -> None:
    """A fully populated air-over-plate definition (review-clean)."""
    s = concept_pb2.System()
    s.meta.name = name
    s.meta.comments = ("2D incompressible external flow of air over a flat plate; "
                       "inlet left, outlet right, adiabatic no-slip wall below")
    s.meta.series = "copilot-demo"
    s.meta.length_units = 2  # m
    s.referenced_files.append(geometry)

    m = s.models.add()
    m.name = "incompressible_flow"
    m.dofs.extend(["u", "v", "p"])
    m.algorithms.extend(["advect_ns", "project_hpc"])
    m.available_outputs.extend(["u", "v", "p"])

    _add_double(s, "U_inf", 10.0, "freestream velocity, m/s")
    _add_double(s, "L_plate", 1.0, "plate length, m")

    _add_constant(s, "rho", 1.225)        # kg/m^3   (air, sea level)
    _add_constant(s, "mu", 1.789e-5)      # Pa*s     (air, 15 C)
    _add_constant(s, "cp", 1005.0)        # J/(kg*K)
    _add_constant(s, "k", 0.0257)         # W/(m*K)

    _add_condition(s, "set_velocity", region_type=2, region_id=1)   # inlet
    _add_condition(s, "zero_gradient", region_type=2, region_id=2)  # outlet
    _add_condition(s, "no_slip_wall", region_type=2, region_id=3)   # wall
    with open(path, "wb") as fout:
        fout.write(s.SerializeToString())


def write_twin_project(dirpath: str) -> None:
    """A two-system digital twin: flow drives thermal through a coupling."""
    os.makedirs(dirpath, exist_ok=True)
    write_quad_grid(os.path.join(dirpath, "flat_plate.xcg"), "flat_plate",
                    nx=10, ny=4, extent=(1.0, 0.4),
                    region_fn=lambda i, j: _plate_regions(i, j, 10, 4),
                    length_units=2)

    flow = concept_pb2.System()
    flow.meta.name = "flat_plate_2d_flow"
    flow.meta.comments = "flow half of the plate digital twin"
    flow.meta.length_units = 2
    flow.referenced_files.append("flat_plate.xcg")
    m = flow.models.add()
    m.name = "incompressible_flow"
    m.dofs.extend(["u", "v", "p"])
    m.algorithms.extend(["advect_ns", "project_hpc"])
    _add_double(flow, "U_inf", 10.0, "freestream velocity, m/s")
    _add_constant(flow, "rho", 1.225)
    _add_constant(flow, "mu", 1.789e-5)
    _add_condition(flow, "set_velocity", region_type=2, region_id=1)
    _add_condition(flow, "zero_gradient", region_type=2, region_id=2)
    _add_condition(flow, "no_slip_wall", region_type=2, region_id=3)
    cp = flow.couplings.add()
    cp.source_system = "flat_plate_2d_flow"
    cp.target_system = "flat_plate_2d_thermal"
    cp.dofs.extend(["u", "v", "p"])   # flow field drives the thermal solve
    cp.forward = True
    cp.enabled = True
    with open(os.path.join(dirpath, "flow.xcs"), "wb") as fout:
        fout.write(flow.SerializeToString())

    th = concept_pb2.System()
    th.meta.name = "flat_plate_2d_thermal"
    th.meta.comments = "thermal half of the plate digital twin (conjugate wall)"
    th.meta.length_units = 2
    th.referenced_files.append("flat_plate.xcg")
    m = th.models.add()
    m.name = "conjugate_heat"
    m.dofs.extend(["T"])
    m.algorithms.extend(["diffuse_conduct", "couple_flow"])
    _add_double(th, "T_wall", 350.0, "wall temperature, K")
    _add_constant(th, "rho", 1.225)
    _add_constant(th, "cp", 1005.0)
    _add_constant(th, "k", 0.0257)
    _add_condition(th, "fixed_temperature", region_type=2, region_id=3)
    with open(os.path.join(dirpath, "thermal.xcs"), "wb") as fout:
        fout.write(th.SerializeToString())


def write_broken_project(dirpath: str) -> None:
    """Every deterministic check fires here; review must return Error."""
    os.makedirs(dirpath, exist_ok=True)
    # a real geometry whose control block declares inches (enum 4)
    write_quad_grid(os.path.join(dirpath, "cavity_in.xcg"), "cavity_inches",
                    nx=8, ny=8, extent=(10.0, 10.0), length_units=4)

    s = concept_pb2.System()
    s.meta.name = "broken_demo"
    s.meta.comments = "deliberately broken fixture: every gate should fire"
    s.meta.length_units = 2  # m -- but the geometry says inches (D3 mismatch)
    s.referenced_files.append("missing_mesh.xcg")   # D2: not found
    s.referenced_files.append("cavity_in.xcg")      # D3: unit mismatch

    m = s.models.add()
    m.name = "incompressible_flow"  # no dofs (D4 warning)

    v = _script_variables(s)
    v.double_names.extend(["rho", "rho"])            # D5: duplicate names
    v.double_values.extend([1.225, float("inf")])    # D5: non-finite value (inf, not the NaN placeholder)
    v.double_descriptions.extend(["density kg/m^3", "density kg/m^3"])

    cp = s.couplings.add()
    cp.source_system = "broken_demo"
    cp.target_system = "ghost_system"                # D7: not in project
    cp.dofs.extend(["u"])                            # (dofs present, target absent)
    with open(os.path.join(dirpath, "broken_system.xcs"), "wb") as fout:
        fout.write(s.SerializeToString())


def main() -> None:
    out = os.path.join(HERE, "data")
    write_quad_grid(os.path.join(out, "flat_plate.xcg"), "flat_plate",
                    nx=10, ny=4, extent=(1.0, 0.4),
                    region_fn=lambda i, j: _plate_regions(i, j, 10, 4),
                    length_units=2)
    write_quad_grid(os.path.join(out, "cavity.xcg"), "cavity", nx=8, ny=8)
    write_partial_system(os.path.join(out, "plate_flow_partial.xcs"))
    write_complete_system(os.path.join(out, "plate_flow_complete.xcs"))
    write_twin_project(os.path.join(out, "twin_project"))
    write_broken_project(os.path.join(out, "broken_project"))
    print(f"sample data written to {out}")


if __name__ == "__main__":
    main()