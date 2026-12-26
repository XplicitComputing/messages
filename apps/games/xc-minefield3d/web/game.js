// game.js — minesweeper core mirroring grid_core.py / game3d.py conventions 1:1.
// Loaded as a classic script (browser global MS3D) or via require() in node tests.
// Conventions (from xcompute source): fold/unfold x-fastest; cells fold over size-1;
// state = Element::Id int16 bands (0 Default/HIDDEN, [1..64] REVEALED(k)=k+1,
// 1000 FLAGGED, 1001 MINE, 1002 EXPLODED); negatives reserved for utility — never written.
(function (root, factory) {
    const api = factory();
    if (typeof module !== "undefined" && module.exports) module.exports = api;   // node
    else root.MS3D = api;                                                         // browser
})(typeof self !== "undefined" ? self : globalThis, function () {
"use strict";

// ---- id bands (grid_core.py) -------------------------------------------------
const ID_MAX = 32767;                 // Element::MaxID — int16 runtime bound
const HIDDEN = 0;                     // Element::Default — opaque shell
const REVEAL_BASE = 1, COUNT_BAND = 64;   // revealed: id = k+1, k in [0..63] (Moore-26 max 26 fits)
const FLAGGED = 1000, MINE = 1001, EXPLODED = 1002;

const isRevealed = (id) => id >= REVEAL_BASE && id < REVEAL_BASE + COUNT_BAND;
const countOf = (id) => (isRevealed(id) ? id - REVEAL_BASE : null);

// ---- fold/unfold: x fastest, then y, then z (GridGeometry::unfold case 3) -----
function unfold(i, j, k, Ix, Iy) { return k * (Ix * Iy) + j * Ix + i; }
function fold(n, Ix, Iy) {                       // n -> [i,j,k] over cell extent IJK=(Ix,Iy,...)
    const Ak = Ix * Iy;                          // stack base area [-]
    const kk = Math.floor(n / Ak);               // slab index
    const r = n - kk * Ak;                       // remainder within slab
    const jj = Math.floor(r / Ix);
    return [r - jj * Ix, jj, kk];                // x fastest inside slab
}

// ---- seeded PRNG (mulberry32) — deterministic games across Python/JS parity ---
function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
        a |= 0; a = (a + 0x6D2B79F5) | 0;
        let t = Math.imul(a ^ (a >>> 15), 1 | a);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

class Game {
    constructor(n, m, seed = 1) {
        this.n = n;                                        // cells per axis [-]
        this.m = Math.min(m, n ** 3 - 27);                 // mine budget M [-]; safety zone placeable
        this.h = 0.01;                                     // pitch h [m] — SI global (GridLite parity)
        this.L = n * this.h;                               // board edge [m]
        this.rng = mulberry32(seed);
        this.ids = new Int16Array(n ** 3).fill(HIDDEN);    // THE state: Element::Id per cell
        this.mines = null;                                 // private Uint8Array — never exported
        this.flags = 0;                                    // gauge F <= M [-]
        this._k = null;                                    // cached counts field (Int16Array)
        this.over = false;                                 // game-over latch
    }

    setId(c, v) {                                          // loud failure where C++ would wrap silently
        if (!(v >= 0 && v <= ID_MAX)) throw new RangeError(`id ${v} outside int16 user space`);
        this.ids[c] = v;
    }

    cellLoc(c) { return fold(c, this.n, this.n); }         // cells fold over size-1 = n per axis
    centerOf(c) { const [i, j, k] = this.cellLoc(c);       // cell center [m] = min + h*(loc+0.5)
        return [(i + 0.5) * this.h, (j + 0.5) * this.h, (k + 0.5) * this.h]; }

    neighbors(c) {                                         // Moore-26 via loc algebra, bounds-filtered
        const [i, j, k] = this.cellLoc(c), n = this.n, out = [];
        for (let dk = -1; dk <= 1; dk++) for (let dj = -1; dj <= 1; dj++) for (let di = -1; di <= 1; di++) {
            if (!di && !dj && !dk) continue;
            const a = i + di, b = j + dj, e = k + dk;
            if (a >= 0 && a < n && b >= 0 && b < n && e >= 0 && e < n) out.push(unfold(a, b, e, n, n));
        }
        return out;
    }

    countsField() {                                        // k(c) = Moore-26 adjacent mines [-]
        if (this._k) return this._k;
        const n = this.n, k = new Int16Array(n ** 3);
        for (let c = 0; c < k.length; c++) {
            let s = 0;
            for (const v of this.neighbors(c)) s += this.mines[v];
            k[c] = s;                                      // <= 26 fits the count band [1..64]
        }
        return (this._k = k);
    }

    placeMines(first) {                                    // first-click safety: exclude cell + 26 nbrs
        const excl = new Set(this.neighbors(first)); excl.add(first);
        let cand = [];
        for (let c = 0; c < this.n ** 3; c++) if (!excl.has(c)) cand.push(c);
        if (cand.length < this.m) {                        // dense-board fallback: exclude clicked only
            cand = []; for (let c = 0; c < this.n ** 3; c++) if (c !== first) cand.push(c);
        }
        this.mines = new Uint8Array(this.n ** 3);
        for (let s = 0; s < this.m; s++) {                 // partial Fisher-Yates on candidate list
            const r = s + Math.floor(this.rng() * (cand.length - s));
            [cand[s], cand[r]] = [cand[r], cand[s]];
            this.mines[cand[s]] = 1;
        }
    }

    reveal(first) {                                        // BFS flood front through zero-count cells
        if (!this.mines) { this.placeMines(first); this._k = null; }   // flag protection (classic):
        const k = this.countsField(), opened = [];         // flood enters only pristine HIDDEN cells —
        const q = [first];                                 // mirrored exactly in game3d.py reveal()
        while (q.length) {
            const u = q.pop();
            if (this.ids[u] !== HIDDEN || this.mines[u]) continue;
            this.setId(u, REVEAL_BASE + k[u]);             // distance code rides in the id itself
            opened.push(u);
            if (k[u] === 0) for (const v of this.neighbors(u))
                if (this.ids[v] === HIDDEN && !this.mines[v]) q.push(v);
        }
        return opened;
    }

    toggleFlag(c) {
        if (this.over) return;
        if (this.ids[c] === HIDDEN) {
            if (this.flags >= this.m) throw new Error("flag budget exceeded");
            this.setId(c, FLAGGED); this.flags++;
        } else if (this.ids[c] === FLAGGED) { this.setId(c, HIDDEN); this.flags--; }
    }

    detonate(c) {                                          // expose ordnance; exactly one crater
        this.over = true;
        for (let i = 0; i < this.mines.length; i++) if (this.mines[i]) this.setId(i, MINE);
        this.setId(c, EXPLODED);
    }

    won() {
        if (!this.mines) return false;
        for (let c = 0; c < this.ids.length; c++)
            if (!this.mines[c] && !isRevealed(this.ids[c])) return false;
        return true;
    }

    // ---- CPU picking: Amanatides-Woo DDA mirroring the shader's march semantics.
    // Revealed cells are void (ray passes); any non-revealed cell is an opaque target.
    pick(ro, rd) {                                         // ro,rd [m], [-] -> cell index or -1
        const n = this.n, h = this.h;
        let t0 = 0, t1 = Infinity;                         // slab clip against board AABB [0,L]^3
        for (let a = 0; a < 3; a++) {
            if (Math.abs(rd[a]) < 1e-12) { if (ro[a] < 0 || ro[a] > this.L) return -1; continue; }
            let ta = (0 - ro[a]) / rd[a], tb = (this.L - ro[a]) / rd[a];
            if (ta > tb) [ta, tb] = [tb, ta];
            t0 = Math.max(t0, ta); t1 = Math.min(t1, tb);
            if (t0 > t1) return -1;
        }
        const p = [ro[0] + rd[0] * (t0 + 1e-6), ro[1] + rd[1] * (t0 + 1e-6), ro[2] + rd[2] * (t0 + 1e-6)];
        const cell = [Math.floor(p[0] / h), Math.floor(p[1] / h), Math.floor(p[2] / h)];
        const sstep = [Math.sign(rd[0]), Math.sign(rd[1]), Math.sign(rd[2])];
        const tDelta = [Math.abs(h / rd[0] || Infinity), Math.abs(h / rd[1] || Infinity), Math.abs(h / rd[2] || Infinity)];
        const tMax = [0, 1, 2].map((a) => {
            if (sstep[a] === 0) return Infinity;
            const plane = sstep[a] > 0 ? (cell[a] + 1) * h : cell[a] * h;
            return Math.max(0, (plane - p[a]) / rd[a]);
        });
        for (let guard = 0; guard < 6 * n * n; guard++) {
            if (cell[0] < 0 || cell[1] < 0 || cell[2] < 0 ||
                cell[0] >= n || cell[1] >= n || cell[2] >= n) break;
            const c = unfold(cell[0], cell[1], cell[2], n, n);
            if (!isRevealed(this.ids[c])) return c;        // opaque target (hidden/flagged/post-blast)
            let a = 0;                                     // advance to next slab boundary
            if (tMax[1] < tMax[a]) a = 1;
            if (tMax[2] < tMax[a]) a = 2;
            cell[a] += sstep[a]; tMax[a] += tDelta[a];
        }
        return -1;
    }

    exportBundle() {                                      // public state only — mine mask never leaves
        return { name: "minesweeper_board", n: [this.n, this.n, this.n], h_m: this.h,
                 min_m: [0, 0, 0], max_m: [this.L, this.L, this.L], ids: Array.from(this.ids) };
    }

    loadBundle(b) {                                       // accept a Python-exported snapshot (?demo mode)
        if (b.n[0] !== this.n || b.ids.length !== this.n ** 3) throw new Error("bundle/board mismatch");
        for (let c = 0; c < b.ids.length; c++) this.setId(c, b.ids[c]);
    }
}

return { ID_MAX, HIDDEN, REVEAL_BASE, COUNT_BAND, FLAGGED, MINE, EXPLODED,
         isRevealed, countOf, unfold, fold, mulberry32, Game };
});
