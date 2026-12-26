"""board_core.py - 3D Minesweeper logic on a structured grid; pure numpy, schema-agnostic.

State conventions (mirror of XCO Vector32 'cell.state'):
    HIDDEN=0 | REVEALED=1 | FLAGGED=2 | EXPLODED=3
Counts: k(c) = number of mines among the 26 Moore neighbors of cell c.
Invariants tested below: mine budget conservation, first-click safety, count consistency,
flood-fill closure (revealed zero-region is maximal), win condition equivalence.

NOTE (v1 legacy): superseded by grid_core.py + game3d.py (Element::Id band encoding).
Kept in the bundle as the original logic proof; runs standalone.
"""
import numpy as np

HIDDEN, REVEALED, FLAGGED, EXPLODED = 0, 1, 2, 3

class Board:
    def __init__(self, n: int, m: int, rng=None):
        self.n = n                                  # cells per axis [-]
        self.m = min(m, n**3 - 27)                  # mine budget M [-], keep first-click neighborhood placeable
        self.rng = rng or np.random.default_rng()
        self.state = np.zeros(n**3, dtype=np.uint8)          # s(c) per cell [-]
        self.count = np.zeros(n**3, dtype=np.int8)           # k(c) adjacent mines [-]
        self.mines = None                             # bool mask [n^3], set on first click (safety)

    # -- structured-grid index algebra: c = (i*n + j)*n + k  <->  (i,j,k) --------
    def idx(self, i, j, k): return (i * self.n + j) * self.n + k
    def ijk(self, c):
        i, rem = divmod(int(c), self.n * self.n); j, k = divmod(rem, self.n)
        return i, j, k

    def neighbors(self, c):
        """26 Moore neighborhood (3D analog of 8-neighbor minesweeper)."""
        i, j, k = self.ijk(c); out = []
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for dk in (-1, 0, 1):
                    if di == dj == dk == 0: continue
                    a, b, e = i + di, j + dj, k + dk
                    if 0 <= a < self.n and 0 <= b < self.n and 0 <= e < self.n:
                        out.append(self.idx(a, b, e))
        return np.array(out, dtype=np.int64)

    def place_mines(self, first):
        """First-click safety: exclude clicked cell + its neighborhood when budget allows."""
        excl = set(int(x) for x in self.neighbors(first)) | {int(first)}
        cand = np.setdiff1d(np.arange(self.n**3), np.array(sorted(excl)))
        if len(cand) < self.m:                        # tiny boards fall back to bare exclusion
            cand = np.setdiff1d(np.arange(self.n**3), [first])
        self.mines = np.zeros(self.n**3, dtype=bool)
        self.mines[self.rng.choice(cand, size=self.m, replace=False)] = True
        # counts via shifted-sum over the packed arena (vectorized neighborhood flux)
        grid = self.mines.reshape(self.n, self.n, self.n).astype(np.int8)
        k = np.zeros_like(grid)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for dk in (-1, 0, 1):
                    if di == dj == dk == 0: continue
                    sl = (slice(max(di,0), self.n+min(di,0)),
                          slice(max(dj,0), self.n+min(dj,0)),
                          slice(max(dk,0), self.n+min(dk,0)))
                    tgt = (slice(max(-di,0), self.n+min(-di,0)),
                           slice(max(-dj,0), self.n+min(-dj,0)),
                           slice(max(-dk,0), self.n+min(-dk,0)))
                    k[tgt] += grid[sl]
        self.count = k.reshape(-1)

    def reveal(self, c):
        """Flood-fill: zero-count regions propagate as a diffusive front (BFS queue)."""
        if self.mines is None: self.place_mines(c)
        q = [int(c)]; opened = []
        while q:
            u = q.pop()
            if self.state[u] != HIDDEN or self.mines[u]: continue
            self.state[u] = REVEALED; opened.append(u)
            if self.count[u] == 0:
                q.extend(int(v) for v in self.neighbors(u)
                         if self.state[v] == HIDDEN and not self.mines[v])
        return opened

    def detonate(self, c):
        self.state[c] = EXPLODED
        return int(c)

    def won(self):
        """Win iff every non-mine cell is revealed (flagged cells still count as unrevealed)."""
        safe = ~self.mines
        return bool(np.all(self.state[safe] == REVEALED)) and self.mines is not None

# ------------------------------- self-tests ----------------------------------
def test():
    rng = np.random.default_rng(7)
    n, m = 8, 12
    b = Board(n, m, rng)
    first = b.idx(3, 4, 5)
    opened = b.reveal(first)
    assert b.mines.sum() == m, "mine budget conserved"
    assert not b.mines[first] and all(not b.mines[v] for v in b.neighbors(first)), "first-click safety"
    # count consistency: recompute k(c) brute force vs vectorized field
    for c in rng.choice(np.arange(n**3), size=50, replace=False):
        kb = sum(b.mines[v] for v in b.neighbors(c))
        assert kb == b.count[c], f"count mismatch at {c}"
    # flood-fill closure: every revealed zero-count cell has all hidden-free neighbors revealed
    zeros = np.where((b.state == REVEALED) & (b.count == 0))[0]
    for z in zeros:
        assert all(b.state[v] == REVEALED or b.mines[v] for v in b.neighbors(z)), "front not closed"
    # win detection: reveal everything safe
    for c in range(n**3):
        if not b.mines[c]: b.reveal(c)
    assert b.won(), "win condition"
    print(f"board_core OK: n={n} M={m} first-click opened {len(opened)} cells; invariants hold")

if __name__ == "__main__":
    test()
