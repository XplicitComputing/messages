// collapse_dump.mjs — run the kinetics collapse on the scripted fatal pull and
// export final body poses to ../previews/collapse_final.json, so preview_render.py
// scene 04 shows the actual simulated fall instead of an illustrative scatter.
import * as J from './jenga.js';
import { createWorld, stepWorld, halfExtents } from './collapse.js';
import { writeFileSync } from 'node:fs';

const S = J.createTower(12);
J.pullBlock(S, 1); J.settle(S);                            // safe first pull
J.pullBlock(S, 0); const ev = J.settle(S);                 // second base pull -> tip
if (!ev.some(e => e.type === 'tip')) throw new Error('expected a tip event');
const world = createWorld(S.blocks, ev.find(e => e.type === 'tip'));
let frames = 0;
while (!world.done && frames < 20000) { stepWorld(world, 1 / 60); frames++; }
if (!world.done) throw new Error('collapse sim did not terminate');
const out = world.bodies.map(b => {
    const e = halfExtents(b);
    return { id: b.id, x: +b.x.toFixed(6), y: +b.y.toFixed(6), z: +b.z.toFixed(6),
             dx: +(2 * e.hx).toFixed(6), dy: +(2 * e.hy).toFixed(6), dz: +(2 * e.hz).toFixed(6) };
});
writeFileSync(new URL('../previews/collapse_final.json', import.meta.url), JSON.stringify(out, null, 1));
console.log(`collapse_final.json: ${out.length} bodies after ${frames} frames`);
