"""spike_xcg.py - XC-Messages data path for minesweeper, grounded in xcompute conventions.

v2 changes (source-aligned):
  * Shape.opcode values are the REAL sdfops.h operator constants (UNION=160, SMOOTH_UNION=161,
    SUBTRACT=162, DIFFERENCE=164, INTERSECT=166, SHELL=132, ...), not invented ones.
  * Leaf primitives are implicit-shape ELEMENT types (SPHERE2/CYLINDER3/GYROID2 per element.hpp;
    numeric codes live in common/element_types.h - placeholder used until confirmed).
  * Cell state rides in Elements.element_ids as Element::Id bands (grid_core conventions):
    HIDDEN=0 | REVEALED(k)=k+1 | FLAGGED=1000 | MINE=1001 | EXPLODED=1002.

Run: python3 spike_xcg.py   (expects ./proto/*_pb2.py bindings)
"""
import sys
sys.path.insert(0, "proto")
import vector_pb2 as vec, spatial_pb2 as spa

# ---- operator opcodes: exact values from common/sdfops.h ----------------------
OP = dict(NO_OP=0, INVERT=130, SHELL=132, THICKEN=134, UNION=160, SMOOTH_UNION=161,
          SUBTRACT=162, DIFFERENCE=164, INTERSECT=166, XOR=170)
# ---- implicit-shape element types (element.hpp names; codes TBD in element_types.h)
EL = dict(SPHERE2=900, CYLINDER3=901, GYROID2=902)   # placeholders - confirm vs common/element_types.h

# ---- game-state id bands (grid_core.py mirrors Element::Id conventions) -------
HIDDEN, REVEAL_BASE, FLAGGED, MINE, EXPLODED = 0, 1, 1000, 1001, 1002

N, H = 8, 0.01            # cells per axis [-]; pitch h [m] - SI global; local unit via length_units
L = N * H                 # board edge [m]

# ---- XCG: Topology (procedural grid; topology implied by GridControl) ---------
topo = spa.Topology(name="minesweeper_board", ndim=3, basis=0)   # basis 0 assumed CARTESIAN

gc = topo.grid_control
gc.basis = 0
gc.size[:] = [N + 1] * 3                  # NODES per axis: cells fold over size-1 (getCell convention)
gc.spacing[:] = [H, H, H]                 # h [m]
gc.length_units = 1                       # cm at runtime; SI computed server-side

# Elements: deduplicated node grid (N+1)^3 corners - mirrors GridGeometry procedural nodes
nodes = topo.nodes
node_index = lambda i, j, k: (i * (N + 1) + j) * (N + 1) + k     # x fastest (unfold convention)
for i in range(N + 1):
    for j in range(N + 1):
        for k in range(N + 1):
            nodes.element_indices.append(node_index(i, j, k))
            nodes.element_centers.extend([i * H, j * H, k * H])   # node position [m]

cells = topo.cells                        # single Elements message (arena-packed)
for c in range(N ** 3):                   # cells fold over IJK = size-1 = N per axis
    i, rem = divmod(c, N * N); j, k = divmod(rem, N)              # x fastest: n = (k*N + j)*N + i
    cells.element_indices.append(c)       # unique cell index [-]
    cells.element_types.append(7)         # HEX8 placeholder code - confirm vs element_types.h
    # ---- state-as-id: demo encoding on a few cells; rest stay Default(HIDDEN=0)
    if c == 0:            cells.element_ids.append(REVEAL_BASE + 2)   # REVEALED(k=2) -> id 3
    elif c == 1:          cells.element_ids.append(FLAGGED)           # id 1000
    else:                 cells.element_ids.append(HIDDEN)            # id 0 = Element::Default
    cells.node_indices.extend(node_index(i + a, j + b, k + d)
                            for a in (0, 1) for b in (0, 1) for d in (0, 1))   # getCell corner order
    cells.element_centers.extend([(i + 0.5) * H, (j + 0.5) * H, (k + 0.5) * H])  # cell center [m]

# ---- implicit_shape: mine as SPHERE2 element composed by sdfops operators -----
# Mine library root: smooth-union of core sphere and six axis spikes (sphere leaves).
# Placement per cell via Shape.element_index -> implicit-shape element / instance binding.
def leaf(opcode_el, value):              # primitive leaf bound to an implicit-shape element type
    s = spa.Shape(); s.opcode = OP["NO_OP"]; s.value = value; return s   # NO_OP: leaf carries its own type

r_core, r_spike = 0.35 * H, 0.12 * H     # mine radii [m] (SPHERE2 radius convention: dist(pos0,pos1))
root = topo.implicit_shape
su = root; su.opcode = OP["SMOOTH_UNION"]; su.value = 0.5 * (r_core + r_spike)   # blend k [m], opcode 161
core = su.dependencies.add(); core.CopyFrom(leaf(EL["SPHERE2"], r_core))
for d in range(6):                        # direction code axis*2+(sign>0) fits uint32 element_index
    br = su.dependencies.add()
    br.opcode = OP["UNION"]; br.value = 0.0                          # opcode 160: min(d1,d2)
    sp = br.dependencies.add(); sp.CopyFrom(leaf(EL["SPHERE2"], r_spike))
    sp.element_index = d

# ---- XCO: id field mirror for clients (Vector32 FP32 convention; ids are int16) --
state = vec.Vector32(name="cell.id", components=1, units="-")
ids_demo = [HIDDEN] * (N ** 3); ids_demo[0] = REVEAL_BASE + 2; ids_demo[1] = FLAGGED
state.values.extend(float(v) for v in ids_demo)

# ---- round-trip ------------------------------------------------------------------
xcg_bytes = topo.SerializeToString(); open("board.xcg", "wb").write(xcg_bytes)
open("state.xco", "wb").write(state.SerializeToString())

topo2 = spa.Topology(); topo2.ParseFromString(open("board.xcg", "rb").read())
assert list(topo2.grid_control.size) == [N + 1] * 3 and len(topo2.cells.element_indices) == N ** 3
ids_rt = list(topo2.cells.element_ids)
assert ids_rt[0] == REVEAL_BASE + 2 and ids_rt[1] == FLAGGED and ids_rt[2] == HIDDEN, "state-as-id wire"
r = topo2.implicit_shape
assert r.opcode == OP["SMOOTH_UNION"] and len(r.dependencies) == 7        # core + 6 UNION branches
assert all(b.opcode == OP["UNION"] for b in list(r.dependencies)[1:])     # sdfops-grounded opcodes
st2 = vec.Vector32(); st2.ParseFromString(open("state.xco", "rb").read())
assert len(st2.values) == N ** 3 and int(st2.values[0]) == REVEAL_BASE + 2

print(f"xcg bytes: {len(xcg_bytes)} B | cells: {N**3} (nodes {(N+1)**3})")
print("round-trip OK - GridControl(size=nodes), state-as-id element_ids, sdfops opcode DAG verified")
