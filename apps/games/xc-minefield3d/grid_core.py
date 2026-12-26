"""grid_core.py - structured-grid conventions ported from xcompute source (1:1).

Mirrored sources: Geometry/Structured/grid_geometry.{hpp,cpp}, Elements/element.hpp,
common/sdfops.h. Topology is procedural ("implied"): no element storage exists; the only
declarative state is size/min/max plus one Element::Id per cell (the cellIds analogue).

Conventions honored here:
  * fold/unfold order: x fastest-varying, then y, then z   (GridGeometry::unfold cases 1-3)
  * cells fold over IJK = size - 1                          (GridGeometry::getCell)
    nodes fold over IJK = size                              (GridGeometry::location(UIndex))
  * node position: locationToCoord CARTESIAN -> p = min + h*loc,  h = delta/(size-1)
  * picking: GridGeometry::location(p) -> loc = int((size-1)*(p-min)/delta)
  * Element::Id is int16; Default=0; negatives reserved for utility; positives user space.

Units: positions [m] (SI global); ids [-]; h [m]. Local display units ride in length_units.
"""
import numpy as np

# ---------------------------------------------------------------------------
# Game-state encoding on Element::Id (int16, per element.hpp conventions)
#   0        = Default -> HIDDEN (opaque). Never reused: id 0 must stay default.
#   [1..64]  = REVEALED(k): id = 1 + k, adjacent-mine count/distance code k in [0..63].
#              Covers 2D (k<=8) and 3D (k<=26) with headroom; offset by +1 so a revealed
#              zero-count cell is never indistinguishable from Default.
#   [65..999]= reserved user band (future distance codes / terrain variants).
#   >=1000   = special states. Negatives stay untouched (utility: Invalid=-1 ... Disabled=-8),
#              which also keeps Element::empty() false and omit_negative_region_ids happy.
# ---------------------------------------------------------------------------
ID_MAX      = 32767        # Element::MaxID (int16 max) - headroom above for future codes
HIDDEN      = 0            # Element::Default - opaque shell
REVEAL_BASE = 1            # revealed cell id = REVEAL_BASE + k
COUNT_BAND  = 64           # ids [1 .. COUNT_BAND] carry count codes k in [0 .. COUNT_BAND-1]
USER_BAND   = (65, 999)    # reserved: user distance codes / variants
FLAGGED     = 1000         # marker on a hidden cell (opaque to reveal logic, visible glyph)
MINE        = 1001         # mine exposed at game over (shape becomes renderable)
EXPLODED    = 1002         # detonated cell

def is_revealed(cell_id: int) -> bool:
    """True iff id lies in the revealed count band [-]."""
    return REVEAL_BASE <= cell_id < REVEAL_BASE + COUNT_BAND

def count_of(cell_id: int):
    """Distance code k [-] for a revealed id, else None [-]."""
    return cell_id - REVEAL_BASE if is_revealed(cell_id) else None

# ---------------------------------------------------------------------------
# Canonical cross-language PRNG — bit-exact port of web/game.js mulberry32.
# JS semantics emulated on masked uint32 bit patterns: Math.imul = low 32 bits
# of the product; `|0` / `>>>` coercions preserve bit patterns, so pure modular
# arithmetic reproduces the JS stream exactly. Replay, undo-by-prefix, and
# server-authoritative play all depend on Python == JS for identical seeds.
# ---------------------------------------------------------------------------
def mulberry32(seed: int):
    """Returns a generator of floats in [0,1) — identical sequence to web/game.js."""
    M32 = 0xFFFFFFFF
    state = seed & M32

    def imul_u(x, y):                      # Math.imul bit pattern: low 32 bits of product [-]
        return (x * y) & M32

    def next_float():
        nonlocal state
        state = (state + 0x6D2B79F5) & M32                       # a |= 0; a = (a + K) | 0 — same bits
        t = imul_u(state ^ (state >> 15), 1 | state)             # Math.imul(a ^ (a>>>15), 1|a)
        t = ((t + imul_u(t ^ (t >> 7), 61 | t)) & M32) ^ t       # float add exact; low bits preserved
        return ((t ^ (t >> 14)) & M32) / 4294967296.0            # (t ^ (t>>>14)) >>> 0 / 2^32

    return next_float

class GridLite:
    """Dimension-parameterized procedural structured grid (2D-validated; 3D-ready).

    Stores only what the conventions require to be declarative: node size, domain bounds,
    and (in the game layer) one Element::Id per cell. Everything else - positions, cells,
    adjacency counts - is computed on the fly from analytic index algebra.
    """

    def __init__(self, size, mn=(0.0, 0.0), mx=(1.0, 1.0)):
        self.size = np.asarray(size, dtype=np.int64)      # nodes per dimension [-]
        assert (self.size >= 2).all(), "degenerate grid: need size >= 2 per dim"
        self.min = np.asarray(mn, dtype=float)            # [m]
        self.max = np.asarray(mx, dtype=float)            # [m]

    @property
    def nDim(self): return int(self.size.size)            # [-]

    @property
    def delta(self): return self.max - self.min           # [m] domain extent per dim

    def h(self): return self.delta / (self.size - 1)      # [m] node spacing (GridGeometry::h)

    # ---- fold/unfold: x fastest, then y, then z (exact port of the C++ pair) --
    @staticmethod
    def unfold(loc, IJK):
        """loc -> linear n. IJK = extent per dim over which folding occurs [-]."""
        loc = np.asarray(loc); IJK = np.asarray(IJK, dtype=np.int64)
        if loc.ndim == 1:                                  # single location vector
            x, y = int(loc[0]), int(loc[1])
            return y * IJK[0] + x if len(IJK) == 2 else \
                   int(loc[2]) * IJK[0] * IJK[1] + y * IJK[0] + x
        # vectorized over rows of loc [..., dim]: x fastest, then y, then z
        n = loc[..., 0].astype(np.int64) + loc[..., 1].astype(np.int64) * IJK[0]
        if len(IJK) == 3:
            n = n + loc[..., 2].astype(np.int64) * (IJK[0] * IJK[1])
        return n

    @staticmethod
    def fold(n, IJK):
        """linear n -> location. Mirrors GridGeometry::fold (Ak = Ix*Iy stack base)."""
        IJK = np.asarray(IJK, dtype=np.int64)
        if len(IJK) == 2:                                  # 2D: n = j*Ix + i
            j = n // IJK[0]; i = n - j * IJK[0]
            return (i, j) if np.ndim(n) == 0 else np.stack([i, j], axis=-1)
        Ak = IJK[0] * IJK[1]                               # stack base area [cells per z-slab]
        k = n // Ak; r = n - k * Ak                        # slab index + remainder [-]
        j = r // IJK[0]; i = r - j * IJK[0]                # x fastest within slab
        return (i, j, k) if np.ndim(n) == 0 else np.stack([i, j, k], axis=-1)

    def node_loc(self, n):   return self.fold(n, self.size)          # nodes fold over size
    def cell_loc(self, c):   return self.fold(c, self.size - 1)      # cells fold over size-1 (getCell)
    def n_cell(self):        return int(np.prod(self.size - 1))      # GridGeometry::nCell

    # ---- analytic geometry ----------------------------------------------------
    def position(self, node_n):
        """Node position [m]: locationToCoord CARTESIAN = min + h*loc."""
        loc = np.asarray(self.node_loc(node_n), dtype=float)
        return self.min + self.h() * loc

    def cell_center(self, cell_c):
        """Cell center [m]: corners span loc..loc+1 -> center at loc + 1/2 (pitch h)."""
        loc = np.asarray(self.cell_loc(cell_c), dtype=float)
        return self.min + self.h() * (loc + 0.5)

    def location(self, p):
        """Picking [m] -> node loc: GridGeometry::location = int((size-1)*(p-min)/delta)."""
        frac = (np.asarray(p, dtype=float) - self.min) / self.delta
        return tuple(int(v) for v in np.floor(frac * (self.size - 1)))

    def cell_of_point(self, p):
        """Picking [m] -> cell index n [-] via node loc clamped into the cell lattice."""
        loc = np.array(self.location(p))
        loc = np.clip(loc, 0, self.size - 2)              # last node column has no cell beyond it
        return int(self.unfold(loc, self.size - 1))

    def in_bounds_loc(self, loc):
        return all(0 <= int(loc[d]) < int(self.size[d]) for d in range(self.nDim))

# ---- self-tests: convention fidelity ----------------------------------------
def _test():
    g = GridLite(size=(7, 5), mn=(0.0, 0.0), mx=(0.06, 0.04))   # h = 0.01 m uniform [m]
    assert np.allclose(g.h(), 0.01)                              # delta/(size-1): 0.06/6, 0.04/4

    # fold/unfold round-trip over every cell index (x-fastest order check)
    nc = g.n_cell(); IJK = g.size - 1
    ns = np.arange(nc)
    locs = GridLite.fold(ns, IJK)
    assert np.array_equal(GridLite.unfold(locs, IJK), ns), "fold/unfold not inverse"
    # explicit order probe: n=1 must be (i+1, j) i.e. x fastest; n=Ix jumps a row in y
    assert tuple(g.cell_loc(0)) == (0, 0) and tuple(g.cell_loc(1)) == (1, 0)
    assert tuple(g.cell_loc(IJK[0])) == (0, 1), "y must be second-fastest"

    # positions: node grid spacing h; cell centers offset by half pitch
    p0 = g.position(0); assert np.allclose(p0, [0.0, 0.0])                  # [m]
    c5 = g.cell_center(5)                                                    # loc (0,1)? n=5 -> i=0,j=1? Ix=6: j=0,i=5 -> (5,0)
    assert tuple(g.cell_loc(5)) == (5, 0) and np.allclose(c5, [0.055, 0.005])  # center = min + h*(loc+.5)

    # picking round-trip: point inside cell -> same cell index
    rng = np.random.default_rng(3)
    for _ in range(200):
        c = int(rng.integers(nc))
        ctr = g.cell_center(c); jitter = rng.uniform(-0.4, 0.4, 2) * g.h()   # stay inside cell [m]
        assert g.cell_of_point(ctr + jitter) == c, "pick/center mismatch"

    # id encoding sanity: bands disjoint, int16-representable, count decode exact
    for k in range(COUNT_BAND):
        cid = REVEAL_BASE + k
        assert is_revealed(cid) and count_of(cid) == k and 0 <= cid <= ID_MAX
    for special in (FLAGGED, MINE, EXPLODED):
        assert not is_revealed(special) and count_of(special) is None

    # canonical PRNG sanity: deterministic per seed, uniform-ish range [0,1)
    seq1 = [mulberry32(42)() for _ in range(1)]                  # fresh generator each call -> same first value
    assert all(mulberry32(42)() == seq1[0] for _ in range(3)), "mulberry32 determinism"
    r = mulberry32(7); s = [r() for _ in range(64)]
    assert all(0.0 <= v < 1.0 for v in s) and len(set(s)) > 60, "range/diversity"
    print("grid_core OK: fold/unfold x-fastest inverse; h/center/picking consistent; id bands valid")

if __name__ == "__main__":
    _test()
