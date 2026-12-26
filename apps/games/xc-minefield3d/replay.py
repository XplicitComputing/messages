"""replay.py - move history as Messages::Command (concept.proto) with deterministic prefix replay.

Encoding: one player action -> one Command{function.name in {"reveal","flag","detonate"},
data: Record64 carrying Vector64 "cell" [index], exec_count = sequence number, version = 1}.
Board constants (n, m, seed) ride in System.physical_constants per the PLAN mapping - replay
reconstructs the identical board because placement is deterministic from (seed, first-click);
the cross-language parity gate (parity.py) proves the same holds client-side.

Undo semantics: flag moves are self-inverse; reveals are append-only. Because placement is canonical,
truncating history at version k and re-applying reproduces the exact intermediate state - tested here
against per-move snapshots ("undo/replay for free" claim from PLAN section 2).
"""
import struct
import sys

sys.path.insert(0, "proto")
import vector_pb2 as vec
import concept_pb2 as con
from game3d import Game3D, HIDDEN, FLAGGED

def make_command(name, cell, seq):
    """One player action -> one Command (concept.proto conventions)."""
    cmd = con.Command()
    cmd.function.name = name                    # algorithm-of-algorithms verb: reveal | flag | detonate
    cmd.exec_count = seq                        # audit trail / ordering [-]
    cmd.version = 1                             # encoding revision [-]
    rec = cmd.data                              # Record64 payload
    rec.name = "move"; rec.owner = "player"
    v = rec.data.add()                          # Vector64: cell index (exact in FP64)
    v.name = "cell"; v.components = 1; v.units = "-"
    v.values.append(float(cell))                # [-] folded linear index n
    return cmd

def system_message(n, m, seed):
    """Board constants per PLAN mapping: System.physical_constants (Record64 of Vector64s)."""
    s = con.System()
    s.meta.name = "minesweeper_board"
    pc = s.physical_constants
    pc.name = "game.constants"; pc.owner = "server"
    for nm, val in (("n", n), ("m", m), ("seed", seed)):
        v = pc.data.add(); v.name = nm; v.components = 1; v.units = "-"
        v.values.append(float(val))             # [-] dimensionless counts / PRNG seed
    s.referenced_files.append("board.xcg")      # geometry bridge (xcg_writer.py)
    return s

def apply_command(g, cmd):
    cell = int(cmd.data.data[0].values[0])      # Vector64 "cell" payload [-]
    verb = cmd.function.name
    if verb == "reveal":   g.reveal(cell)
    elif verb == "flag":   g.toggle_flag(cell)
    elif verb == "detonate": g.detonate(cell)
    else: raise ValueError(f"unknown move verb {verb!r}")

def replay(n, m, seed, cmds):
    """Fresh board; apply parsed commands in order -> deterministic final state."""
    g = Game3D(n, m, seed)
    for cmd in cmds: apply_command(g, cmd)
    return g

# ------------------------------- validation suite --------------------------------
def test():
    n, m, seed = 8, 15, 42                      # canonical config (parity-gated across languages)
    g = Game3D(n, m, seed)
    cmds, snaps = [], []

    def do(verb, cell):
        cmds.append(make_command(verb, int(cell), len(cmds)))
        apply_command(g, cmds[-1])
        snaps.append(g.ids.copy())              # state snapshot after each move [-]

    first = int(g.grid.unfold((4, 3, 5), (n,) * 3))
    do("reveal", first)                         # flood front opens the board
    hidden = [c for c in range(n ** 3) if g.ids[c] == HIDDEN]     # ascending scan: deterministic picks
    for c in hidden[:4]:  do("flag", c)         # gauge moves F <= M
    for c in hidden[4:8]: do("reveal", c)       # manual reveals around the front
    mine_c = next(int(c) for c in range(n ** 3) if g.mines[c])    # terminal move: detonation
    do("detonate", mine_c)

    # wire fidelity: serialize every command, parse back into fresh messages
    blob = open("history.bin", "wb")
    parsed = []
    for cmd in cmds:
        b = cmd.SerializeToString()
        blob.write(struct.pack("<Q", len(b)) + b)   # length-prefixed audit-trail artifact
        c2 = con.Command(); c2.ParseFromString(b)
        assert c2.function.name == cmd.function.name and c2.exec_count == cmd.exec_count
        parsed.append(c2)
    blob.close()

    # full replay: final ids + flag gauge reproduce exactly
    gr = replay(n, m, seed, parsed)
    assert list(gr.ids) == list(snaps[-1]), "full replay state mismatch"
    assert gr.flags == g.flags, "flag gauge mismatch after replay"
    assert gr.over and gr.ids[mine_c] == 1002, "terminal detonation ids survive the wire"

    # prefix determinism: truncating history at version k reproduces snapshot k-1 ("undo for free")
    for k in range(len(snaps)):
        gk = replay(n, m, seed, parsed[:k])
        expect = snaps[k - 1] if k > 0 else [HIDDEN] * (n ** 3)
        assert list(gk.ids) == list(expect), f"prefix {k} diverges"

    # system constants round-trip: replay bootstrap data survives serialization
    s2 = con.System(); s2.ParseFromString(system_message(n, m, seed).SerializeToString())
    consts = {v.name: int(v.values[0]) for v in s2.physical_constants.data}
    assert consts == {"n": n, "m": m, "seed": seed}, "board constants wire"

    print(f"replay OK: {len(cmds)} commands (reveal/flag/detonate) | full + {len(snaps)} prefix replays exact")
    print(f"history.bin written ({len(parsed)} length-prefixed Commands); system constants round-trip")

if __name__ == "__main__":
    test()
