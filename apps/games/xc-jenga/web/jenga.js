// jenga.js — pure Jenga logic core. No DOM, no Three: Node-testable and mirrored
// by ../jenga_core.py (parity gate in ../parity.py).
//
// Units: SI throughout — metres [m], block dimensions are the real Jenga set:
//   L = 0.150 m (long axis), W = 0.050 m, H = 0.025 m (layer thickness).
// World frame: origin at table-top centre, +Y up. Table top is y = 0 [m];
// the floor plane below it is FLOOR_Y. Block `y` is the CENTRE height [m].
//
// Physics model (contact-based quasi-static stability — not rigid-body dynamics):
//   * Blocks are axis-aligned boxes, yaw in {0, 90} deg only.
//   * Contacts: face-coincident patches between a block's bottom and the tops
//     of blocks below it. The support polygon is the convex hull of those
//     patches. Stability is a NET-MOMENT test: each block's load (own mass +
//     everything resting on it) is distributed down through contact patches in
//     proportion to area, landing at patch centroids; a block is stable iff
//     its effective load centroid projects inside its support polygon.
//     Bearing area alone never decides — a block on one middle patch is
//     moment-balanced and stays; a block whose resultant falls outside tips.
//   * An unstable block drops vertically ONLY onto a surface that is adequate
//     (moment-balanced at the landing height) with a clear swept path — no
//     tower block may intersect the fall column. Otherwise it tips off toward
//     the unsupported side and the game ends. No drop ever tunnels.

export const BLOCK_L = 0.150;          // m, long axis
export const BLOCK_W = 0.050;          // m, short axis
export const BLOCK_H = 0.025;          // m, layer thickness
export const SLOTS_PER_LAYER = 3;      // blocks per layer [-]
export const TABLE_HALF_X = 0.30;      // m, table half-extent in x
export const TABLE_HALF_Z = 0.20;      // m, table half-extent in z
export const FLOOR_Y = -0.75;          // m, floor plane below the table top
const EPS = 1e-6;                      // m, face-coincidence tolerance

export function layerYaw(layer) { return (layer % 2 === 0) ? 0 : 90; }   // deg

export function slotPosition(layer, slot) {                              // centre [m]
    const cross = (slot - 1) * BLOCK_W;                                  // m
    return layerYaw(layer) === 0 ? { x: 0, z: cross } : { x: cross, z: 0 };
}

export function footprint(b) {                                           // [m]
    return b.yaw === 90 ? { dx: BLOCK_W, dz: BLOCK_L } : { dx: BLOCK_L, dz: BLOCK_W };
}

function makeBlock(id, layer, slot) {
    const p = slotPosition(layer, slot);
    return { id, layer, slot, x: p.x, z: p.z, y: (layer + 0.5) * BLOCK_H, yaw: layerYaw(layer), state: 'tower' };
}

export function createTower(layers = 18) {
    const blocks = []; let id = 0;
    for (let layer = 0; layer < layers; layer++)
        for (let slot = 0; slot < SLOTS_PER_LAYER; slot++) blocks.push(makeBlock(id++, layer, slot));
    return { layers, blocks, held: null, over: false, collapse: false, moves: 0 };
}

export function byId(state, id) { return state.blocks.find(b => b.id === id) || null; }
export function towerBlocks(state) { return state.blocks.filter(b => b.state === 'tower'); }

export function topLayerIndex(state) {
    let m = -1;
    for (const b of state.blocks) if (b.state === 'tower' && b.layer > m) m = b.layer;
    return m;
}

// ---- contacts & centre-of-moments stability ------------------------------------
// A contact patch is the overlap rectangle between a block's footprint and a
// block whose top face coincides with its bottom face [m].
function overlapRect(a, b) {
    const fa = footprint(a), fb = footprint(b);
    const x0 = Math.max(a.x - fa.dx / 2, b.x - fb.dx / 2), x1 = Math.min(a.x + fa.dx / 2, b.x + fb.dx / 2);
    const z0 = Math.max(a.z - fa.dz / 2, b.z - fb.dz / 2), z1 = Math.min(a.z + fa.dz / 2, b.z + fb.dz / 2);
    return (x1 > x0 && z1 > z0) ? { x0, x1, z0, z1 } : null;
}
function overlapArea(a, b) {
    const r = overlapRect(a, b);
    return r ? (r.x1 - r.x0) * (r.z1 - r.z0) : 0;                        // m^2
}

export function contactPatches(state, b, centreY = b.y) {                // below-contacts at a height [m]
    const bottom = centreY - BLOCK_H / 2;                                // m
    const patches = [];
    for (const o of towerBlocks(state)) {
        if (o === b || Math.abs((o.y + BLOCK_H / 2) - bottom) >= EPS) continue;
        const r = overlapRect(b, o);
        if (r) patches.push({ other: o.id, ...r, area: (r.x1 - r.x0) * (r.z1 - r.z0) });   // m^2
    }
    return patches;
}

export function convexHull(points) {                                     // monotone chain, CCW [[x,z],...]
    const pts = [...new Map(points.map(p => [p[0] + ',' + p[1], p])).values()]
        .sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    if (pts.length < 3) return pts;
    const cross = (o, a, c) => (a[0] - o[0]) * (c[1] - o[1]) - (a[1] - o[1]) * (c[0] - o[0]);
    const lower = [], upper = [];
    for (const p of pts) { while (lower.length >= 2 && cross(lower.at(-2), lower.at(-1), p) <= 0) lower.pop(); lower.push(p); }
    for (let i = pts.length - 1; i >= 0; i--) { const p = pts[i]; while (upper.length >= 2 && cross(upper.at(-2), upper.at(-1), p) <= 0) upper.pop(); upper.push(p); }
    return lower.slice(0, -1).concat(upper.slice(0, -1));
}

export function pointInConvex(hull, px, pz) {                            // boundary counts as inside
    if (hull.length < 3) return false;
    let sign = 0;
    for (let i = 0; i < hull.length; i++) {
        const [x0, z0] = hull[i], [x1, z1] = hull[(i + 1) % hull.length];
        const c = (x1 - x0) * (pz - z0) - (z1 - z0) * (px - x0);         // cross(edge, p - vertex) [m^2]
        if (Math.abs(c) < 1e-12) continue;                               // on the edge line
        const s = Math.sign(c);
        if (sign === 0) sign = s; else if (s !== sign) return false;
    }
    return true;
}

export function supportPolygon(state, b, centreY = b.y) {                // convex hull of contact patches [[x,z],...]
    const corners = [];
    for (const p of contactPatches(state, b, centreY))
        corners.push([p.x0, p.z0], [p.x1, p.z0], [p.x1, p.z1], [p.x0, p.z1]);
    return convexHull(corners);
}

function onTable(b, centreY = b.y) {                                     // bottom face on the table top [m]
    const f = footprint(b);
    return Math.abs(centreY - BLOCK_H / 2) < EPS
        && Math.abs(b.x) + f.dx / 2 <= TABLE_HALF_X + EPS
        && Math.abs(b.z) + f.dz / 2 <= TABLE_HALF_Z + EPS;
}

// Centre of moments: for a uniform block the COM is its geometric centre.
// Moment balance <=> COM projection inside the support polygon.
export function comInsideSupport(state, b, centreY = b.y) {
    if (onTable(b, centreY)) return true;
    return pointInConvex(supportPolygon(state, b, centreY), b.x, b.z);
}

export function supportFraction(state, b, centreY = b.y) {               // [-]
    if (b.state !== 'tower') return 0;
    if (onTable(b, centreY)) return 1;                                   // resting on the table
    const f = footprint(b);
    let area = 0;
    for (const p of contactPatches(state, b, centreY)) area += p.area;   // m^2
    return Math.min(1, area / (f.dx * f.dz));
}

// Net-moment load distribution: each block's accumulated load (own mass +
// everything above it) flows down through below-contacts in proportion to
// patch area, landing at patch centroids. Returns Map id -> {m, mx, mz}
// first moments; effective COM of a block = (mx/m, mz/m).
export function loadCentroids(state) {
    const acc = new Map();
    for (const b of towerBlocks(state)) acc.set(b.id, { m: 1, mx: b.x, mz: b.z });   // own mass at COM
    const order = towerBlocks(state).slice().sort((a, b) => b.y - a.y);              // top first
    for (const o of order) {
        const patches = contactPatches(state, o);
        if (!patches.length) continue;
        const total = patches.reduce((s, p) => s + p.area, 0);                       // m^2
        const A = acc.get(o.id);
        for (const p of patches) {
            const share = p.area / total;
            const S = acc.get(p.other);
            S.m += A.m * share;
            S.mx += A.m * share * ((p.x0 + p.x1) / 2);                              // load lands at patch centroid [m]
            S.mz += A.m * share * ((p.z0 + p.z1) / 2);
        }
    }
    return acc;
}
export function effectiveCom(state, b, loads = null) {                   // resultant load centroid [m]
    const A = (loads ?? loadCentroids(state)).get(b.id);
    return A ? [A.mx / A.m, A.mz / A.m] : [b.x, b.z];
}

// Stable <=> the net-moment resultant (own mass + load from above) projects
// inside the support polygon. Bearing area alone never decides.
export function isStable(state, b, loads = null) {
    if (onTable(b)) return true;
    const hull = supportPolygon(state, b);
    if (hull.length < 3) return false;                                   // no contact polygon: nothing carries it
    const [ex, ez] = effectiveCom(state, b, loads);
    return pointInConvex(hull, ex, ez);
}
function isStableAt(state, b, centreY) {                                 // hypothetical height [m], geometric COM
    if (onTable(b, centreY)) return true;
    const hull = supportPolygon(state, b, centreY);
    return pointInConvex(hull, b.x, b.z);
}

// All face contacts of a block: below / above (vertical load path) and side
// (same-height neighbours sharing an edge segment). Side contacts are reported
// but do not carry vertical load in this model.
export function contactsOf(state, b) {
    const out = [];
    const fb = footprint(b);
    for (const o of towerBlocks(state)) {
        if (o === b) continue;
        const fo = footprint(o);
        if (Math.abs((o.y + BLOCK_H / 2) - (b.y - BLOCK_H / 2)) < EPS) {              // o below b
            const r = overlapRect(b, o);
            if (r) out.push({ other: o.id, kind: 'below', area: (r.x1 - r.x0) * (r.z1 - r.z0) });
        } else if (Math.abs((o.y - BLOCK_H / 2) - (b.y + BLOCK_H / 2)) < EPS) {       // o above b
            const r = overlapRect(b, o);
            if (r) out.push({ other: o.id, kind: 'above', area: (r.x1 - r.x0) * (r.z1 - r.z0) });
        } else if (Math.abs(o.y - b.y) < EPS) {                                       // same height: side touch
            const zOverlap = Math.min(b.z + fb.dz / 2, o.z + fo.dz / 2) - Math.max(b.z - fb.dz / 2, o.z - fo.dz / 2);
            const xOverlap = Math.min(b.x + fb.dx / 2, o.x + fo.dx / 2) - Math.max(b.x - fb.dx / 2, o.x - fo.dx / 2);
            if (Math.abs((b.x + fb.dx / 2) - (o.x - fo.dx / 2)) < EPS || Math.abs((o.x + fo.dx / 2) - (b.x - fb.dx / 2)) < EPS)
                out.push({ other: o.id, kind: 'side', area: Math.max(0, zOverlap) * BLOCK_H });   // m^2
            else if (Math.abs((b.z + fb.dz / 2) - (o.z - fo.dz / 2)) < EPS || Math.abs((o.z + fo.dz / 2) - (b.z - fb.dz / 2)) < EPS)
                out.push({ other: o.id, kind: 'side', area: Math.max(0, xOverlap) * BLOCK_H });
        }
    }
    return out;
}

// Pullable: in the tower and below the highest occupied layer — the top layer
// is the building surface, never pulled (standard Jenga rule).
export function isPullable(state, b) {
    return !!b && b.state === 'tower' && !state.over && b.layer < topLayerIndex(state);
}

export function nextPlacement(state) {
    const top = topLayerIndex(state);
    if (top < 0) return { layer: 0, yaw: 0, slots: [0, 1, 2].map(slot => ({ slot, ...slotPosition(0, slot), y: 0.5 * BLOCK_H })) };
    const occupied = new Set(towerBlocks(state).filter(b => b.layer === top).map(b => b.slot));
    if (occupied.size < SLOTS_PER_LAYER)
        return { layer: top, yaw: layerYaw(top),
                 slots: [0, 1, 2].filter(s => !occupied.has(s)).map(slot => ({ slot, ...slotPosition(top, slot), y: (top + 0.5) * BLOCK_H })) };
    const layer = top + 1;                                               // complete -> new layer
    return { layer, yaw: layerYaw(layer),
             slots: [0, 1, 2].map(slot => ({ slot, ...slotPosition(layer, slot), y: (layer + 0.5) * BLOCK_H })) };
}

export function pullBlock(state, id) {
    const b = byId(state, id);
    if (!isPullable(state, b)) return null;
    b.state = 'held'; state.held = b.id; state.moves++;
    return b;
}

// Swept-volume clearance: no tower block may intersect the vertical path from
// `bottom` down to `top` over b's footprint — otherwise a straight drop would tunnel.
function pathClear(state, b, top, bottom) {
    for (const o of towerBlocks(state)) {
        if (o === b) continue;
        const oTop = o.y + BLOCK_H / 2, oBottom = o.y - BLOCK_H / 2;     // m
        if (oBottom < bottom - EPS && oTop > top + EPS && overlapArea(b, o) > 0) return false;
    }
    return true;
}

// Highest surface strictly below that is adequate (bearing + moment at the
// landing height) with a clear fall column [m], or null if none qualifies.
function findLanding(state, b) {
    const bottom = b.y - BLOCK_H / 2;                                    // m
    const tops = new Set();
    for (const o of towerBlocks(state))
        if (o !== b && o.y + BLOCK_H / 2 < bottom - EPS && overlapArea(b, o) > 0)
            tops.add(o.y + BLOCK_H / 2);
    for (const top of [...tops].sort((a, c) => c - a)) {                 // highest first
        if (isStableAt(state, b, top + BLOCK_H / 2) && pathClear(state, b, top, bottom)) return top;
    }
    return null;
}

// Tip direction: unit [dx, dz] from the support centroid toward the COM —
// i.e. toward the unsupported side. No contact at all -> away from tower centre.
function fallDirection(state, b) {
    const patches = contactPatches(state, b);
    let d;
    if (patches.length) {
        let area = 0, cx = 0, cz = 0;                                    // support centroid [m]
        for (const p of patches) { cx += ((p.x0 + p.x1) / 2) * p.area; cz += ((p.z0 + p.z1) / 2) * p.area; area += p.area; }
        d = [b.x - cx / area, b.z - cz / area];
    } else {
        d = [b.x, b.z];
    }
    const len = Math.hypot(d[0], d[1]);
    return len < 1e-9 ? [1, 0] : [d[0] / len, d[1] / len];               // [-]
}

// Cascade: resolve the lowest unstable block until stable or collapsed.
// Events: {type:'drop', id, fromX,fromZ,fromY, toX,toZ,toY} (clear vertical fall)
//         {type:'tip',  id, ..., dirX,dirZ} (topples off toward the unsupported side).
export function settle(state) {
    const events = [];
    if (state.over) return events;
    let guard = state.blocks.length * 4 + 8;                             // termination bound [-]
    while (guard-- > 0) {
        const loads = loadCentroids(state);                              // net moments for this configuration
        const unstable = towerBlocks(state).filter(b => !isStable(state, b, loads)).sort((a, b) => a.y - b.y);
        if (!unstable.length) break;
        const b = unstable[0];
        const fromX = b.x, fromZ = b.z, fromY = b.y;                     // m
        const landTop = findLanding(state, b);                           // highest adequate, clear surface [m]
        if (landTop !== null) {
            b.y = landTop + BLOCK_H / 2;
            b.layer = Math.round(b.y / BLOCK_H - 0.5);                   // surfaces are k*H apart
            events.push({ type: 'drop', id: b.id, fromX, fromZ, fromY, toX: b.x, toZ: b.z, toY: b.y });
        } else {
            // No adequate landing with a clear path: tip off toward the unsupported side.
            const [dx, dz] = fallDirection(state, b);                    // [-]
            const f = footprint(b);
            const reach = Math.abs(dx) * f.dx / 2 + Math.abs(dz) * f.dz / 2 + 0.01;   // m past the edge
            b.x += dx * reach; b.z += dz * reach;
            b.y = FLOOR_Y + BLOCK_H / 2;
            b.state = 'down';
            state.collapse = true; state.over = true;
            events.push({ type: 'tip', id: b.id, fromX, fromZ, fromY, toX: b.x, toZ: b.z, toY: b.y, dirX: dx, dirZ: dz });
            break;                                                       // first topple ends the game
        }
    }
    return events;
}

export function placeBlock(state, slot) {
    if (state.held === null || state.over) return null;   // id 0 is a real block
    const p = nextPlacement(state);                            // layer/yaw live here, not per-slot
    const spec = p.slots.find(s => s.slot === slot);
    if (!spec) return null;
    const b = byId(state, state.held);
    Object.assign(b, { layer: p.layer, slot: spec.slot, x: spec.x, z: spec.z, y: spec.y, yaw: p.yaw, state: 'tower' });
    state.held = null;
    return b;
}

function clone(state) { return JSON.parse(JSON.stringify(state)); }

// Moment margin of one block: distance [m] from its COM projection to the
// nearest support-polygon edge. Larger = more moment headroom before tipping.
function momentMargin(state, b) {
    if (onTable(b)) return Infinity;                              // fully supported by the table
    const hull = supportPolygon(state, b);
    if (hull.length < 3) return -1;                               // no polygon: already unstable [-]
    let m = Infinity;
    for (let i = 0; i < hull.length; i++) {
        const [x0, z0] = hull[i], [x1, z1] = hull[(i + 1) % hull.length];
        const dx = x1 - x0, dz = z1 - z0;
        const t = Math.max(0, Math.min(1, ((b.x - x0) * dx + (b.z - z0) * dz) / (dx * dx + dz * dz)));
        m = Math.min(m, Math.hypot(b.x - (x0 + t * dx), b.z - (z0 + t * dz)));   // [m]
    }
    return m;
}
function weakestMargin(state) {                                   // tower's worst moment margin [m]
    let m = Infinity;
    for (const b of towerBlocks(state)) m = Math.min(m, momentMargin(state, b));
    return m === Infinity ? 1 : m;                                // all on table: arbitrary cap [-]
}

// CPU heuristic (deterministic): simulate every pullable block on a clone and
// pick the safest — no collapse, fewest events, then the largest weakest
// moment margin (keeps support balanced instead of gutting one side), then
// lowest layer, end slots before middle.
export function chooseCpuBlock(state) {
    let best = null;
    for (const b of towerBlocks(state)) {
        if (!isPullable(state, b)) continue;
        const sim = clone(state);
        pullBlock(sim, b.id);
        const events = settle(sim);
        const cand = { id: b.id, layer: b.layer, slot: b.slot, drops: events.length,
                       collapse: sim.collapse, margin: weakestMargin(sim) };
        if (!best || (cand.collapse !== best.collapse ? !cand.collapse
            : cand.drops !== best.drops ? cand.drops < best.drops
            : cand.margin !== best.margin ? cand.margin > best.margin
            : cand.layer !== best.layer ? cand.layer < best.layer
            : (cand.slot === 1) !== (best.slot === 1) ? cand.slot !== 1
            : cand.id < best.id)) best = cand;
    }
    return best ? best.id : null;
}

// ---- tribology: optional shear coupling when pulling ---------------------------
// Pulling a block drags contacting neighbours (above / below / side) along the
// pull direction by mu * contactWeight * |offset|, capped at SHEAR_MAX. Pure:
// returns proposed offsets [{id,dx,dz}]; the caller decides whether to apply.
export const MU_SHEAR = 0.25;      // effective static friction coefficient [-]
const SHEAR_MAX = 0.004;           // m, cap on neighbour drag displacement

export function shearCoupling(state, draggedId, offsetX, offsetZ) {
    const b = byId(state, draggedId);
    if (!b || (offsetX === 0 && offsetZ === 0)) return [];
    const len = Math.hypot(offsetX, offsetZ);                   // m
    const ux = offsetX / len, uz = offsetZ / len;               // pull direction [-]
    const fb = footprint(b);
    const out = [];
    for (const o of towerBlocks(state)) {
        if (o === b) continue;
        let weight = 0;                                         // contact share [-]
        const fo = footprint(o);
        const r = overlapRect(b, o);
        if (!r) continue;
        const area = (r.x1 - r.x0) * (r.z1 - r.z0);             // m^2
        const dy = Math.abs((o.y + BLOCK_H / 2) - (b.y - BLOCK_H / 2)) < EPS ? 'below'
                 : Math.abs((o.y - BLOCK_H / 2) - (b.y + BLOCK_H / 2)) < EPS ? 'above'
                 : Math.abs(o.y - b.y) < EPS ? 'side' : null;
        if (!dy) continue;                                      // not in contact
        weight = area / Math.min(fb.dx * fb.dz, fo.dx * fo.dz);
        const d = Math.min(SHEAR_MAX, MU_SHEAR * weight * len);  // m
        out.push({ id: o.id, dx: ux * d, dz: uz * d });
    }
    return out;
}

export function snapshot(state) { return JSON.parse(JSON.stringify(state)); }

export function restore(json) {
    if (!json || !Array.isArray(json.blocks) || typeof json.layers !== 'number') throw new Error('bad jenga snapshot');
    return JSON.parse(JSON.stringify(json));
}
