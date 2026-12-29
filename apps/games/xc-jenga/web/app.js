// app.js — WebGL client: Three.js scene, drag-to-pull interaction, settle
// animation, placement ghost, CPU opponent. All game rules live in jenga.js;
// this file only renders state and animates transitions between states.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import * as J from './jenga.js';
import { createBridge } from './xcbridge.js';
import { createWorld, stepWorld } from './collapse.js';

const qs = new URLSearchParams(location.search);
let LAYERS = parseInt(qs.get('layers') || '18', 10);            // layers [-]
if (!(LAYERS >= 6 && LAYERS <= 24)) LAYERS = 18;
let MODE = qs.get('mode') || 'cpu';                             // solo | cpu | 2p
if (!['solo', 'cpu', '2p'].includes(MODE)) MODE = 'cpu';
let FRICTION = qs.get('friction') !== '0';                      // tribological shear coupling [-]
const GRAVITY = 9.81;                                           // m/s^2
const PULL_COMMIT = 0.55 * J.BLOCK_L;                           // m, release threshold

const canvas = document.getElementById('view');
const statusEl = document.getElementById('status');
const diagEl = document.getElementById('diag');
const bannerEl = document.getElementById('banner');
const xclogEl = document.getElementById('xclog');
const bridge = createBridge();

// ---- boot hardening: no silent blanks -----------------------------------------
let fatal = null;
function showFatal(msg) {
    if (fatal) return; fatal = msg;
    statusEl.textContent = 'BOOT ERROR: ' + msg;
}
window.addEventListener('error', e => showFatal(e.message || 'uncaught error'));
canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); showFatal('WebGL context lost'); });

let renderer, scene, camera, controls;
try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
} catch (err) { showFatal(err.message); }

function woodTexture() {                                        // procedural grain, no assets
    const c = document.createElement('canvas'); c.width = 256; c.height = 128;
    const g = c.getContext('2d');
    g.fillStyle = '#c99e63'; g.fillRect(0, 0, 256, 128);
    for (let i = 0; i < 34; i++) {                              // grain lines along x
        g.strokeStyle = i % 3 ? 'rgba(140,100,50,0.35)' : 'rgba(226,190,130,0.4)';
        g.lineWidth = 1 + Math.random() * 1.6;
        g.beginPath();
        const y0 = Math.random() * 128;
        for (let x = 0; x <= 256; x += 16) g.lineTo(x, y0 + Math.sin(x * 0.05 + i) * 2.5);
        g.stroke();
    }
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(4, 1);                                       // tile 4x along the length: finer grain
    return tex;
}

function initScene() {
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;

    scene = new THREE.Scene();
    scene.background = new THREE.Color(0x14181f);
    scene.fog = new THREE.Fog(0x14181f, 1.6, 3.2);              // m

    camera = new THREE.PerspectiveCamera(42, 1, 0.01, 10);     // fov deg, near/far [m]
    controls = new OrbitControls(camera, canvas);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 0.25;                                // m
    controls.maxDistance = 1.6;                                 // m
    controls.maxPolarAngle = Math.PI * 0.52;

    scene.add(new THREE.HemisphereLight(0xbfd4ff, 0x3a2c1e, 0.9));
    const sun = new THREE.DirectionalLight(0xfff2dd, 2.2);
    sun.position.set(0.35, 0.7, 0.25);                          // m
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    Object.assign(sun.shadow.camera, { left: -0.35, right: 0.35, top: 0.55, bottom: -0.1, near: 0.1, far: 2 });
    sun.shadow.bias = -0.0005;
    scene.add(sun);

    const floor = new THREE.Mesh(new THREE.CircleGeometry(1.6, 48),   // m radius
        new THREE.MeshStandardMaterial({ color: 0x23262e, roughness: 1 }));
    floor.rotation.x = -Math.PI / 2; floor.position.y = J.FLOOR_Y;
    floor.receiveShadow = true; scene.add(floor);

    const table = new THREE.Mesh(new THREE.BoxGeometry(2 * J.TABLE_HALF_X, 0.05, 2 * J.TABLE_HALF_Z),
        new THREE.MeshStandardMaterial({ color: 0x6b4a2f, roughness: 0.8 }));
    table.position.y = -0.025;                                  // top face at y = 0 [m]
    table.castShadow = table.receiveShadow = true; scene.add(table);

    blockGeo = new THREE.BoxGeometry(J.BLOCK_L, J.BLOCK_H, J.BLOCK_W);   // local X = long axis
    woodTex = woodTexture();
    ghost = new THREE.Mesh(blockGeo, new THREE.MeshStandardMaterial(
        { color: 0x8fd07a, transparent: true, opacity: 0.45, emissive: 0x2a5518 }));
    ghost.scale.setScalar(0.995);                               // hairline gap -> shadow line between blocks
    ghost.visible = false; scene.add(ghost);

    onResize(); addEventListener('resize', onResize);
    newGame(LAYERS, MODE);
    requestAnimationFrame(loop);
}

function onResize() {
    const w = canvas.clientWidth || innerWidth, h = canvas.clientHeight || innerHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h; camera.updateProjectionMatrix();
}

// ---- game state + meshes -------------------------------------------------------
let S = null;                                                   // core state (jenga.js)
let blockGeo, woodTex, ghost;
const meshes = new Map();                                       // id -> THREE.Mesh
let phase = 'play';                                             // play|dragging|settling|placing|cpu|over
let current = 0;                                                // player index [-]
let scores = [];                                                // pulls per player [-]
let gameGen = 0;                                                // invalidates stale async animations
const tweens = [], anims = [];                                  // frame-driven animation queues
let hoveredId = null, drag = null, ghostSlot = null;
let downPos = null;

function playerNames() { return MODE === 'cpu' ? ['You', 'CPU'] : MODE === '2p' ? ['Player 1', 'Player 2'] : ['You']; }

function makeMesh(b) {
    const mesh = new THREE.Mesh(blockGeo, new THREE.MeshStandardMaterial(
        { map: woodTex, roughness: 0.62 }));
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.scale.setScalar(0.995);                                // 0.5% smaller: shadow lines separate blocks
    mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(blockGeo),
        new THREE.LineBasicMaterial({ color: 0x7a5a30, transparent: true, opacity: 0.35 })));
    mesh.userData.id = b.id;
    syncMesh(b, mesh);
    scene.add(mesh); meshes.set(b.id, mesh);
    return mesh;
}
function syncMesh(b, mesh = meshes.get(b.id)) {
    if (!mesh) return;
    mesh.position.set(b.x, b.y, b.z);
    mesh.rotation.set(0, b.yaw * Math.PI / 180, 0);             // yaw deg -> rad
    mesh.visible = b.state !== 'held';
}
function rebuildMeshes() {
    for (const m of meshes.values()) scene.remove(m);
    meshes.clear();
    for (const b of S.blocks) makeMesh(b);
}

function newGame(layers, mode) {
    gameGen++; LAYERS = layers; MODE = mode;
    S = J.createTower(layers);
    current = 0; scores = playerNames().map(() => 0);
    phase = 'play'; drag = null; hoveredId = null;
    bannerEl.style.display = 'none';
    rebuildMeshes();
    const h = layers * J.BLOCK_H;                               // tower height [m]
    controls.target.set(0, h * 0.45, 0);
    camera.position.set(h * 1.05 + 0.28, h * 0.8 + 0.16, h * 1.05 + 0.28);
    controls.update();
    bridge.emit('game.new', { layers, mode });
    updateStatus(); renderXcLog();
}

function updateStatus(extra = '') {
    if (!S) return;
    const names = playerNames();
    const scoreStr = names.map((n, i) => `${n} ${scores[i]}`).join(' — ');
    let line = `turn: ${names[current]} · height: ${J.topLayerIndex(S) + 1} layers · pulls: ${scoreStr}`;
    if (S.held !== null && phase === 'placing') line += ' · place the block on top';
    if (phase === 'cpu') line += ' · CPU is playing…';
    if (extra) line += ' · ' + extra;
    statusEl.textContent = line;
}
function renderXcLog() {
    xclogEl.textContent = bridge.log.slice(-12).map(e => JSON.stringify(e)).join('\n');
}

// ---- animation helpers ---------------------------------------------------------
function addTween(dur, fn, done) { tweens.push({ t: 0, dur, fn, done }); }

// Gravity fall of one mesh from fromY to toY [m]; resolves on landing.
// Only called for core 'drop' events, whose swept path the core proved clear,
// so a straight vertical fall can never tunnel through another block.
function animateFall(mesh, fromY, toY) {
    return new Promise(resolve => {
        anims.push({ vy: 0, y: fromY, done: resolve, update(dt) {
            this.vy -= GRAVITY * dt;                            // m/s^2
            this.y += this.vy * dt;                             // m
            if (this.y <= toY) { mesh.position.y = toY; return true; }
            mesh.position.y = this.y;
            return false;
        } });
    });
}

// ---- collapse simulation (kinetics) ---------------------------------------------
// All tower blocks fall together under gravity with pairwise collision
// resolution (see web/collapse.js); this only mirrors world state to meshes.
function collapseSimulation(gen, tipEvent = null) {
    return new Promise(resolve => {
        const world = createWorld(S.blocks, tipEvent);
        phase = 'collapsing'; updateStatus('tower falling…');
        anims.push({ done: resolve, update(dt) {
            if (gen !== gameGen) return true;
            stepWorld(world, Math.min(dt, 0.05));
            for (const b of world.bodies) {
                const mesh = meshes.get(b.id); if (!mesh) continue;
                mesh.position.set(b.x, b.y, b.z);
                mesh.rotation.set(0, b.yaw * Math.PI / 180, 0);
                if (b.tip) {                                  // rotating about the tipping edge
                    if (b.tip.axis === 'z') mesh.rotation.z = -b.tip.sign * b.tip.angle;
                    else mesh.rotation.x = b.tip.sign * b.tip.angle;
                }
            }
            return world.done;
        } });
    });
}

async function playSettle(events, gen) {
    phase = 'settling'; updateStatus();
    for (const ev of events) {
        if (gen !== gameGen) return;                            // new game started mid-fall
        const mesh = meshes.get(ev.id);
        bridge.emit(ev.type === 'tip' ? 'settle.tip' : 'settle.drop', { id: ev.id, fromY: ev.fromY, toY: ev.toY });
        if (ev.type === 'tip') { await collapseSimulation(gen, ev); return; }
        await animateFall(mesh, ev.fromY, ev.toY);
    }
    renderXcLog();
}

async function commitPull(id, gen) {
    // Tribology: the extracted block drags its contacting neighbours with it.
    let shear = drag?.shear ?? null;
    if (FRICTION && !shear) {                                    // CPU path: no live drag
        const b0 = J.byId(S, id);
        if (b0) {
            const axisX = b0.yaw === 90 ? 0 : 1, axisZ = b0.yaw === 90 ? 1 : 0;
            const sign = Math.sign(axisX * b0.x + axisZ * b0.z) || 1;
            shear = new Map(J.shearCoupling(S, id,
                axisX * sign * J.BLOCK_L, axisZ * sign * J.BLOCK_L).map(s => [s.id, s]));
        }
    }
    if (FRICTION && shear?.size) {
        for (const [nid, s] of shear) {
            const nb = J.byId(S, nid);
            if (nb) { nb.x += s.dx; nb.z += s.dz; }
        }
        bridge.emit('block.shear', { pulled: id, neighbours: [...shear.keys()] });
    }
    revertShearPreview();
    const b = J.pullBlock(S, id);
    if (!b) return false;
    scores[current]++;
    meshes.get(id).visible = false;                             // in the player's hand
    bridge.emit('block.pull', { id, layer: b.layer, slot: b.slot, player: playerNames()[current] });
    const events = J.settle(S);
    await playSettle(events, gen);
    if (gen !== gameGen) return false;
    renderXcLog();
    if (S.over) { gameOver(); return true; }
    enterPlacing();
    return true;
}

function enterPlacing() {
    phase = 'placing';
    const p = J.nextPlacement(S);
    ghostSlot = p.slots[0].slot;
    positionGhost(p, ghostSlot);
    updateStatus('click a glowing slot (or press 1/2/3)');
}
function positionGhost(p, slot) {
    const spec = p.slots.find(s => s.slot === slot); if (!spec) return;
    ghost.position.set(spec.x, spec.y, spec.z);
    ghost.rotation.set(0, p.yaw * Math.PI / 180, 0);
    ghost.visible = true;
}

async function placeAt(slot, gen) {
    const b = J.placeBlock(S, slot);
    if (!b) return false;
    ghost.visible = false; phase = 'settling';
    bridge.emit('block.place', { id: b.id, layer: b.layer, slot: b.slot });
    const mesh = meshes.get(b.id);
    syncMesh(b, mesh); mesh.position.y += 0.09;                 // drop-in from above [m]
    await animateFall(mesh, mesh.position.y, b.y);
    if (gen !== gameGen) return true;
    renderXcLog();
    endTurn(gen);
    return true;
}

// Advance to the next player. In cpu mode, landing on index 1 hands the turn
// to the CPU; its placeAt() calls endTurn again, which returns play to index 0.
function endTurn(gen) {
    current = (current + 1) % playerNames().length;
    if (MODE === 'cpu' && current === 1) { runCpuTurn(gen); return; }
    phase = 'play'; updateStatus();
}

async function runCpuTurn(gen) {
    // `current` was already advanced to the CPU by endTurn, so pulls and scores
    // are attributed correctly. placeAt() -> endTurn hands back to the human.
    phase = 'cpu'; updateStatus();
    await new Promise(r => setTimeout(r, 600));                 // let the human watch
    if (gen !== gameGen || S.over) return;
    const id = J.chooseCpuBlock(S);
    if (id === null) { current = 0; phase = 'play'; updateStatus(); return; }
    const b = J.byId(S, id), mesh = meshes.get(id);
    const axis = b.yaw === 90 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(1, 0, 0);
    const sign = Math.sign(axis.x * b.x + axis.z * b.z) || 1;   // pull outward
    const base = mesh.position.clone();
    addTween(0.45, k => {                                       // slide out [m]
        const e = k * k * (3 - 2 * k);
        mesh.position.copy(base).addScaledVector(axis, sign * e * J.BLOCK_L * 0.85);
    });
    await new Promise(r => setTimeout(r, 480));
    if (gen !== gameGen) return;
    const ok = await commitPull(id, gen);                       // settle + enterPlacing
    if (!ok || gen !== gameGen || S.over) {
        if (gen === gameGen && !S.over) { current = 0; phase = 'play'; updateStatus(); }
        return;
    }
    const slot = J.nextPlacement(S).slots[0].slot;              // CPU takes first free slot
    await placeAt(slot, gen);                                   // endTurn inside returns play to the human
}

function gameOver() {
    phase = 'over'; ghost.visible = false;
    const names = playerNames();
    let text;
    if (MODE === 'solo') text = `Tower down — you pulled ${scores[0]} blocks`;
    else { const winner = (current + 1) % names.length; text = `${names[winner]} wins — tower collapsed`; }
    bannerEl.textContent = text; bannerEl.style.display = 'block';
    bridge.emit('game.over', { winner: text, pulls: scores }); renderXcLog();
    updateStatus(text);
}

// ---- picking -------------------------------------------------------------------
const raycaster = new THREE.Raycaster();
const pointerNDC = new THREE.Vector2();
function pickBlock(mx, my) {
    pointerNDC.set((mx / canvas.clientWidth) * 2 - 1, -(my / canvas.clientHeight) * 2 + 1);
    raycaster.setFromCamera(pointerNDC, camera);
    const hits = raycaster.intersectObjects([...meshes.values()], false)
        .filter(h => meshes.get(h.object.userData.id)?.visible);
    return hits.length ? hits[0].object.userData.id : null;
}
function toPixels(v3) {                                         // world [m] -> CSS px
    const v = v3.clone().project(camera);
    return { x: (v.x * 0.5 + 0.5) * canvas.clientWidth, y: (-v.y * 0.5 + 0.5) * canvas.clientHeight };
}
function setEmissive(id, hex) {
    const m = meshes.get(id); if (m) m.material.emissive.setHex(hex);
}

// Live tribology preview: contacting neighbours are dragged along with the pull.
function applyShearPreview() {
    for (const [id] of drag.shear) {                             // revert previous frame's offsets first
        const m = meshes.get(id); if (!m) continue;
        const prev = drag.shear.get(id);
        m.position.x -= prev.dx; m.position.z -= prev.dz;
    }
    drag.shear.clear();
    if (!FRICTION || drag.offset === 0) return;
    for (const s of J.shearCoupling(S, drag.id,
            drag.axis.x * drag.sign * drag.offset, drag.axis.z * drag.sign * drag.offset)) {
        const m = meshes.get(s.id); if (!m) continue;
        m.position.x += s.dx; m.position.z += s.dz;
        drag.shear.set(s.id, s);
    }
}
function revertShearPreview() {
    for (const [id, s] of drag?.shear ?? []) {
        const m = meshes.get(id); if (!m) continue;
        m.position.x -= s.dx; m.position.z -= s.dz;
    }
}

canvas.addEventListener('pointerdown', e => {
    downPos = { x: e.clientX, y: e.clientY };
    if (!S || phase !== 'play') return;
    const id = pickBlock(e.clientX, e.clientY);
    if (id === null) return;
    const b = J.byId(S, id);
    if (!J.isPullable(S, b)) {
        setEmissive(id, 0x551111);                              // top layer: not pullable
        setTimeout(() => setEmissive(id, 0), 250);
        updateStatus('top layer is the building surface — pull from below it');
        return;
    }
    const axis = b.yaw === 90 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(1, 0, 0);
    const sign = Math.sign(axis.x * b.x + axis.z * b.z) || 1;   // pull outward from centre
    const p0 = toPixels(new THREE.Vector3(b.x, b.y, b.z));
    const p1 = toPixels(new THREE.Vector3(b.x, b.y, b.z).addScaledVector(axis, sign * 0.05));
    const len = Math.hypot(p1.x - p0.x, p1.y - p0.y) || 1;
    drag = { id, axis, sign, base: meshes.get(id).position.clone(),
             startX: e.clientX, startY: e.clientY,
             screenAxis: { x: (p1.x - p0.x) / len, y: (p1.y - p0.y) / len }, offset: 0,
             shear: new Map() };                                 // id -> live neighbour drag [m]
    phase = 'dragging'; controls.enabled = false;
    setEmissive(id, 0x4a3510);
});

addEventListener('pointermove', e => {
    if (!S || !renderer) return;
    if (drag) {
        const dx = e.clientX - drag.startX, dy = e.clientY - drag.startY;
        drag.offset = Math.max(0, Math.min(J.BLOCK_L * 0.95,
            dx * drag.screenAxis.x + dy * drag.screenAxis.y));   // m along the long axis
        meshes.get(drag.id).position.copy(drag.base)
            .addScaledVector(drag.axis, drag.sign * drag.offset);
        applyShearPreview();                                     // friction drags neighbours too
        return;
    }
    if (phase === 'placing') {                                  // ghost follows the pointer
        const p = J.nextPlacement(S);
        const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -p.slots[0].y);
        pointerNDC.set((e.clientX / canvas.clientWidth) * 2 - 1, -(e.clientY / canvas.clientHeight) * 2 + 1);
        raycaster.setFromCamera(pointerNDC, camera);
        const hit = new THREE.Vector3();
        if (raycaster.ray.intersectPlane(plane, hit)) {
            let best = null, bestD = 0.06;                      // m snap radius
            for (const s of p.slots) { const d = Math.hypot(hit.x - s.x, hit.z - s.z); if (d < bestD) { best = s.slot; bestD = d; } }
            if (best !== null && best !== ghostSlot) { ghostSlot = best; positionGhost(p, ghostSlot); }
        }
        return;
    }
    if (phase === 'play') {
        const id = pickBlock(e.clientX, e.clientY);
        if (id !== hoveredId) {
            if (hoveredId !== null) setEmissive(hoveredId, 0);
            hoveredId = id;
            if (id !== null && J.isPullable(S, J.byId(S, id))) setEmissive(id, 0x33270d);
        }
        if (id !== null) {
            const b = J.byId(S, id);
            updateStatus(`block ${id} · layer ${b.layer} slot ${b.slot} · support ${Math.round(J.supportFraction(S, b) * 100)}% · COM ${J.comInsideSupport(S, b) ? 'balanced' : 'OUTSIDE polygon'}`);
        } else updateStatus();
    }
});

addEventListener('pointerup', async e => {
    if (drag) {
        const d = drag; controls.enabled = true;
        setEmissive(d.id, 0);
        const gen = gameGen;
        if (d.offset >= PULL_COMMIT) { await commitPull(d.id, gen); }
        else {                                                  // spring back
            revertShearPreview();
            const mesh = meshes.get(d.id), from = mesh.position.clone();
            addTween(0.18, k => mesh.position.lerpVectors(from, d.base, k));
            phase = 'play'; updateStatus();
        }
        drag = null;
        return;
    }
    if (phase === 'placing' && downPos
        && Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y) < 6) {
        await placeAt(ghostSlot, gameGen);
    }
    downPos = null;
});

// ---- UI wiring ------------------------------------------------------------------
document.getElementById('newGame').addEventListener('click', () => newGame(LAYERS, MODE));
document.getElementById('layersSel').value = String(LAYERS);
document.getElementById('modeSel').value = MODE;
document.getElementById('layersSel').addEventListener('change', e => newGame(parseInt(e.target.value, 10), MODE));
document.getElementById('modeSel').addEventListener('change', e => newGame(LAYERS, e.target.value));
const frictionChk = document.getElementById('frictionChk');
frictionChk.checked = FRICTION;
frictionChk.addEventListener('change', () => { FRICTION = frictionChk.checked; });

document.getElementById('exportBtn').addEventListener('click', () => {
    const blob = new Blob([JSON.stringify(bridge.exportSnapshot(S), null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = 'jenga3d-snapshot.json'; a.click();
    URL.revokeObjectURL(a.href);
});
document.getElementById('importBtn').addEventListener('click', () => document.getElementById('importFile').click());
document.getElementById('importFile').addEventListener('change', async e => {
    try {
        const doc = JSON.parse(await e.target.files[0].text());
        S = bridge.importSnapshot(doc);
        gameGen++; rebuildMeshes(); bannerEl.style.display = 'none';
        if (S.held !== null) enterPlacing(); else phase = 'play';
        updateStatus('snapshot imported'); renderXcLog();
    } catch (err) { showFatal('import failed: ' + err.message); }
});

addEventListener('keydown', e => {
    if (e.key === 'r' || e.key === 'R') newGame(LAYERS, MODE);
    else if (phase === 'placing' && ['1', '2', '3'].includes(e.key)) placeAt(parseInt(e.key, 10) - 1, gameGen);
});

// ---- host API + debug handle -----------------------------------------------------
window.XCJenga = {
    getState: () => S,
    newGame: (layers, mode) => newGame(layers ?? LAYERS, mode ?? MODE),
    pull: id => J.pullBlock(S, id), place: slot => J.placeBlock(S, slot),
};
window.__jenga = { get state() { return S; }, get phase() { return phase; },
                   meshes: () => meshes.size, bridge };

// Boot last: initScene touches state declared above (TDZ-safe ordering).
if (!fatal) initScene();

// ---- render loop ------------------------------------------------------------------
const clock = new THREE.Clock();
let diagDone = false;
function loop() {
    requestAnimationFrame(loop);
    const dt = Math.min(clock.getDelta(), 0.05);                // s
    for (let i = tweens.length - 1; i >= 0; i--) {
        const tw = tweens[i]; tw.t += dt;
        tw.fn(Math.min(1, tw.t / tw.dur));
        if (tw.t >= tw.dur) { tweens.splice(i, 1); tw.done?.(); }
    }
    for (let i = anims.length - 1; i >= 0; i--) {
        if (anims[i].update(dt)) { const a = anims.splice(i, 1)[0]; a.done(); }
    }
    if (ghost.visible) ghost.material.opacity = 0.35 + 0.15 * Math.sin(performance.now() / 180);
    controls.update();
    renderer.render(scene, camera);
    if (!diagDone && !fatal) {
        diagDone = true;
        const gl = renderer.getContext();
        diagEl.textContent = `GL: ${gl.getParameter(gl.RENDERER)} | blocks: ${meshes.size} | mode: ${MODE}`;
    }
}
