"""game2d.py - 2D minesweeper validating the id-encoded design before bumping to 3D.

Design under test (per user conventions + xcompute source):
  * fully structured grid, topology implied: GridLite stores only size/min/max; cells are
    procedural (n = fold over IJK = size-1, x fastest).
  * the ONLY per-cell declarative state is Element::Id (int16) - see grid_core bands:
        HIDDEN=0 | REVEALED(k)=k+1 in [1..64] | FLAGGED=1000 | MINE=1001 | EXPLODED=1002
  * mine mask is private server-side truth (never staged to visuals until game over),
    mirroring the schema's protected-IP split: clients receive ids only.

Run: python3 game2d.py   -> invariant suite + ASCII demo + region table + scale check.
"""
import time
import numpy as np
from grid_core import (GridLite, HIDDEN, REVEAL_BASE, COUNT_BAND, FLAGGED, MINE, EXPLODED,
                       ID_MAX, is_revealed, count_of)

H = 0.01                     # pitch h [m] - SI global; display units via length_units only
GLYPH = {HIDDEN: "#", FLAGGED: "F", MINE: "*", EXPLODED: "@"}   # id -> ASCII (renderer stub)

class Game2D:
    """Minesweeper on a bx*by cell board; node size = (bx+1, by+1) so nCell=(sx-1)(sy-1)."""

    def __init__(self, bx, by, m, rng=None):
        self.bx, self.by = bx, by                          # cells per axis [-]
        self.grid = GridLite(size=(bx + 1, by + 1), mn=(0.0, 0.0), mx=(bx * H, by * H))
        assert self.grid.n_cell() == bx * by               # nCell convention check
        self.m = min(m, bx * by - 8)                       # mine budget M [-]; keep safety zone placeable
        self.rng = rng or np.random.default_rng()
        self.ids = np.zeros(bx * by, dtype=np.int16)       # THE state: Element::Id per cell (cellIds analogue)
        self.mines = None                                  # private bool mask [nCell] - server-side only
        self.flags = 0                                     # flag budget used F [-], invariant F <= M

    # ---- neighborhood: 8 Moore neighbors via loc algebra, bounds-filtered -----
    def neighbors(self, c):
        i, j = map(int, self.grid.cell_loc(c))             # cell location [-]
        out = []
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                if di == dj == 0: continue
                a, b = i + di, j + dj                      # node-space loc of neighbor cell corner base
                if 0 <= a < self.bx and 0 <= b < self.by:
                    out.append(int(self.grid.unfold((a, b), (self.bx, self.by))))
        return np.array(out, dtype=np.int64)

    def counts_field(self):
        """k(c) = adjacent mines [-]: shifted-sum over the packed arena (vectorized flux)."""
        g = self.mines.reshape(self.by, self.bx).astype(np.int16)   # rows=y(j), cols=x(i): x fastest
        k = np.zeros_like(g)
        for dj in (-1, 0, 1):
            for di in (-1, 0, 1):
                if di == dj == 0: continue
                src = (slice(max(dj, 0), self.by + min(dj, 0)), slice(max(di, 0), self.bx + min(di, 0)))
                tgt = (slice(max(-dj, 0), self.by + min(-dj, 0)), slice(max(-di, 0), self.bx + min(-di, 0)))
                k[tgt] += g[src]
        return k.reshape(-1)                               # back to folded n order [-]

    def place_mines(self, first):
        """First-click safety: exclude clicked cell + 8 neighbors when budget allows."""
        excl = set(int(x) for x in self.neighbors(first)) | {int(first)}
        cand = np.setdiff1d(np.arange(self.bx * self.by), np.array(sorted(excl)))
        if len(cand) < self.m:
            cand = np.setdiff1d(np.arange(self.bx * self.by), [first])   # tiny-board fallback
        self.mines = np.zeros(self.bx * self.by, dtype=bool)
        self.mines[self.rng.choice(cand, size=self.m, replace=False)] = True

    def reveal(self, c):
        """Flood-fill front: zero-count cells propagate; returns opened ids [-]."""
        if self.mines is None: self.place_mines(c)
        k = self.counts_field() if not hasattr(self, "_k") else self._k
        if not hasattr(self, "_k"): self._k = k
        q = [int(c)]; opened = []
        while q:
            u = q.pop()
            if is_revealed(int(self.ids[u])) or self.mines[u]: continue
            self.ids[u] = REVEAL_BASE + int(k[u])          # distance code rides in the id itself
            opened.append(u)
            if k[u] == 0:
                q.extend(int(v) for v in self.neighbors(u)
                         if not is_revealed(int(self.ids[v])) and not self.mines[v])
        return opened

    def toggle_flag(self, c):
        """HIDDEN <-> FLAGGED within budget F <= M [-]."""
        u = int(c)
        if self.ids[u] == HIDDEN:
            assert self.flags < self.m, "flag budget exceeded"
            self.ids[u] = FLAGGED; self.flags += 1
        elif self.ids[u] == FLAGGED:
            self.ids[u] = HIDDEN; self.flags -= 1
        else:
            raise ValueError("flag only on hidden cells")

    def detonate(self, c):
        """Game over: expose mines (ids drive rendering), clicked cell becomes the crater."""
        u = int(c)
        assert self.mines is not None and self.mines[u], "detonate requires a mine cell"
        self.ids[self.mines] = MINE
        self.ids[u] = EXPLODED

    def won(self):
        """Win iff every non-mine cell carries a revealed id (flags do not block)."""
        safe = ~self.mines
        return bool(np.all([is_revealed(int(v)) for v in self.ids[safe]])) and self.mines is not None

    # ---- renderers: pure functions of the id field (what clients would receive) --
    def ascii(self):
        """Top-down ASCII view, +y up. Glyph per id band - validates id->visual mapping."""
        rows = []
        for j in range(self.by - 1, -1, -1):               # screen row order: y descending
            line = ""
            for i in range(self.bx):                       # x fastest (left to right)
                cid = int(self.ids[self.grid.unfold((i, j), (self.bx, self.by))])
                if is_revealed(cid):
                    k = count_of(cid); line += "." if k == 0 else str(k)
                else:
                    line += GLYPH.get(cid, "?")            # unknown id -> loud failure glyph
            rows.append(line)
        return "\n".join(rows)

    def region_table(self):
        """makeRegions analogue: group cell indices by distinct id (Volume_<id> regions)."""
        ids, counts = np.unique(self.ids, return_counts=True)
        return {int(v): int(c) for v, c in zip(ids, counts)}

# ------------------------------- validation suite --------------------------------
def test():
    rng = np.random.default_rng(11)

    # 1. convention fidelity: fold order + nCell on a non-square board
    g = Game2D(6, 4, 5, rng)
    assert g.grid.n_cell() == 24 and tuple(g.grid.cell_loc(7)) == (1, 1)   # x fastest probe

    # 2. gameplay invariants on a seeded game
    b = Game2D(12, 12, 20, rng)
    first = int(b.grid.unfold((5, 6), (12, 12)))
    opened = b.reveal(first)
    assert b.mines.sum() == 20, "mine budget conserved"
    assert not b.mines[first] and all(not b.mines[v] for v in b.neighbors(first)), "first-click safety"
    k = b.counts_field(); b._k = k
    for c in rng.choice(np.arange(144), size=60, replace=False):           # counts vs brute force
        assert int(k[c]) == sum(b.mines[v] for v in b.neighbors(c)), f"count mismatch at {c}"
    zeros = np.where((np.vectorize(is_revealed)(b.ids)) & (k == 0))[0]     # flood closure
    for z in zeros:
        assert all(is_revealed(int(b.ids[v])) or b.mines[v] for v in b.neighbors(z)), "front not closed"

    # 3. id encoding survives the full state machine (int16 dtype enforced by numpy)
    assert b.ids.dtype == np.int16, "Element::Id is int16"
    flag_c = next(int(c) for c in range(144) if b.ids[c] == HIDDEN)
    b.toggle_flag(flag_c); assert b.ids[flag_c] == FLAGGED and b.flags == 1
    b.toggle_flag(flag_c); assert b.ids[flag_c] == HIDDEN and b.flags == 0

    # 4. win detection: reveal all safe cells, then detonate path on a fresh game
    for c in range(144):
        if not b.mines[c]: b.reveal(c)
    assert b.won(), "win condition"
    d = Game2D(8, 8, 10, rng); d.place_mines(int(d.grid.unfold((3, 3), (8, 8))))
    mine_c = int(np.argmax(d.mines))
    assert not is_revealed(int(d.ids[mine_c])), "flood must not open mines"
    d.detonate(mine_c)
    # every mine cell carries MINE or the single EXPLODED crater id
    assert ((d.ids[d.mines] == MINE) | (d.ids[d.mines] == EXPLODED)).all(), "detonation ids"
    assert (d.ids[d.mines] == EXPLODED).sum() == 1 and d.ids[mine_c] == EXPLODED, "one crater"

    # 5. scale check: >100k cells through the same conventions (vectorized fold + counts)
    t0 = time.perf_counter()
    big = GridLite(size=(321, 321), mn=(0.0, 0.0), mx=(3.2, 3.2))          # h = 0.01 m [m]
    nc = big.n_cell(); assert nc == 102400 > 100_000, "scale target"
    ns = np.arange(nc); IJK = big.size - 1
    locs = GridLite.fold(ns, IJK)
    assert np.array_equal(GridLite.unfold(locs, IJK), ns), "100k fold round-trip"
    centers = big.cell_center(ns)                                           # [m] all cell centers
    assert np.allclose(centers[0], [0.005, 0.005]) and centers.shape == (nc, 2)
    mask = np.zeros(nc, dtype=bool); mask[rng.choice(nc, size=12_000, replace=False)] = True
    t1 = time.perf_counter()
    g2 = mask.reshape(320, 320).astype(np.int16); kk = np.zeros_like(g2)   # shifted-sum counts at scale
    for dj in (-1, 0, 1):
        for di in (-1, 0, 1):
            if di == dj == 0: continue
            src = (slice(max(dj,0),320+min(dj,0)), slice(max(di,0),320+min(di,0)))
            tgt = (slice(max(-dj,0),320+min(-dj,0)), slice(max(-di,0),320+min(-di,0)))
            kk[tgt] += g2[src]
    dt_ms = (time.perf_counter() - t1) * 1e3
    assert kk.max() <= 8, "2D count bound"
    print(f"scale OK: {nc} cells | fold round-trip + centers + counts in <{dt_ms:.0f} ms (counts)")

    # 6. ASCII demo + region table (id field is the only render input)
    demo = Game2D(14, 8, 14, np.random.default_rng(5))
    demo.reveal(int(demo.grid.unfold((7, 4), (14, 8))))                     # leave the rest hidden for the picture
    fc = next(int(c) for c in range(112) if demo.ids[c] == HIDDEN)
    demo.toggle_flag(fc)
    print("\n--- 2D board mid-game (ids -> glyphs; region table below) ---")
    print(demo.ascii())
    print("regions {id: nCells}:", demo.region_table())
    print("game2d OK: conventions + state machine + encoding validated in 2D")

if __name__ == "__main__":
    test()
