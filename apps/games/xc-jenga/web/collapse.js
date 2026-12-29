// collapse.js — kinetics-based falling simulation for the game-over moment.
// Pure module (no DOM, no Three): all tower blocks become dynamic bodies at
// once under gravity. Pairwise AABB collision resolution (positional + impulse,
// restitution/friction) against each other, a static table box, and the floor
// plane; support-polygon tipping when the COM leaves the contact hull.
// Deterministic: fixed substep, no randomness. The core has already decided
// the tower falls — this module animates HOW it comes down.
import { BLOCK_L, BLOCK_W, BLOCK_H, TABLE_HALF_X, TABLE_HALF_Z, FLOOR_Y,
         convexHull, pointInConvex } from './jenga.js';

export const SUBSTEP = 1 / 240;                    // s, fixed integration step
const GRAVITY = 9.81;                              // m/s^2
const RESTITUTION = 0.15;                          // bounce [-]
const FRICTION = 0.15;                             // horizontal damping on contact [-]
const SLEEP_SPEED = 0.06;                          // m/s, below this a supported body sleeps
const MAX_TIME = 15;                               // s, safety cap: force-rest everything

export function halfExtents(b) {                   // [m] current AABB half extents
    if (b.flat) return b.flat;
    return b.yaw === 90 ? { hx: BLOCK_W / 2, hy: BLOCK_H / 2, hz: BLOCK_L / 2 }
                        : { hx: BLOCK_L / 2, hy: BLOCK_H / 2, hz: BLOCK_W / 2 };
}

export function createWorld(blocks, tipEvent = null) {
    const bodies = [];
    for (const b of blocks) {
        if (b.state !== 'tower' && b.state !== 'down') continue;   // held blocks are in a hand
        bodies.push({ id: b.id, x: b.x, y: b.y, z: b.z, yaw: b.yaw,
                      vx: 0, vy: 0, vz: 0, state: 'falling', tip: null, flat: null,
                      still: 0, forceTip: b.state === 'down' || (tipEvent !== null && b.id === tipEvent.id),
                      tipDir: tipEvent && b.id === tipEvent.id ? [tipEvent.dirX ?? 1, tipEvent.dirZ ?? 0] : null });
    }
    // Disturbance: bodies resting directly on the forced-tip block get a small
    // outward nudge so the failure propagates instead of freezing in place.
    const seed = bodies.find(b => b.forceTip);
    if (seed) for (const b of bodies) {
        if (b !== seed && Math.abs((b.y - BLOCK_H / 2) - (seed.y + BLOCK_H / 2)) < 1e-6
            && overlapRect(b, seed)) {
            const len = Math.hypot(b.x, b.z) || 1;
            b.vx += 0.04 * b.x / len; b.vz += 0.04 * b.z / len;    // m/s
        }
    }
    return { bodies, time: 0, done: false };
}

function overlapRect(a, b) {                       // horizontal overlap rect [m] or null
    const ea = halfExtents(a), eb = halfExtents(b);
    const x0 = Math.max(a.x - ea.hx, b.x - eb.hx), x1 = Math.min(a.x + ea.hx, b.x + eb.hx);
    const z0 = Math.max(a.z - ea.hz, b.z - eb.hz), z1 = Math.min(a.z + ea.hz, b.z + eb.hz);
    return (x1 > x0 && z1 > z0) ? { x0, x1, z0, z1 } : null;
}

// ---- tipping -------------------------------------------------------------------
function startTip(body, dirX, dirZ) {
    const e = halfExtents(body);
    const axis = Math.abs(dirX) >= Math.abs(dirZ) ? 'z' : 'x';
    const sign = axis === 'z' ? (Math.sign(dirX) || 1) : (Math.sign(dirZ) || 1);
    body.tip = { axis, sign, angle: 0, angVel: 0.12,
                 px: body.x + (axis === 'z' ? sign * e.hx : 0),   // pivot edge [m]
                 pz: body.z + (axis === 'x' ? sign * e.hz : 0),
                 py: body.y - e.hy, startX: body.x, startY: body.y, startZ: body.z };
    body.state = 'tipping';
}
function stepTip(body, bodies, dt) {
    const t = body.tip;
    t.angVel += (0.35 + 1.3 * Math.sin(t.angle)) * dt;   // gravity torque grows past vertical [rad/s^2]
    t.angle += t.angVel * dt;
    if (t.angle >= Math.PI / 2) { finishTip(body, bodies); return; }
    const phi = t.axis === 'z' ? -t.sign * t.angle : t.sign * t.angle;   // signed rotation [rad]
    if (t.axis === 'z') {
        const vx = t.startX - t.px, vy = t.startY - t.py;
        body.x = t.px + vx * Math.cos(phi) - vy * Math.sin(phi);
        body.y = t.py + vx * Math.sin(phi) + vy * Math.cos(phi);
    } else {
        const vz = t.startZ - t.pz, vy = t.startY - t.py;
        body.z = t.pz + vz * Math.cos(phi) - vy * Math.sin(phi);
        body.y = t.py + vz * Math.sin(phi) + vy * Math.cos(phi);
    }
}
function finishTip(body, bodies) {
    const t = body.tip, e = halfExtents(body);
    // final centre from the arc at 90 deg
    if (t.axis === 'z') {
        const vx = t.startX - t.px, vy = t.startY - t.py;
        body.x = t.px + (t.sign > 0 ? vy : -vy); body.y = t.py + Math.abs(vx);
    } else {
        const vz = t.startZ - t.pz, vy = t.startY - t.py;
        body.z = t.pz + (t.sign > 0 ? vy : -vy); body.y = t.py + Math.abs(vz);
    }
    // flat extents: the two non-axis extents swap
    body.flat = t.axis === 'z' ? { hx: e.hy, hy: e.hx, hz: e.hz }
                               : { hx: e.hx, hy: e.hz, hz: e.hy };
    // push outward along the tip direction until clear of every other body
    // at the landing height (table top if the footprint fits, else floor)
    const dx = t.axis === 'z' ? t.sign : 0, dz = t.axis === 'x' ? t.sign : 0;
    let targetY = FLOOR_Y + body.flat.hy;
    for (let guard = 0; guard < 40; guard++) {
        const onTable = Math.abs(body.x) + body.flat.hx <= TABLE_HALF_X + 1e-6
            && Math.abs(body.z) + body.flat.hz <= TABLE_HALF_Z + 1e-6;
        targetY = (onTable ? 0 : FLOOR_Y) + body.flat.hy;
        const clash = bodies.some(o => o !== body && o.state !== 'tipping'
            && Math.abs(o.y - targetY) < body.flat.hy + halfExtents(o).hy - 1e-9
            && Math.abs(o.x - body.x) < body.flat.hx + halfExtents(o).hx - 1e-9
            && Math.abs(o.z - body.z) < body.flat.hz + halfExtents(o).hz - 1e-9);
        if (!clash) break;
        body.x += dx * 0.02; body.z += dz * 0.02;   // m
    }
    body.y = targetY;                               // rest flat on table or floor [m]
    body.vx = body.vy = body.vz = 0;
    body.state = 'resting';
}

// Jolt: when a body tips, blocks resting directly on it get a small outward
// impulse so the failure propagates instead of freezing in place.
function joltDependents(body, bodies) {
    for (const o of bodies) {
        if (o === body || o.state !== 'falling') continue;
        if (Math.abs((o.y - halfExtents(o).hy) - (body.y + halfExtents(body).hy)) < 1e-4 && overlapRect(o, body)) {
            const len = Math.hypot(o.x, o.z) || 1;
            o.vx += 0.15 * o.x / len; o.vz += 0.15 * o.z / len;   // m/s
        }
    }
}

// ---- collision resolution --------------------------------------------------------
function resolvePair(a, b) {                       // positional + impulse; resting bodies are immovable
    if (a.state === 'resting' && b.state === 'resting') return;
    const ea = halfExtents(a), eb = halfExtents(b);
    const dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
    const ox = (ea.hx + eb.hx) - Math.abs(dx), oy = (ea.hy + eb.hy) - Math.abs(dy),
          oz = (ea.hz + eb.hz) - Math.abs(dz);
    if (ox <= 0 || oy <= 0 || oz <= 0) return;
    const ima = a.state === 'falling' ? 1 : 0, imb = b.state === 'falling' ? 1 : 0;   // inverse masses [-]
    const wa = ima / (ima + imb), wb = imb / (ima + imb);                             // correction shares [-]
    if (oy <= ox && oy <= oz) {                    // vertical contact
        const upper = dy > 0 ? a : b, lower = dy > 0 ? b : a;
        const wu = upper === a ? wa : wb, wl = upper === a ? wb : wa;
        if (upper.state === 'falling') upper.y += oy;   // lift the upper body only — never push the lower down
        else if (lower.state === 'falling') lower.y -= oy;
        const vn = upper.vy - lower.vy;
        if (vn < 0) {                              // approaching
            if (Math.abs(vn) > 1.0 && upper.state === 'falling') {
                const len = Math.hypot(upper.x, upper.z) || 1;   // impact jolt outward [m/s]
                upper.vx += 0.08 * upper.x / len; upper.vz += 0.08 * upper.z / len;
            }
            if (Math.abs(vn) < 0.15) {             // gentle contact: match velocities, no bounce
                const shared = (upper.vy * wu + lower.vy * wl) / (wu + wl);
                if (upper.state === 'falling') upper.vy = shared;
                if (lower.state === 'falling') lower.vy = shared;
            } else {                               // inelastic-ish impulse
                const j = -(1 + RESTITUTION) * vn / (wu + wl);
                if (upper.state === 'falling') upper.vy += j * wu;
                if (lower.state === 'falling') lower.vy -= j * wl;
            }
        }
        if (upper.state === 'falling') {           // friction drags tops along
            upper.vx += (lower.vx - upper.vx) * FRICTION;
            upper.vz += (lower.vz - upper.vz) * FRICTION;
        }
    } else if (ox <= oz) {                         // side contact in x
        const s = dx > 0 ? 1 : -1;
        a.x += s * ox * wa; b.x -= s * ox * wb;
        const vn = (a.vx - b.vx) * s;
        if (vn < 0) { const j = -(1 + RESTITUTION) * vn / (wa + wb); if (a.state === 'falling') a.vx += s * j * wa; if (b.state === 'falling') b.vx -= s * j * wb; }
    } else {                                       // side contact in z
        const s = dz > 0 ? 1 : -1;
        a.z += s * oz * wa; b.z -= s * oz * wb;
        const vn = (a.vz - b.vz) * s;
        if (vn < 0) { const j = -(1 + RESTITUTION) * vn / (wa + wb); if (a.state === 'falling') a.vz += s * j * wa; if (b.state === 'falling') b.vz -= s * j * wb; }
    }
}
const TABLE = { x: 0, y: -0.025, z: 0, hx: TABLE_HALF_X, hy: 0.025, hz: TABLE_HALF_Z };
function resolveStatic(body, h) {
    const e = halfExtents(body);
    let contact = false;
    // floor plane
    if (body.y - e.hy < FLOOR_Y) {
        body.y = FLOOR_Y + e.hy; contact = true;
        if (body.vy < 0) body.vy = Math.abs(body.vy) < 0.35 ? 0 : -body.vy * RESTITUTION;
    }
    // table box (static, infinite mass)
    const dx = body.x - TABLE.x, dy = body.y - TABLE.y, dz = body.z - TABLE.z;
    const ox = (e.hx + TABLE.hx) - Math.abs(dx), oy = (e.hy + TABLE.hy) - Math.abs(dy),
          oz = (e.hz + TABLE.hz) - Math.abs(dz);
    if (ox <= 0 || oy <= 0 || oz <= 0) return;
    if (oy <= ox && oy <= oz) {
        if (dy > 0) { body.y += oy; contact = true; if (body.vy < 0) body.vy = Math.abs(body.vy) < 0.35 ? 0 : -body.vy * RESTITUTION; }
        else body.y -= oy;
    } else if (ox <= oz) body.x += (dx > 0 ? 1 : -1) * ox;
    else body.z += (dz > 0 ? 1 : -1) * oz;
    if (contact) { const damp = Math.exp(-1.8 * h); body.vx *= damp; body.vz *= damp; }   // surface friction [1/s]
}

// ---- support / tip trigger --------------------------------------------------------
function belowPatches(body, bodies) {
    const bottom = body.y - halfExtents(body).hy;   // m
    const patches = [];
    for (const o of bodies) {
        if (o === body) continue;
        // a tipping body still carries load until it has rotated clear
        if (o.state === 'tipping' && o.tip.angle > 0.6) continue;
        if (Math.abs((o.y + halfExtents(o).hy) - bottom) >= 1e-4) continue;
        const r = overlapRect(body, o);
        if (r) patches.push({ ...r, area: (r.x1 - r.x0) * (r.z1 - r.z0) });
    }
    return patches;
}
function checkTipTrigger(body, bodies) {
    const e = halfExtents(body);
    if (Math.abs(body.y - e.hy) < 1e-4 && Math.abs(body.x) + e.hx <= TABLE_HALF_X + 1e-6
        && Math.abs(body.z) + e.hz <= TABLE_HALF_Z + 1e-6) return;   // fully on the table
    const patches = belowPatches(body, bodies);
    if (!patches.length) return;                     // airborne: gravity handles it
    const corners = [];
    for (const p of patches) corners.push([p.x0, p.z0], [p.x1, p.z0], [p.x1, p.z1], [p.x0, p.z1]);
    if (!pointInConvex(convexHull(corners), body.x, body.z)) {
        let area = 0, cx = 0, cz = 0;
        for (const p of patches) { cx += ((p.x0 + p.x1) / 2) * p.area; cz += ((p.z0 + p.z1) / 2) * p.area; area += p.area; }
        startTip(body, body.x - cx / area, body.z - cz / area);   // toward the unsupported side
    }
}

// ---- main step --------------------------------------------------------------------
export function stepWorld(world, dt) {
    if (world.done) return;
    const steps = Math.max(1, Math.ceil(dt / SUBSTEP));
    for (let s = 0; s < steps && !world.done; s++) substep(world, dt / steps);
}
function substep(world, h) {
    world.time += h;
    for (const b of world.bodies) {
        if (b.state === 'resting') continue;
        if (b.state === 'tipping') { stepTip(b, world.bodies, h); continue; }
        if (b.forceTip && !b.tip) { startTip(b, ...(b.tipDir ?? [1, 0])); joltDependents(b, world.bodies); b.forceTip = false; continue; }
        b.vy -= GRAVITY * h;
        const drag = Math.exp(-0.6 * h);                    // light-block air resistance [1/s]
        if (b.vy < -5) b.vy = -5 + (-5 - b.vy) * 0;         // terminal velocity clamp [m/s]
        b.vx *= drag; b.vz *= drag;
        b.x += b.vx * h; b.y += b.vy * h; b.z += b.vz * h;
    }
    for (let pass = 0; pass < 3; pass++) {
        const falling = world.bodies.filter(b => b.state === 'falling');
        for (const b of falling) resolveStatic(b, h);
        // resting bodies stay collidable as immovable obstacles
        const solids = world.bodies.filter(b => b.state === 'falling' || b.state === 'resting');
        for (let i = 0; i < solids.length; i++)
            for (let j = i + 1; j < solids.length; j++) resolvePair(solids[i], solids[j]);
    }
    // support validity: a sleeping body whose supporters tipped clear falls again
    for (const b of world.bodies) {
        if (b.state !== 'resting') continue;
        const e = halfExtents(b);
        const onTableOrFloor = Math.abs(b.y - e.hy) < 1e-4 || Math.abs(b.y - (FLOOR_Y + e.hy)) < 1e-4;
        if (!onTableOrFloor && belowPatches(b, world.bodies).length === 0) { b.state = 'falling'; b.vy = 0; }
    }
    for (const b of world.bodies) {
        if (b.state !== 'falling') continue;
        const wasTipping = b.state === 'tipping';
        checkTipTrigger(b, world.bodies);
        if (b.state === 'tipping' && !wasTipping) joltDependents(b, world.bodies);
        const supported = belowPatches(b, world.bodies).length > 0
            || Math.abs(b.y - halfExtents(b).hy) < 1e-4   // on the table top [m]
            || Math.abs(b.y - (FLOOR_Y + halfExtents(b).hy)) < 1e-4;   // on the floor
        if (supported) {                                    // surface friction + jitter kill
            const damp = Math.exp(-2 * h);                  // [1/s]
            b.vx *= damp; b.vz *= damp;
            // sustained contact: remove accumulated normal velocity so stacks settle
            // instead of oscillating positionally with growing |vy| (free-fall bodies
            // have no patches and keep accelerating normally)
            if (Math.abs(b.vy) < 1.0) b.vy = 0;
        }
        const speed = Math.hypot(b.vx, b.vy, b.vz);
        if (speed < SLEEP_SPEED && supported) { if (++b.still >= 12) { b.state = 'resting'; b.vx = b.vy = b.vz = 0; } }
        else b.still = 0;
    }
    if (world.time > MAX_TIME || world.bodies.every(b => b.state === 'resting')) {
        for (const b of world.bodies) if (b.state !== 'resting') { b.state = 'resting'; b.vx = b.vy = b.vz = 0; }
        world.done = true;
    }
}
