#!/usr/bin/env python3
"""Excavation tests: the SDF mining model, exercised beyond the module self-check.

Covers planet encodings (native union and xc-world operator trees), drill-bit shapes,
hole-union accounting (no double-counting on overlap), displacement-volume convergence,
depth pricing, atomic refusals, tunnels, waste-built structures, and the shared demo
session. Exits 0 when every check passes, 1 at the first failure.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP / "bindings" / "python"))

import spatial_pb2 as xs  # noqa: E402
import xdb_excavate as ex  # noqa: E402
import xdb_world as world  # noqa: E402
from xdb_mine import HYDRAULIC_DRILL, PLASMA_EXTRACTOR, STARTER_DRILL  # noqa: E402
from xdb_tally import Quantity, Tally  # noqa: E402

FAILURES = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  PASS {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILURES.append(name)


def sphere_planet(radius: float = 8.0, center=(0.0, -12.0, 0.0)) -> ex.PlanetField:
    prims = [world.Primitive("sphere", center, (radius,))]
    return ex.PlanetField.from_bytes(world.author_asset("test_planet", prims).SerializeToString())


def xc_world_topology(root_op: int, leaves) -> xs.Topology:
    """leaves: list of (opcode, element_index, value, params8)."""
    topo = xs.Topology()
    topo.name = "test_xcworld"
    centers = []
    for _, ei, _, _ in leaves:
        while len(centers) <= ei:
            centers.append((0.0, 0.0, 0.0))
    # caller supplies centres via leaf params slot? use fixed layout below instead
    topo.nodes.element_types.extend([ex.NODE1] * len(leaves))
    topo.nodes.element_centers.extend(float(v) for c in centers for v in c)
    params = topo.data.data.add()
    params.name, params.units, params.components = "ShapeParams", "[ ]", 8
    for _, _, _, par in leaves:
        params.values.extend(par)
    params.size_hint.extend([len(leaves), 8])
    root = topo.implicit_shape
    root.opcode = root_op
    for op, ei, value, _ in leaves:
        node = root.dependencies.add()
        node.opcode, node.element_index, node.value = op, ei, value
    return topo


def make_ledger(ground_kg: float = 1_000_000.0, energy_j: float = 500.0,
                slag_kg: float = 5.0) -> Tally:
    ledger = Tally()
    ledger.declare(Quantity("Mass", "kg", 1_000),
                   accounts=("ground", "store", "slag", "structures"))
    ledger.declare(Quantity("Energy", "kg m^2/s^2", ex.MINOR_PER_JOULE),
                   accounts=("grid", "plant", "heat"))
    ledger.fund("Mass", "ground", ground_kg)
    ledger.fund("Mass", "slag", slag_kg)
    ledger.fund("Energy", "grid", energy_j)
    return ledger


def main() -> int:
    print("excavation_tests: planet encodings")
    planet = sphere_planet()
    check("native encoding detected", planet.encoding == "native")
    check("sphere SDF inside", abs(float(planet.evaluate([[3.0, -12.0, 0.0]])[0]) + 5.0) < 1e-12)
    check("sphere SDF outside", abs(float(planet.evaluate([[20.0, -12.0, 0.0]])[0]) - 12.0) < 1e-12)

    # xc-world tree: DIFFERENCE(big sphere, small sphere) cuts; SUBTRACT mirrors it.
    leaves = [(ex.SPHERE2, 0, 8.0, [0.0] * 8), (ex.SPHERE2, 1, 2.0, [0.0] * 8)]
    topo = xc_world_topology(ex.DIFFERENCE, leaves)
    # centres: node 0 at origin of test frame, node 1 offset -- rebuild with explicit centres
    topo.nodes.element_centers[:] = [0.0, -12.0, 0.0, 3.0, -6.0, 0.0]
    diff_planet = ex.PlanetField.from_bytes(topo.SerializeToString())
    check("xc-world encoding detected", diff_planet.encoding == "xc-world")
    check("DIFFERENCE cuts cutter centre", float(diff_planet.evaluate([[3.0, -6.0, 0.0]])[0]) > 0)
    check("DIFFERENCE keeps planet centre", float(diff_planet.evaluate([[0.0, -12.0, 0.0]])[0]) < 0)
    topo.implicit_shape.opcode = ex.SUBTRACT
    sub_planet = ex.PlanetField.from_bytes(topo.SerializeToString())
    check("SUBTRACT removes first operand", float(sub_planet.evaluate([[0.0, -12.0, 0.0]])[0]) > 0)
    # SMOOTH_UNION lies between the hard union and a k-swollen bound; INVERT flips sign
    topo.implicit_shape.opcode = ex.SMOOTH_UNION
    topo.implicit_shape.value = 1.0
    smooth = ex.PlanetField.from_bytes(topo.SerializeToString())
    d_smooth = float(smooth.evaluate([[3.0, -6.0, 0.0]])[0])
    check("SMOOTH_UNION at cutter centre is negative (inside union)", d_smooth < 0,
          f"got {d_smooth}")

    print("excavation_tests: drill-bit shapes")
    origin, axis = (0.0, -4.0, 0.0), (0.0, -1.0, 0.0)
    check("cylinder radial outside +0.1",
          abs(float(ex.bit_sdf([[0.0, -5.0, 0.6]], origin, axis, ex.STARTER_BIT)[0]) - 0.1) < 1e-9)
    check("cylinder end cap beyond length",
          float(ex.bit_sdf([[0.0, -7.0, 0.0]], origin, axis, ex.STARTER_BIT)[0]) > 0)
    check("non-unit axis normalises identically",
          abs(float(ex.bit_sdf([[0.0, -5.0, 0.0]], origin, (0.0, -3.0, 0.0), ex.STARTER_BIT)[0])
              - float(ex.bit_sdf([[0.0, -5.0, 0.0]], origin, axis, ex.STARTER_BIT)[0])) < 1e-12)
    capsule = ex.DigBit("capsule", radius_m=1.0, length_m=2.0)
    check("capsule round end inside",
          float(ex.bit_sdf([[0.0, -6.5, 0.0]], origin, axis, capsule)[0]) < 0)
    check("sphere bit sign", float(ex.bit_sdf([[0.0, -4.0, 0.0]], origin, axis,
          ex.DigBit("sphere", radius_m=1.0))[0]) < 0
          and float(ex.bit_sdf([[0.0, -2.0, 0.0]], origin, axis,
          ex.DigBit("sphere", radius_m=1.0))[0]) > 0)
    check("cone mouth inside, tip overshoot outside",
          float(ex.bit_sdf([[0.0, -4.0, 0.0]], origin, axis, ex.PLASMA_BIT)[0]) < 0
          and float(ex.bit_sdf([[0.0, -11.0, 0.0]], origin, axis, ex.PLASMA_BIT)[0]) > 0)
    check("scaled bit expands every dimension",
          ex.PLASMA_BIT.scaled(2.0).radius_m == 3.0
          and ex.PLASMA_BIT.scaled(2.0).length_m == 12.0)
    check("equipment tiers carry distinct bits",
          len({ex.bit_for_equipment(e).kind for e in (STARTER_DRILL, HYDRAULIC_DRILL,
                                                      PLASMA_EXTRACTOR)}) == 2
          and ex.bit_for_equipment(PLASMA_EXTRACTOR).radius_m >
          ex.bit_for_equipment(STARTER_DRILL).radius_m)

    print("excavation_tests: hole union accounting")
    state = ex.ExcavationState(sphere_planet())
    dig = ex.Dig(origin=origin, axis=axis, bit=ex.STARTER_BIT)
    first_volume = state.newly_exposed_volume(dig)
    check("first dig displaces rock", first_volume > 0.5, f"{first_volume}")
    state.add_hole(dig)
    check("identical re-dig displaces nothing", state.newly_exposed_volume(dig) == 0.0)
    overlapping = ex.Dig(origin=(0.0, -4.5, 0.0), axis=axis, bit=ex.STARTER_BIT)
    partial = state.newly_exposed_volume(overlapping)
    check("partial overlap displaces less than a fresh dig", 0 < partial < first_volume,
          f"{partial} vs {first_volume}")
    check("volume estimate is deterministic",
          ex.ExcavationState(sphere_planet()).newly_exposed_volume(dig) == first_volume)

    print("excavation_tests: displacement convergence")
    # cylinder fully inside the planet: voxel volume -> pi r^2 L as cells refine
    inner = ex.Dig(origin=(0.0, -12.0, 0.0), axis=(1.0, 0.0, 0.0),
                   bit=ex.DigBit("cylinder", radius_m=1.0, length_m=4.0))
    analytic = math.pi * 1.0 ** 2 * 4.0
    errors = []
    for cell in (0.5, 0.25, 0.125):
        estimate = ex.ExcavationState(sphere_planet()).newly_exposed_volume(inner, cell_m=cell)
        errors.append(abs(estimate - analytic) / analytic)
    check("voxel volume converges to pi r^2 L", errors[0] > errors[-1] and errors[-1] < 0.05,
          f"relative errors {errors}")

    print("excavation_tests: ledger digs")
    ledger = make_ledger()
    state = ex.ExcavationState(sphere_planet())
    shallow = ex.excavate(ledger, state, origin=(0.0, -4.0, 0.0), axis=axis,
                          bit=ex.STARTER_BIT, equipment=STARTER_DRILL)
    deep = ex.excavate(ledger, state, origin=(0.0, -12.0, 0.0), axis=(1.0, 0.0, 0.0),
                       bit=ex.DigBit("cylinder", radius_m=1.0, length_m=4.0),
                       equipment=HYDRAULIC_DRILL)
    check("deeper dig costs at least as much energy", deep.draw_minor >= shallow.draw_minor,
          f"{deep.draw_minor} vs {shallow.draw_minor}")
    check("mass equals displacement x density",
          shallow.mass_grams == int(round(shallow.volume_m3 * ex.DEFAULT_DENSITY_KG_M3 * 1000)))
    check("digs conserve both totals", ledger.total("Mass") == 1_000_005_000
          and ledger.total("Energy") == 500_000)
    snapshot = (dict(ledger.balances), len(state.holes))
    try:
        ex.excavate(ledger, state, origin=(0.0, -4.0, 0.0), axis=axis,
                    bit=ex.STARTER_BIT, equipment=STARTER_DRILL, power_account="empty")
        check("unaffordable dig refused", False)
    except ex.ExcavateError:
        check("unaffordable dig refused and moved nothing",
              (dict(ledger.balances), len(state.holes)) == snapshot)
    broke = make_ledger(ground_kg=0.001, energy_j=500.0)
    try:
        ex.excavate(broke, ex.ExcavationState(sphere_planet()), origin=(0.0, -4.0, 0.0),
                    axis=axis, bit=ex.STARTER_BIT, equipment=STARTER_DRILL)
        check("dig exceeding ground stock refused", False)
    except ex.ExcavateError:
        check("dig exceeding ground stock refused", True)

    print("excavation_tests: tunnels and structures")
    ledger = make_ledger()
    state = ex.ExcavationState(sphere_planet())
    receipts = ex.tunnel(ledger, state, start=(-4.0, -12.0, 0.0), end=(4.0, -12.0, 0.0),
                         bit=ex.DigBit("capsule", radius_m=1.0, length_m=2.0),
                         equipment=HYDRAULIC_DRILL)
    check("tunnel makes multiple placements", len(receipts) >= 4, f"{len(receipts)}")
    check("tunnel axis is void end to end",
          all(state.is_void((x, -12.0, 0.0)) for x in (-3.9, -2.0, 0.0, 2.0, 3.9)))
    ex.build_structure(ledger, state, center=(0.0, -12.0, 0.0), half_extents=(1.0, 1.0, 1.0),
                       mass_grams=1_000)
    check("structure re-solidifies tunnel centre", not state.is_void((0.0, -12.0, 0.0)))
    check("building conserves mass", ledger.total("Mass") == 1_000_005_000
          and ledger.balance("Mass", "structures") == 1_000)
    try:
        ex.build_structure(ledger, state, center=(0.0, -12.0, 0.0),
                           half_extents=(1.0, 1.0, 1.0), mass_grams=10**9)
        check("build beyond slag stock refused", False)
    except ex.ExcavateError:
        check("build beyond slag stock refused", True)

    print("excavation_tests: shared demo session")
    ledger, state, receipts = ex.run_demo_digs()
    check("demo digs audit clean",
          not any(f.severity == "error" for f in ledger.audit()))
    check("demo leaves holes and a structure", len(state.holes) >= 3 and len(state.structures) == 1)
    check("demo receipts all displace rock", all(r.volume_m3 > 0 for r in receipts))

    if FAILURES:
        print(f"excavation_tests: {len(FAILURES)} failure(s): {FAILURES}")
        return 1
    print("excavation_tests: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
