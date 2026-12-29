// test_collapse.mjs — kinetics collapse engine (web/collapse.js): simultaneous
// gravity + collision resolution. Asserts termination, no interpenetration at
// rest, blocks actually come down, and determinism.
import * as J from './jenga.js';
import { createWorld, stepWorld, halfExtents } from './collapse.js';

let pass = 0, fail = 0;
function ok(cond, name) { if (cond) pass++; else { fail++; console.error('FAIL:', name); } }

function runToRest(world, maxFrames = 20000) {
    let frames = 0;
    while (!world.done && frames < maxFrames) { stepWorld(world, 1 / 60); frames++; }
    return frames;
}
function interpenetrates(bodies) {
    for (let i = 0; i < bodies.length; i++)
        for (let j = i + 1; j < bodies.length; j++) {
            const a = bodies[i], c = bodies[j];
            const ea = halfExtents(a), ec = halfExtents(c);
            if (Math.abs(a.x - c.x) < ea.hx + ec.hx - 1e-9
                && Math.abs(a.y - c.y) < ea.hy + ec.hy - 1e-9
                && Math.abs(a.z - c.z) < ea.hz + ec.hz - 1e-9) return true;
        }
    return false;
}

// Full tower after a fatal base pull: everything settles, nothing overlaps.
{
    const S = J.createTower(9);
    J.pullBlock(S, 1); J.settle(S);
    J.pullBlock(S, 0); const ev = J.settle(S);
    ok(ev.some(e => e.type === 'tip') && S.over, 'core reports a tip (collapse trigger)');
    const world = createWorld(S.blocks, ev.find(e => e.type === 'tip'));
    let frames = 0;
    while (!world.done && frames < 20000) { stepWorld(world, 1 / 60); frames++; }
    ok(world.done, 'kinetics sim terminates');
    const settleS = frames / 60;                               // s of simulated time
    ok(settleS >= 1.5 && settleS <= 4.0,
       `collapse settles in the natural 2-3s window (got ${settleS.toFixed(2)}s)`);
    ok(!interpenetrates(world.bodies), 'no resting bodies interpenetrate');
    ok(world.bodies.every(b => b.y >= J.FLOOR_Y + halfExtents(b).hy - 1e-9), 'no body below the floor');
    ok(world.bodies.some(b => Math.abs(b.y - (J.FLOOR_Y + halfExtents(b).hy)) < 1e-6), 'some blocks end on the floor');
    ok(world.bodies.filter(b => b.flat).length >= 2, 'several blocks tip over flat');
}
// Determinism: identical runs give identical final positions.
{
    const mk = () => {
        const S = J.createTower(9);
        J.pullBlock(S, 1); J.settle(S); J.pullBlock(S, 0); const ev = J.settle(S);
        const w = createWorld(S.blocks, ev.find(e => e.type === 'tip'));
        runToRest(w);
        return w.bodies.map(b => [b.id, +b.x.toFixed(6), +b.y.toFixed(6), +b.z.toFixed(6), !!b.flat]);
    };
    ok(JSON.stringify(mk()) === JSON.stringify(mk()), 'collapse is deterministic');
}
// A stable tower with no tip event does not spontaneously collapse.
{
    const world = createWorld(J.createTower(9).blocks, null);
    runToRest(world);
    ok(world.done && world.bodies.every(b => !b.flat), 'stable tower stays standing');
}
// Orphaned block falls and rests on the table.
{
    const blocks = [
        { id: 0, layer: 0, slot: 1, x: 0, z: 0, y: J.BLOCK_H / 2, yaw: 0, state: 'down' },
        { id: 1, layer: 1, slot: 1, x: 0, z: 0, y: 1.5 * J.BLOCK_H, yaw: 90, state: 'tower' },
    ];
    const world = createWorld(blocks, null);
    runToRest(world);
    const top = world.bodies.find(b => b.id === 1);
    ok(Math.abs(top.y - J.BLOCK_H / 2) < 1e-6 && !top.flat, 'orphaned block rests upright on the table');
}

console.log(`test_collapse: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
