/**
 * Contact-solver self-checks for web/physics.js (node, no browser needed).
 *
 * The parity test uses a single body, so it cannot see element-element interactions at all.
 * These checks assert physics, not just finiteness: momentum bookkeeping through collisions,
 * symmetry of head-on impacts, rest stacking, and bounded behaviour on coincident centers.
 * Run: node web/tests/contact_test.js   (from the xc-testbed directory)
 */
const path = require("path");
const { World } = require(path.join(__dirname, "..", "physics.js"));

let failures = 0;
function check(name, ok, detail) {
    console.log(`  [${ok ? "PASS" : "FAIL"}] ${name}${detail ? ` -- ${detail}` : ""}`);
    if (!ok) { failures++; }
}
const finiteAll = (w) => [...w.pos, ...w.vel].every(Number.isFinite);

// 1. Vertical stack: a body dropped onto another must not acquire spurious lateral velocity,
//    and the dropper must come to rest ON TOP of the resting body.
{
    const w = new World(2);
    w.setBody(0, { x: 0, y: 5.0, z: 0, vx: 0, vy: -3, vz: 0, mass: 12, area: 0.45, cd: 0.35, cl: 0.05, rad: 0.6 });
    w.setBody(1, { x: 0, y: 0.6, z: 0, vx: 0, vy: 0, vz: 0, mass: 12, area: 0.45, cd: 0.35, cl: 0.05, rad: 0.6 });
    let maxLateral = 0;                                   // [m/s] worst spurious |vx|,|vz| over the run
    for (let s = 0; s < 900; s++) { w.step(); maxLateral = Math.max(maxLateral, Math.abs(w.vel[0]), Math.abs(w.vel[2])); }
    const stacked = w.pos[1] > w.pos[4] + 1.0;           // [m] centers separated vertically by ~rsum
    check("stack: no spurious lateral velocity", maxLateral < 1e-9, `max |vx|,|vz| = ${maxLateral.toExponential(2)} m/s`);
    check("stack: dropper rests on top (y0 > y1 + 1.0 m)", stacked && finiteAll(w),
          `y0=${w.pos[1].toFixed(3)} m, y1=${w.pos[4].toFixed(3)} m`);
}

// 2. Free-space head-on collision: internal impulses must cancel -- total momentum evolves
//    only under gravity, p(t) = p(0) - (m0+m1)*g*t, exactly, through the collision.
{
    const w = new World(2);
    const m = 5.0;                                       // [kg] equal masses
    w.setBody(0, { x: -1.0, y: 50.0, z: 0, vx: 4, vy: 0, vz: 0, mass: m, area: 0, cd: 0, cl: 0, rad: 0.6 });
    w.setBody(1, { x:  1.3, y: 50.0, z: 0, vx: -4, vy: 0, vz: 0, mass: m, area: 0, cd: 0, cl: 0, rad: 0.6 });
    const p0x = m * (w.vel[0] + w.vel[3]);               // [kg*m/s] initial total x-momentum (= 0)
    let worstDp = 0;                                     // [kg*m/s] momentum bookkeeping error
    for (let s = 1; s <= 240; s++) {                     // 1 s of flight: they meet and collide mid-air
        w.step();
        const px = m * (w.vel[0] + w.vel[3]);            // gravity is vertical: x-momentum conserved exactly
        worstDp = Math.max(worstDp, Math.abs(px - p0x));
    }
    const sep = Math.hypot(w.pos[0] - w.pos[3], w.pos[1] - w.pos[4]);   // [m] center distance after impact
    check("collision: x-momentum conserved through impact", worstDp < 1e-9, `worst |dp| = ${worstDp.toExponential(2)} kg*m/s`);
    check("collision: bodies separate to >= rsum - slop", sep > 1.2 - 0.05 && finiteAll(w), `sep = ${sep.toFixed(3)} m (rsum 1.2)`);
}

// 3. Head-on symmetry: equal masses, mirrored states -> mirrored outcomes forever after.
{
    const w = new World(2);
    for (const [i, x, vx] of [[0, -2.0, 6.0], [1, 2.0, -6.0]]) {
        w.setBody(i, { x, y: 50.0, z: 0, vx, vy: 0, vz: 0, mass: 7.0, area: 0, cd: 0, cl: 0, rad: 0.6 });
    }
    for (let s = 0; s < 240; s++) { w.step(); }
    const symV = Math.abs(w.vel[0] + w.vel[3]) < 1e-9 &&          // total x-momentum still zero
                 Math.abs(Math.abs(w.vel[0]) - Math.abs(w.vel[3])) < 1e-9;   // equal speeds
    check("collision: head-on symmetry preserved", symV, `v0x=${w.vel[0].toFixed(4)}, v1x=${w.vel[3].toFixed(4)} m/s`);
}

// 4. Coincident centers (degenerate normal): bounded deterministic separation, never NaN/Inf.
{
    const w = new World(2);
    for (const i of [0, 1]) {
        w.setBody(i, { x: 0, y: 50.0, z: 0, vx: 0, vy: 0, vz: 0, mass: 3.0, area: 0, cd: 0, cl: 0, rad: 0.6 });
    }
    for (let s = 0; s < 120; s++) { w.step(); }                    // 0.5 s of separation from rest
    const d = Math.hypot(w.pos[0] - w.pos[3], w.pos[1] - w.pos[4], w.pos[2] - w.pos[5]);   // [m]
    check("degenerate: coincident centers separate along a deterministic axis",
          finiteAll(w) && d > 0.0, `center distance after 0.5 s = ${d.toFixed(3)} m`);
}

// 5. Frozen slots take no part: an inactive body neither collides nor falls.
{
    const w = new World(3);
    w.setBody(0, { x: 0, y: 2.0, z: 0, vx: 0, vy: -2, vz: 0, mass: 10, area: 0, cd: 0, cl: 0, rad: 0.6 });
    w.setBody(1, { x: 0, y: 0.6, z: 0, vx: 0, vy: 0, vz: 0, mass: 10, area: 0, cd: 0, cl: 0, rad: 0.6 });
    w.setBody(2, { x: 99, y: -50, z: 0, vx: 0, vy: 0, vz: 0, mass: 1, area: 0, cd: 0, cl: 0, rad: 0.05 });
    w.setActive(2, false);
    for (let s = 0; s < 600; s++) { w.step(); }
    check("frozen slot: stays put and never collides", w.pos[7] === -50 && finiteAll(w), `y2 = ${w.pos[7]} m`);
}

console.log(`xc-testbed contacts: ${failures === 0 ? "ALL CHECKS PASSED" : `${failures} FAILED`}`);
process.exit(failures === 0 ? 0 : 1);
