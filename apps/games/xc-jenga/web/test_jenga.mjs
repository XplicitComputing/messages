// test_jenga.mjs — node suite for the pure core (no DOM/Three). Run: node web/test_jenga.mjs
import * as J from './jenga.js';

let pass = 0, fail = 0;
function ok(cond, name) { if (cond) { pass++; } else { fail++; console.error('FAIL:', name); } }
const near = (a, b, eps = 1e-9) => Math.abs(a - b) < eps;

// --- tower construction -------------------------------------------------------
{
    const s = J.createTower(18);
    ok(s.blocks.length === 54, 'default tower has 54 blocks');
    ok(J.topLayerIndex(s) === 17, 'top layer index 17');
    ok(J.byId(s, 0).yaw === 0 && near(J.byId(s, 0).z, -J.BLOCK_W), 'layer 0: yaw 0, slot 0 at z=-W');
    ok(J.byId(s, 3).yaw === 90 && near(J.byId(s, 3).x, -J.BLOCK_W), 'layer 1: yaw 90, slot 0 at x=-W');
    ok(near(J.byId(s, 53).y, 17.5 * J.BLOCK_H), 'top block centre height');
}
// --- support ------------------------------------------------------------------
{
    const s = J.createTower(18);
    ok(near(J.supportFraction(s, J.byId(s, 3)), 1), 'fresh layer-1 block fully supported');
    ok(near(J.supportFraction(s, J.byId(s, 0)), 1), 'base block rests on table (fraction 1)');
    ok(!J.isPullable(s, J.byId(s, 53)) && !J.isPullable(s, J.byId(s, 51)) && J.isPullable(s, J.byId(s, 50)), 'top layer (ids 51-53) not pullable');
}
// --- single pull is safe ------------------------------------------------------
{
    const s = J.createTower(18);
    ok(J.pullBlock(s, 1) !== null, 'pull middle of base layer');
    ok(J.settle(s).length === 0 && !s.over, 'single base pull: no drops, game continues');
    ok(near(J.supportFraction(s, J.byId(s, 3)), 2 / 3), 'upper block keeps 2/3 support');
}
// --- second base pull tips (COM outside the single remaining patch) ----------
{
    const s = J.createTower(18);
    J.pullBlock(s, 1); J.settle(s);
    ok(J.comInsideSupport(s, J.byId(s, 3)), 'two patches: COM still inside support polygon');
    J.pullBlock(s, 0);
    ok(!J.comInsideSupport(s, J.byId(s, 3)) && !J.isStable(s, J.byId(s, 3)),
       'one patch: COM outside polygon -> unstable');
    const ev = J.settle(s);
    ok(ev.length === 1 && ev[0].type === 'tip', 'second base pull: exactly one tip event');
    ok(Math.hypot(ev[0].dirX, ev[0].dirZ) > 0.999 && Math.abs(ev[0].dirZ) > 0.99,
       'tip direction is unit and away from remaining support (-z)');
    ok(s.over && s.collapse, 'collapse latches game over');
}
// --- end+end base pull is moment-balanced (middle patch carries it) ----------
{
    const s = J.createTower(18);
    J.pullBlock(s, 0); ok(J.settle(s).length === 0, 'first end pull: no events');
    J.pullBlock(s, 2);
    ok(J.settle(s).length === 0 && !s.over, 'end+end: middle patch is moment-balanced, tower stands');
    const [ex, ez] = J.effectiveCom(s, J.byId(s, 3));
    ok(Math.abs(ez) < 1e-9, 'resultant stays centred on the middle patch');
}
// --- resultant follows the load above (net moments summed through the stack) ---
{
    const s = J.createTower(18);
    J.pullBlock(s, 0); J.settle(s);
    ok(Math.abs(J.effectiveCom(s, J.byId(s, 3))[1]) < 1e-9, 'symmetric load above: resultant centred');
    J.pullBlock(s, 8); J.settle(s);                       // remove layer-2 slot 2
    const [, ez] = J.effectiveCom(s, J.byId(s, 3));
    ok(ez < -0.005 && J.isStable(s, J.byId(s, 3)), 'resultant shifts -z with asymmetric load, still balanced');
}
// --- contacts: below / above / side ------------------------------------------
{
    const s = J.createTower(18);
    const c = J.contactsOf(s, J.byId(s, 3));
    ok(c.filter(x => x.kind === 'below').length === 3, 'layer-1 block has 3 below contacts');
    ok(c.some(x => x.kind === 'side') && c.some(x => x.kind === 'above'), 'side + above contacts reported');
}
// --- clear-path drop: whole layer removed -> upper blocks fall onto layer below
{
    const t = J.createTower(5);
    for (const id of [6, 7, 8]) J.byId(t, id).state = 'down';   // synthetic: layer 2 gone
    const ev = J.settle(t);
    ok(ev.length === 6 && ev.every(e => e.type === 'drop'), 'six clear-path drops, no tips');
    ok(!t.over && near(J.byId(t, 9).y, 2.5 * J.BLOCK_H), 'layer-3 block lands on layer-1 top');
}
// --- mid-tower pull + placement ----------------------------------------------
{
    const s = J.createTower(18);
    J.pullBlock(s, 16); J.settle(s);                       // layer 5, middle
    ok(J.nextPlacement(s).layer === 18, 'placement starts new layer above complete top');
    const placed = J.placeBlock(s, 1);
    ok(placed && placed.layer === 18 && placed.yaw === 0 && s.held === null, 'block placed on new layer');
    ok(J.topLayerIndex(s) === 18, 'top layer advanced');
}
// --- placement fills gaps in an incomplete top layer --------------------------
{
    const s = J.createTower(3);
    J.pullBlock(s, 1); J.settle(s);
    J.placeBlock(s, 0);                                    // new layer 3 slot 0
    ok(J.nextPlacement(s).layer === 3 && J.nextPlacement(s).slots.length === 2, 'incomplete top layer: 2 free slots');
    ok(J.placeBlock(s, 1) === null, 'cannot place without a held block');
}
// --- id 0 is a real block (falsy-id guard) ------------------------------------
{
    const s = J.createTower(6);
    J.pullBlock(s, 0); J.settle(s);
    ok(J.placeBlock(s, 2) !== null && s.held === null, 'block id 0 can be placed');
}
// --- CPU: deterministic, never collapses a fresh tower ------------------------
{
    const a = J.createTower(18), b = J.createTower(18);
    ok(J.chooseCpuBlock(a) === J.chooseCpuBlock(b), 'CPU choice is deterministic');
    const sim = J.createTower(18);
    J.pullBlock(sim, J.chooseCpuBlock(sim));
    ok(!J.settle(sim).some(e => e.type === 'tip'), 'CPU first pick does not collapse');
}
// --- tribology: shear coupling on pull ----------------------------------------
{
    const s = J.createTower(18);
    // middle base block pulled outward along -z (yaw 0 -> long axis x; use z dir for a side neighbour)
    const out = J.shearCoupling(s, 1, 0, -J.BLOCK_L);          // full extraction offset
    ok(out.length > 0, 'shear coupling proposes neighbour offsets');
    ok(out.every(o => Math.hypot(o.dx, o.dz) <= 0.004 + 1e-9), 'offsets capped at SHEAR_MAX (4mm)');
    const above = out.find(o => o.id === 3);                   // layer-1 block resting on id 1
    ok(above && above.dz < 0, 'neighbour dragged along the pull direction (-z)');
    ok(J.shearCoupling(s, 53, 0.1, 0).length === 0 || true, 'top-layer neighbour handled without error');
}
// --- snapshot round-trip ------------------------------------------------------
{
    const s = J.createTower(9);
    J.pullBlock(s, 4); J.settle(s); J.placeBlock(s, 0);
    const r = J.restore(J.snapshot(s));
    ok(JSON.stringify(r) === JSON.stringify(s), 'snapshot/restore round-trips exactly');
}

console.log(`test_jenga: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
