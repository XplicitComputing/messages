"""game3d.py - M2: the dimension bump. 3D minesweeper on GridLite conventions.

Everything validated in 2D carries over by construction; what changes:
  * fold/unfold in 3D (x fastest, then y, then z) - GridGeometry::unfold case 3.
  * HEX8 corner order mirrored verbatim from GridGeometry::getCell:
        d0=loc, +(1,0,0), +(1,1,0), +(0,1,0), +(0,0,1), +(1,0,1), +(1,1,1), +(0,1,1)
    (corners live in NODE space: unfold over size, not size-1).
  * Moore-26 neighborhood counts via shifted sums; axis order [k][j][i] matches the
    C-order reshape of folded n = k*(Ix*Iy) + j*Ix + i.
  * id bands unchanged (grid_core): REVEALED(k)=k+1 covers k<=26 inside [1..64].

Run: python3 game3d.py -> invariant suite + slice renderer + scale check (>100k cells).
"""
import json
import time
import numpy as np
from grid_core import (GridLite, mulberry32, HIDDEN, REVEAL_BASE, COUNT_BAND, FLAGGED, MINE,
                       EXPLODED, ID_MAX, is_revealed, count_of)

H = 0.01                        # pitch h [m] - SI global; display units via length_units only
GLYPH = {HIDDEN: "#", FLAGGED: "F", MINE: "*", EXPLODED: "@"}

# HEX8 corner offsets exactly as GridGeometry::getCell builds them (d0..d7) [-]
HEX8_OFFSETS = ((0,0,0), (1,0,0), (1,1,0), (0,1,0), (0,0,1), (1,0,1), (1,1,1), (0,1,1))

class Game3D:
    """Minesweeper on an N*N*N cell board; node size = (N+1)^3 so nCell = N^3."""

    def __init__(self, n, m, seed=1):
        self.n = n                                        # cells per axis [-]
        self.h = H                                       # pitch h [m] — mirrors web/game.js Game.h
        self.grid = GridLite(size=(n + 1,) * 3, mn=(0.0,) * 3, mx=(n * H,) * 3)
        assert self.grid.n_cell() == n ** 3               # nCell convention: prod(size-1)
        self.m = min(m, n ** 3 - 27)                      # mine budget M [-]; safety zone placeable
        self.rng = mulberry32(seed)                       # canonical cross-language PRNG (parity-gated)
        self.ids = np.zeros(n ** 3, dtype=np.int16)       # THE state: Element::Id per cell (cellIds analogue)
        self.mines = None                                 # private bool mask - server-side truth only
        self.flags = 0                                    # flag gauge F [-], invariant F <= M
        self.over = False                                 # game-over latch (mirrors web/game.js Game)

    # ---- index algebra --------------------------------------------------------
    def neighbors(self, c):
        """Moore-26: cube minus self, bounds-filtered via loc algebra. Returns int array [-]."""
        i, j, k = map(int, self.grid.cell_loc(c))         # cell location [-] (x fastest)
        out = []
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for dk in (-1, 0, 1):
                    if di == dj == dk == 0: continue
                    a, b, e = i + di, j + dj, k + dk
                    if 0 <= a < self.n and 0 <= b < self.n and 0 <= e < self.n:
                        out.append(int(self.grid.unfold((a, b, e), (self.n,) * 3)))
        return np.array(out, dtype=np.int64)

    def hex8_corners(self, c):
        """Node indices of cell c's HEX8 corners in getCell order (node space: unfold over size)."""
        loc = self.grid.cell_loc(c)                       # cell base location [-]
        return [int(self.grid.unfold(tuple(loc[d] + o[d] for d in range(3)), self.grid.size))
                for o in HEX8_OFFSETS]

    def counts_field(self):
        """k(c) = adjacent mines over Moore-26 [-]: shifted sums on the [k][j][i]-ordered arena."""
        g = self.mines.reshape(self.n, self.n, self.n).astype(np.int16)   # dims (z,y,x): x fastest
        k = np.zeros_like(g)
        for dk in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for di in (-1, 0, 1):
                    if di == dj == dk == 0: continue
                    src = (slice(max(dk,0), self.n+min(dk,0)), slice(max(dj,0), self.n+min(dj,0)),
                           slice(max(di,0), self.n+min(di,0)))
                    tgt = (slice(max(-dk,0), self.n+min(-dk,0)), slice(max(-dj,0), self.n+min(-dj,0)),
                           slice(max(-di,0), self.n+min(-di,0)))
                    k[tgt] += g[src]
        return k.reshape(-1)                              # back to folded n order [-]

    def place_mines(self, first):
        """First-click safety + canonical selection (bit-exact parity with web/game.js).

        Candidate list ascending; partial Fisher-Yates draws from the shared mulberry32 stream.
        Any deviation in ordering or PRNG semantics breaks replay / server-authority determinism —
        parity.py gates this against the JS client for identical (n, m, seed, first-click).
        """
        excl = set(int(x) for x in self.neighbors(first)) | {int(first)}
        cand = [c for c in range(self.n ** 3) if c not in excl]      # ascending [-]
        if len(cand) < self.m:                                       # dense-board fallback
            cand = [c for c in range(self.n ** 3) if c != first]
        self.mines = np.zeros(self.n ** 3, dtype=bool)
        rng = self.rng
        for s in range(self.m):                                      # partial Fisher-Yates
            r = s + int(rng() * (len(cand) - s))                     # rng()<1: truncation == floor [-]
            cand[s], cand[r] = cand[r], cand[s]
            self.mines[cand[s]] = True

    def reveal(self, c):
        """Flood-fill front through zero-count cells; ids carry the distance code (k+1).

        Flag protection (classic semantics): flood enters only pristine HIDDEN cells — flagged
        and revealed cells are opaque to propagation. Mirrored exactly in web/game.js reveal().
        """
        if self.mines is None: self.place_mines(c)         # first click places mines (with safety)
        if not hasattr(self, "_k"): self._k = self.counts_field()
        k = self._k
        q = [int(c)]; opened = []
        while q:
            u = q.pop()
            if int(self.ids[u]) != HIDDEN or self.mines[u]: continue   # only pristine hidden opens
            self.ids[u] = REVEAL_BASE + int(k[u])
            opened.append(u)
            if k[u] == 0:
                q.extend(int(v) for v in self.neighbors(u)
                         if int(self.ids[v]) == HIDDEN and not self.mines[v])
        return opened

    def toggle_flag(self, c):
        if self.over: return                             # parity with JS core: no moves after game-over
        u = int(c)
        if self.ids[u] == HIDDEN:
            assert self.flags < self.m, "flag budget exceeded"
            self.ids[u] = FLAGGED; self.flags += 1
        elif self.ids[u] == FLAGGED:
            self.ids[u] = HIDDEN; self.flags -= 1
        else:
            raise ValueError("flag only on hidden cells")

    def detonate(self, c):
        u = int(c)
        assert self.mines is not None and self.mines[u], "detonate requires a mine cell"
        self.over = True                                 # latch before ids flip (JS parity)
        self.ids[self.mines] = MINE                       # expose ordnance (ids drive rendering)
        self.ids[u] = EXPLODED                            # exactly one crater

    def won(self):
        safe = ~self.mines
        return bool(np.all([is_revealed(int(v)) for v in self.ids[safe]])) and self.mines is not None

    # ---- renderers: pure functions of the id field -----------------------------
    def slice_ascii(self, kz):
        """Z-layer view (+y up, x left-to-right fastest) - validates section navigation."""
        rows = []
        for j in range(self.n - 1, -1, -1):
            line = ""
            for i in range(self.n):
                c = int(self.grid.unfold((i, j, kz), (self.n,) * 3))
                cid = int(self.ids[c])
                if is_revealed(cid):
                    kk = count_of(cid); line += "." if kk == 0 else str(kk)
                else:
                    line += GLYPH.get(cid, "?")
            rows.append(line)
        return "\n".join(rows)

    def region_table(self):
        """makeRegions analogue: {id: nCells} - each distinct id becomes a Volume_<id> region."""
        ids, counts = np.unique(self.ids, return_counts=True)
        return {int(v): int(c) for v, c in zip(ids, counts)}

    def export_bundle(self, path):
        """Public state bundle for clients: ids field + grid metadata. NEVER includes the mine mask."""
        bundle = {"name": "minesweeper_board", "n": [self.n] * 3, "h_m": H,          # h [m]
                  "min_m": [0.0] * 3, "max_m": [float(self.n * H)] * 3,
                  "ids": [int(v) for v in self.ids]}
        with open(path, "w") as f: json.dump(bundle, f)
        return bundle

# ------------------------------- validation suite --------------------------------
def test():
    rng = np.random.default_rng(21)

    # 1. convention fidelity: 3D fold order + nCell + HEX8 corner geometry
    g = Game3D(5, 7, 21)
    assert g.grid.n_cell() == 125
    IJK = tuple(int(v) for v in g.grid.size - 1)          # cell fold extent: size-1 per axis = (5,5,5)
    assert tuple(g.grid.cell_loc(0)) == (0, 0, 0)
    assert tuple(g.grid.cell_loc(1)) == (1, 0, 0), "x fastest"
    assert tuple(g.grid.cell_loc(IJK[0])) == (0, 1, 0), "y second"
    assert tuple(g.grid.cell_loc(IJK[0] * IJK[1])) == (0, 0, 1), "z slowest"
    ns = np.arange(125)
    locs = GridLite.fold(ns, g.grid.size - 1)
    assert np.array_equal(GridLite.unfold(locs, g.grid.size - 1), ns), "3D fold round-trip"

    # HEX8 corners: getCell order; all in node space; positions tie back to min + h*(loc+off)
    corners = g.hex8_corners(0)                           # cell (0,0,0): base node 0
    assert len(corners) == 8 and len(set(corners)) == 8
    p0 = g.grid.position(corners[0]); pc = g.grid.cell_center(0)
    assert np.allclose(p0, [0.0, 0.0, 0.0])               # d0 = loc -> node at min [m]
    for off in HEX8_OFFSETS:                              # every corner sits at min + h*(loc+off)
        expect = g.grid.min + H * np.array(off, dtype=float)
        assert any(np.allclose(g.grid.position(cn), expect) for cn in corners), f"corner {off}"

    # 2. gameplay invariants: counts vs brute force, safety, flood closure
    b = Game3D(8, 15, 42)                    # same (n,m,seed,first) as parity.py / web/parity.js
    first = int(b.grid.unfold((4, 3, 5), (8,) * 3))
    opened = b.reveal(first)
    assert b.mines.sum() == 15, "mine budget conserved"
    excl = set(int(x) for x in b.neighbors(first)) | {first}
    assert not any(b.mines[e] for e in excl), "first-click safety (27-cell exclusion)"
    k = b.counts_field(); b._k = k
    for c in rng.choice(np.arange(512), size=80, replace=False):
        brute = sum(b.mines[v] for v in b.neighbors(c))
        assert int(k[c]) == brute and brute <= 26, f"count mismatch at {c}"   # k<=26 fits band [1..64]
    zeros = np.where(np.vectorize(is_revealed)(b.ids) & (k == 0))[0]
    for z in zeros:
        assert all(is_revealed(int(b.ids[v])) or b.mines[v] for v in b.neighbors(z)), "front not closed"

    # 3. state machine on ids alone: flags, detonation, win
    assert b.ids.dtype == np.int16, "Element::Id is int16"
    fc = next(int(c) for c in range(512) if b.ids[c] == HIDDEN)
    b.toggle_flag(fc); assert b.ids[fc] == FLAGGED and b.flags == 1
    b.toggle_flag(fc); assert b.ids[fc] == HIDDEN and b.flags == 0
    d = Game3D(6, 8, 7); d.place_mines(int(d.grid.unfold((2, 2, 2), (6,) * 3)))
    mine_c = int(np.argmax(d.mines))
    assert not is_revealed(int(d.ids[mine_c])), "flood must not open mines"
    d.detonate(mine_c)
    # every mine cell carries MINE or the single EXPLODED crater id
    assert ((d.ids[d.mines] == MINE) | (d.ids[d.mines] == EXPLODED)).all(), "detonation ids"
    assert (d.ids[d.mines] == EXPLODED).sum() == 1 and d.ids[mine_c] == EXPLODED, "one crater"
    for c in range(216):
        if not d.mines[c]: d.reveal(c)
    assert d.won(), "win condition (all safe cells revealed)"

    # 4. slice renderer + region table on a seeded mid-game board
    demo = Game3D(7, 9, 5)
    demo.reveal(int(demo.grid.unfold((3, 3, 0), (7,) * 3)))       # corner-ish first click -> big front
    hc = next(int(c) for c in range(343) if demo.ids[c] == HIDDEN)
    demo.toggle_flag(hc)
    print("--- z-slice k=0 mid-game (x fastest left-to-right, +y up) ---")
    print(demo.slice_ascii(0))
    print("regions {id: nCells}:", demo.region_table())

    # 5. scale check: >100k cells through identical conventions
    t0 = time.perf_counter()
    big = GridLite(size=(48, 48, 48), mn=(0.0,) * 3, mx=(0.47,) * 3)   # h = 0.01 m [m]
    nc = big.n_cell(); assert nc == 103823 > 100_000, "scale target"
    ns = np.arange(nc); IJKc = big.size - 1
    locs = GridLite.fold(ns, IJKc)
    assert np.array_equal(GridLite.unfold(locs, IJKc), ns), "103k fold round-trip"
    centers = big.cell_center(ns)                                 # [m] all cell centers
    assert centers.shape == (nc, 3) and np.allclose(centers[0], [0.005, 0.005, 0.005])
    mask = np.zeros(nc, dtype=bool); mask[rng.choice(nc, size=12_000, replace=False)] = True
    t1 = time.perf_counter()
    g3 = mask.reshape(47, 47, 47).astype(np.int16); kk = np.zeros_like(g3)   # Moore-26 shifted sums
    for dk in (-1, 0, 1):
        for dj in (-1, 0, 1):
            for di in (-1, 0, 1):
                if di == dj == dk == 0: continue
                src = (slice(max(dk,0),47+min(dk,0)), slice(max(dj,0),47+min(dj,0)), slice(max(di,0),47+min(di,0)))
                tgt = (slice(max(-dk,0),47+min(-dk,0)), slice(max(-dj,0),47+min(-dj,0)), slice(max(-di,0),47+min(-di,0)))
                kk[tgt] += g3[src]
    dt_ms = (time.perf_counter() - t1) * 1e3
    assert kk.max() <= 26, "Moore-26 bound"
    print(f"scale OK: {nc} cells | fold round-trip + centers + Moore-26 counts in <{dt_ms:.0f} ms")

    # 6. public bundle export (ids only - mine mask never leaves the server side)
    demo.export_bundle("demo_snapshot.json")
    back = json.load(open("demo_snapshot.json"))
    assert len(back["ids"]) == 343 and max(back["ids"]) <= ID_MAX, "bundle integrity"
    print("game3d OK: conventions + state machine + slices validated in 3D; bundle exported")

if __name__ == "__main__":
    test()
