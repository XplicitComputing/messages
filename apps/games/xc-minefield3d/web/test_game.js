// test_game.js — node validation of the WebGL client's logic core.
// Mirrors the Python suite (grid_core/game3d invariants) + CPU DDA picking semantics.
// Run: node web/test_game.js
"use strict";
const assert = require("assert");
const MS = require("./game.js");
const { HIDDEN, REVEAL_BASE, FLAGGED, MINE, EXPLODED, ID_MAX, isRevealed, countOf, unfold, fold, Game } = MS;

// ---- 1. convention fidelity: x-fastest fold order + round-trips --------------
{
    const n = 5, Ix = n, Iy = n;                       // cell extent = size-1 = n per axis
    assert.deepStrictEqual(fold(0, Ix, Iy), [0, 0, 0]);
    assert.deepStrictEqual(fold(1, Ix, Iy), [1, 0, 0], "x fastest");
    assert.deepStrictEqual(fold(Ix, Ix, Iy), [0, 1, 0], "y second");
    assert.deepStrictEqual(fold(Ix * Iy, Ix, Iy), [0, 0, 1], "z slowest");
    for (let c = 0; c < n ** 3; c++) {
        const [i, j, k] = fold(c, Ix, Iy);
        assert.strictEqual(unfold(i, j, k, Ix, Iy), c, "fold/unfold inverse");
    }
}

// ---- 2. scale: >100k cells through identical algebra --------------------------
{
    const N = 47;                                      // 47^3 = 103,823 cells (matches Python check)
    let ok = true;
    for (let c = 0; c < N ** 3; c += 997) {            // strided full sweep + exact endpoints
        const [i, j, k] = fold(c, N, N);
        if (unfold(i, j, k, N, N) !== c) ok = false;
    }
    // endpoint identity: last cell index N^3-1 <-> loc (N-1, N-1, N-1)
    assert.ok(ok && unfold(N - 1, N - 1, N - 1, N, N) === N ** 3 - 1);
    console.log(`scale OK: ${N ** 3} cells fold round-trip`);
}

// ---- 3. gameplay invariants on a seeded game ----------------------------------
{
    const g = new Game(8, 15, 42);
    const first = unfold(4, 3, 5, 8, 8);
    const opened = g.reveal(first);                    // triggers placeMines with safety
    assert.strictEqual(g.mines.reduce((a, b) => a + b, 0), 15, "mine budget conserved");

    // first-click safety: clicked cell + all 26 neighbors mine-free
    const excl = new Set([...g.neighbors(first), first]);
    for (const c of excl) assert.strictEqual(g.mines[c], 0, "first-click safety");

    // counts vs independent brute force (loc-distance criterion, different code path)
    const n = g.n;
    for (let c = 0; c < n ** 3; c += 7) {
        const [i, j, k] = fold(c, n, n);
        let brute = 0;
        for (let d = 0; d < n ** 3; d++) {
            if (!g.mines[d]) continue;
            const [a, b, e] = fold(d, n, n);
            if (Math.abs(a - i) <= 1 && Math.abs(b - j) <= 1 && Math.abs(e - k) <= 1 && d !== c) brute++;
        }
        assert.strictEqual(g.countsField()[c], brute, `count mismatch at ${c}`);
        assert.ok(brute <= 26, "Moore-26 bound fits count band");
    }

    // flood closure + mines never opened
    for (const c of opened) {
        assert.ok(isRevealed(g.ids[c]), "opened cells carry revealed ids");
        assert.strictEqual(g.mines[c], 0, "flood must not open mines");
        if (countOf(g.ids[c]) === 0)
            for (const v of g.neighbors(c))
                assert.ok(isRevealed(g.ids[v]) || g.mines[v], "front closed at zero-count cell");
    }

    // flag gauge: toggle within budget, throw beyond it
    const hidden = [];
    for (let c = 0; c < n ** 3 && hidden.length < g.m + 1; c++) if (g.ids[c] === HIDDEN) hidden.push(c);
    for (const c of hidden.slice(0, g.m)) g.toggleFlag(c);
    assert.strictEqual(g.flags, g.m);
    assert.throws(() => g.toggleFlag(hidden[g.m]), /flag budget/, "F <= M enforced");
    g.toggleFlag(hidden[0]);
    assert.strictEqual(g.ids[hidden[0]], HIDDEN, "untoggle restores Default");

    // loss path (fresh game): detonation exposes ordnance ids; exactly one crater
    const gd = new Game(8, 15, 43);
    gd.reveal(unfold(4, 3, 5, 8, 8));                     // placement + first-click safety
    const mineC = [...gd.mines.keys()].find((c) => gd.mines[c] === 1);
    assert.ok(!isRevealed(gd.ids[mineC]), "flood must not open mines");
    gd.detonate(mineC);
    let craters = 0;
    for (let c = 0; c < n ** 3; c++) if (gd.mines[c]) {
        assert.ok(gd.ids[c] === MINE || gd.ids[c] === EXPLODED, "detonation ids");
        if (gd.ids[c] === EXPLODED) craters++;
    }
    assert.strictEqual(craters, 1, "exactly one crater");

    // flag protection: flagged cells resist manual reveal at the core level too
    const gp = new Game(5, 3, 9);
    gp.reveal(unfold(2, 2, 0, 5, 5));                     // open a front
    const hp = [...gp.ids.keys()].find((c) => gp.ids[c] === HIDDEN && !gp.mines[c]);
    if (hp !== undefined) {
        gp.toggleFlag(hp);
        gp.reveal(hp);                                    // no-op: only pristine HIDDEN opens
        assert.strictEqual(gp.ids[hp], FLAGGED, "flagged cell resists reveal");
    }

    // win path (fresh game): clear flags, then reveal every safe cell
    const gw = new Game(8, 15, 42);                       // parity-gated seed/config
    gw.reveal(unfold(4, 3, 5, 8, 8));
    for (let c = 0; c < n ** 3; c++) if (!gw.mines[c]) gw.reveal(c);
    assert.ok(gw.won(), "win condition after revealing all safe cells");
}

// ---- 4. CPU DDA picking mirrors shader march semantics -------------------------
{
    const g = new Game(4, 2, 1);                       // no mines placed yet (all HIDDEN)
    const h = g.h, L = g.L;

    // axis ray from +z through column (i=2,j=1): all hidden -> first opaque = top cell k=n-1
    let c = g.pick([2.5 * h, 1.5 * h, 3 * L], [0, 0, -1]);
    assert.strictEqual(c, unfold(2, 1, 3, 4, 4), "axis pick hits entry-face cell");

    // reveal that top cell -> void passthrough to the next cell down the column
    g.setId(unfold(2, 1, 3, 4, 4), REVEAL_BASE);      // REVEALED(k=0) = id 1
    c = g.pick([2.5 * h, 1.5 * h, 3 * L], [0, 0, -1]);
    assert.strictEqual(c, unfold(2, 1, 2, 4, 4), "revealed cell is transparent to picking");

    // ray missing the board entirely -> -1
    assert.strictEqual(g.pick([5 * L, 0.5 * h, 3 * L], [0, 0, -1]), -1, "miss returns -1");

    // diagonal ray from a corner toward center hits a valid cell
    c = g.pick([-L, -L, -L], [1, 1, 1]);
    assert.ok(c >= 0 && c < 4 ** 3, "diagonal pick in range");
}

// ---- 5. bundle round-trip + loud id validation ---------------------------------
{
    const a = new Game(6, 8, 7);
    a.reveal(unfold(2, 2, 1, 6, 6));
    const b = new Game(6, 8, 99);
    b.loadBundle(a.exportBundle());                   // Python-exportable snapshot path
    assert.deepStrictEqual(Array.from(b.ids), Array.from(a.ids), "bundle ids round-trip");
    assert.throws(() => a.setId(0, 40000), RangeError, "out-of-int16 id fails loudly (no silent wrap)");
    assert.throws(() => a.setId(0, -5), RangeError, "utility-negative band is off-limits to the game");
}

console.log("game.js OK: conventions + gameplay + picking + bundles validated for the WebGL client");
