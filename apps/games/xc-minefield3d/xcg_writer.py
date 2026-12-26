"""xcg_writer.py - bridge to XCOMPUTE activation: Game3D -> Messages artifacts (round-trip tested).

  board.xcg   Topology{grid_control(size=nodes, spacing=h [m], bounds), cells arena with state-as-id
             element_ids + cell centers [m]}. Procedural convention honored: topology is implied by
             GridControl; only ids are declarative (the resize() cellIds hook from grid_geometry.cpp).
  state.xco   length-prefixed stream of Vector64 "cell.id" (server FP64) + Vector32 "cell.id"
             (client FP32 mirror); int16 band codes are exact in both IEEE-754 formats
             (max code 1002 << 2^24, so no precision loss at the mirror boundary).
  mines.xcg   standalone mine-library Topology: implicit_shape DAG with real sdfops.h opcodes -
             SMOOTH_UNION=161 over SPHERE2 leaves; radii parameterized by pitch h [m]; direction
             codes 0..5 ride in uint32 element_index (offset magnitude = one pitch, convention TBD).
"""
import struct
import sys

import numpy as np

sys.path.insert(0, "proto")
import vector_pb2 as vec
import spatial_pb2 as spa

OP_SMOOTH_UNION = 161          # exact values from common/sdfops.h
OP_UNION = 160
EL_SPHERE2_PLACEHOLDER = 900   # element-type codes live in common/element_types.h - confirm upstream

def attach_mine_library(topo, h):
    """Mine shape as an operator DAG: smooth-union of core sphere + six axis spikes [radii in m]."""
    r_core, r_spike = 0.35 * h, 0.12 * h        # [m] fractions of pitch h
    su = topo.implicit_shape
    su.opcode = OP_SMOOTH_UNION; su.value = 0.5 * (r_core + r_spike)   # blend k [m], opcode 161
    core = su.dependencies.add()                # SPHERE2 leaf: radius convention dist(pos0,pos1)
    core.opcode = 0; core.value = r_core        # NO_OP carrier; element type bound client/server-side
    for d in range(6):                          # direction code axis*2+(sign>0) fits uint32 [-]
        br = su.dependencies.add()
        br.opcode = OP_UNION; br.value = 0.0    # UNION=160: min(d1,d2)
        leaf = br.dependencies.add()
        leaf.opcode = 0; leaf.value = r_spike
        leaf.element_index = d                  # spike offset magnitude = one pitch h (convention TBD)

def write_topology(game, path="board.xcg"):
    n, h = game.n, game.h                       # [-], [m]
    topo = spa.Topology(name="minesweeper_board", ndim=3, basis=0)   # basis 0 assumed CARTESIAN (flagged)
    gc = topo.grid_control
    gc.basis = 0
    gc.size[:] = [n + 1] * 3                    # NODES per axis: cells fold over size-1 (getCell)
    gc.spacing[:] = [h, h, h]                   # pitch h [m]
    gc.length_units = 1                         # cm at runtime; SI computed server-side
    b = gc.bounds                               # Extrema of the board domain [m] - consistency anchor
    b.dims = 3; b.is_set = True
    b.min[:] = [0.0, 0.0, 0.0]; b.max[:] = [n * h] * 3

    cells = topo.cells                          # single Elements message (arena-packed)
    for c in range(n ** 3):
        cells.element_indices.append(c)         # unique cell index [-]
        cells.element_types.append(7)           # HEX8 placeholder - confirm vs element_types.h
        cells.element_ids.append(int(game.ids[c]))   # state-as-id (int16 band; wire int32 narrows at runtime)
        i, j, k = map(int, game.grid.cell_loc(c))    # x-fastest loc [-]
        cells.element_centers.extend([(i + 0.5) * h, (j + 0.5) * h, (k + 0.5) * h])   # [m]

    attach_mine_library(topo, h)
    with open(path, "wb") as f: f.write(topo.SerializeToString())
    return path

def write_state(game, path="state.xco"):
    """Server FP64 + client FP32 mirrors of the id field (schema convention: Vector64/Vector32)."""
    ids = [int(v) for v in game.ids]            # [-] Element::Id bands
    v64 = vec.Vector64(name="cell.id", components=1, units="-")
    v32 = vec.Vector32(name="cell.id", components=1, units="-")
    v64.values.extend(float(x) for x in ids)
    v32.values.extend(float(x) for x in ids)
    b64, b32 = v64.SerializeToString(), v32.SerializeToString()
    with open(path, "wb") as f:                 # length-prefixed stream (docs: >64MB needs care; we don't)
        for b in (b64, b32): f.write(struct.pack("<Q", len(b)) + b)
    return path

def write_mine_library(game, path="mines.xcg"):
    topo = spa.Topology(name="mine_library", ndim=3, basis=0)
    attach_mine_library(topo, game.h)           # [m] radii scale with pitch
    with open(path, "wb") as f: f.write(topo.SerializeToString())
    return path

# ------------------------------- validation suite --------------------------------
def test():
    from game3d import Game3D
    g = Game3D(6, 8, 7)
    g.reveal(int(g.grid.unfold((2, 2, 1), (6,) * 3)))     # non-trivial id field for the wire test

    # board.xcg: ids + centers survive exactly; grid control matches conventions
    write_topology(g)
    t = spa.Topology(); t.ParseFromString(open("board.xcg", "rb").read())
    assert list(t.grid_control.size) == [7, 7, 7], "node size = cells+1 per axis"
    assert abs(t.grid_control.spacing[0] - g.h) < 1e-15 and t.grid_control.length_units == 1
    ids_rt = [int(v) for v in t.cells.element_ids]
    assert ids_rt == [int(v) for v in g.ids], "state-as-id wire exactness"
    centers = np.array(t.cells.element_centers).reshape(-1, 3)          # [m]
    expect = np.array([g.grid.cell_center(c) for c in range(6 ** 3)])   # [m] from GridLite geometry
    assert np.allclose(centers, expect), "cell centers match procedural grid"

    # state.xco: length-prefixed FP64/FP32 mirrors parse back exactly (int16 codes << 2^24)
    write_state(g)
    blob = open("state.xco", "rb").read()
    msgs, off = [], 0
    while off < len(blob):
        (ln,) = struct.unpack("<Q", blob[off:off + 8]); off += 8
        m64 = vec.Vector64(); m32 = vec.Vector32()
        msgs.append((m64.ParseFromString(blob[off:off + ln]), m32))
        # first slot is the FP64 server vector, second the FP32 client mirror - parse both ways below
        off += ln
    v64 = vec.Vector64(); (ln,) = struct.unpack("<Q", blob[:8])
    v64.ParseFromString(blob[8:8 + ln])
    assert [int(x) for x in v64.values] == [int(v) for v in g.ids], "FP64 mirror exact"
    off2 = 8 + ln; (ln32,) = struct.unpack("<Q", blob[off2:off2 + 8])
    v32 = vec.Vector32(); v32.ParseFromString(blob[off2 + 8:off2 + 8 + ln32])
    assert [int(x) for x in v32.values] == [int(v) for v in g.ids], "FP32 mirror exact (codes << 2^24)"

    # mines.xcg: DAG structure with real sdfops opcodes round-trips
    write_mine_library(g)
    t2 = spa.Topology(); t2.ParseFromString(open("mines.xcg", "rb").read())
    r = t2.implicit_shape
    assert r.opcode == OP_SMOOTH_UNION and len(r.dependencies) == 7, "core + six spike branches"
    assert all(b.opcode == OP_UNION for b in list(r.dependencies)[1:]), "UNION=160 semantics"
    assert [b.dependencies[0].element_index for b in list(r.dependencies)[1:]] == list(range(6))
    assert abs(list(r.dependencies)[0].value - 0.35 * g.h) < 1e-15, "core radius scales with pitch [m]"

    print("xcg_writer OK: board.xcg (state-as-id + centers), state.xco (FP64/FP32 exact mirrors),")
    print("               mines.xcg (sdfops opcode DAG) all round-trip")

if __name__ == "__main__":
    test()
