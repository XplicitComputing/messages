// app.js — UI wiring: orbit camera, CPU DDA picking, state changes, slice controls.
// The pick ray uses the SAME ndc/basis math as the fragment shader (renderer.js FRAG),
// so click targets and rendered surfaces cannot disagree — one convention, two consumers.
(function () {
"use strict";

const canvas = document.getElementById("view");
const statusEl = document.getElementById("status");
const diagEl = document.getElementById("diag");
const clockEl = document.getElementById("clock");
const bannerEl = document.getElementById("banner");
const sliceChk = document.getElementById("clipOn");
const sliceRange = document.getElementById("clipZ");
const sizeSel = document.getElementById("boardSize");
const flagBtn = document.getElementById("flagMode");
const revealBtn = document.getElementById("revealBoard");

// ---- URL config: ?n=8&m=12&seed=3&demo=1 --------------------------------------
const qs = new URLSearchParams(location.search);
let N = parseInt(qs.get("n") || "8", 10);               // cells per axis [-]
if (!(N >= 4 && N <= 24)) N = 8;
let M = parseInt(qs.get("m") || String(Math.max(6, Math.round(0.03 * N ** 3))), 10);
let seed = parseInt(qs.get("seed") || "1", 10);
const demoMode = qs.has("demo");

// ---- boot hardening: no silent blanks — every failure path reports itself -----
let fatal = null;
function showFatal(msg) {
    if (fatal) return;                                   // first error wins
    fatal = msg;
    statusEl.textContent = "BOOT ERROR: " + msg;
    if (diagEl) diagEl.textContent = "fatal: " + msg;
}
window.addEventListener("error", (e) => showFatal(e.message || "uncaught error"));

let R = null, glInfo = "no GL context";
try {
    R = MSRender.createRenderer(canvas);
    const gl = R.gl;
    glInfo = `${gl.getParameter(gl.RENDERER)} | ${gl.getParameter(gl.VERSION)}`;
} catch (err) { showFatal(err.message); }
canvas.addEventListener("webglcontextlost", (e) => {
    e.preventDefault(); showFatal("WebGL context lost");
});
if (!fatal && diagEl) diagEl.textContent = "GL: " + glInfo;

// ---- renderer + game instances --------------------------------------------------
let game = null;                                         // current Game (MS3D)
let readOnly = false;                                    // demo snapshots have no mine mask
let flagMode = false;                                    // left-click flags instead of reveals [-]
let moves = 0, t0 = null;                                // move counter [-], first-action timestamp [ms]

function newGame() {
    if (!R) return;                                      // boot failed: diagnostics already shown
    game = new MS3D.Game(N, M, seed++);                  // fresh board: all ids HIDDEN(0)
    readOnly = false; moves = 0; t0 = null;
    bannerEl.style.display = "none";
    revealBtn.disabled = true;
    R.uploadIds(game.ids, N);                            // id field -> R16UI texture
    sliceRange.max = String(N); sliceRange.value = String(N);   // full board until user slices
    view.clipOn = false; sliceChk.checked = false;
    updateStatus(); updateClock(true);
}

// ---- camera orbit state ----------------------------------------------------------
const view = { yaw: 0.65, pitch: 0.42, distK: 2.6, tanHalf: Math.tan(0.5 * (40 * Math.PI / 180)) };
let clipOn = false, clipZ = 0;                           // [m] slice half-space {p.z <= clipZ}

function camera() {                                      // target = board center [m]
    const L = game.L;
    return MSRender.orbitCamera(view.yaw, view.pitch, view.distK * L, [L / 2, L / 2, L / 2]);
}

// ---- pointer -> pick ray (mirrors shader ndc convention exactly) ------------------
const norm = (v) => { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0]/l, v[1]/l, v[2]/l]; };

function pickRay(mx, my) {                               // mx,my in CSS px from canvas top-left
    const W = canvas.clientWidth, H = canvas.clientHeight;   // [px]
    const ndcX = (2 * mx - W) / H, ndcY = (H - 2 * my) / H;  // y flipped to GL orientation [-]
    const cam = camera();
    const rd = norm([cam.fwd[0] + view.tanHalf * (cam.right[0] * ndcX + cam.up[0] * ndcY),
                     cam.fwd[1] + view.tanHalf * (cam.right[1] * ndcX + cam.up[1] * ndcY),
                     cam.fwd[2] + view.tanHalf * (cam.right[2] * ndcX + cam.up[2] * ndcY)]);
    return { ro: cam.ro, rd };
}

function pickCell(mx, my) {                              // CPU DDA — same semantics as the marcher
    const { ro, rd } = pickRay(mx, my);
    return game.pick(ro, rd);                            // cell index or -1 (void/miss passthrough)
}

// ---- status / clock -----------------------------------------------------------------
function stateName(id) {
    if (MS3D.isRevealed(id)) return `open k=${MS3D.countOf(id)}`;
    const names = { 0: "hidden" };
    names[MS3D.FLAGGED] = "flagged"; names[MS3D.MINE] = "mine"; names[MS3D.EXPLODED] = "crater";
    return names[id] || "?";
}
function finished() {                                    // terminal latch: win OR detonation [-]
    return game.over || (game.mines && game.won());
}
function updateStatus(hoverInfo) {
    const left = game.m ? game.m - game.flags : "-";
    statusEl.textContent = `mines left: ${left}  |  board ${N}^3, M=${game.m ?? "?"}  |  moves: ${moves}` +
                           (hoverInfo ? `  |  hover: ${hoverInfo}` : "") +
                           (readOnly ? "  |  DEMO snapshot (read-only)" : "");
}
function updateClock(reset) {                            // mm:ss since first action [-]
    if (reset || t0 === null) { clockEl.textContent = "--:--"; return; }
    const s = Math.floor((performance.now() - t0) / 1000);   // [s]
    clockEl.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
setInterval(() => { if (game && !readOnly && !finished()) updateClock(false); }, 500);

// ---- flag mode + slice stepping -------------------------------------------------------
function toggleFlagMode() {
    flagMode = !flagMode;
    flagBtn.textContent = `Flag mode: ${flagMode ? "ON" : "off"} (F)`;
    flagBtn.classList.toggle("active", flagMode);
}
function stepSlice(d) {                                  // PageUp/Down walk layers [-]
    let val = parseInt(sliceRange.value, 10) + d;        // layers kept from below
    sliceRange.value = String(Math.min(N, Math.max(0, val)));
    if (!clipOn) { clipOn = true; sliceChk.checked = true; view.clipOn = true; }   // walking implies slicing
    applyClip();
}

// ---- interaction ------------------------------------------------------------------------
let dragging = false, dragMoved = false, lastX = 0, lastY = 0;

canvas.addEventListener("pointerdown", (e) => {
    dragging = true; dragMoved = false; lastX = e.clientX; lastY = e.clientY;
    canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener("pointermove", (e) => {
    const rect = canvas.getBoundingClientRect();          // [px]
    if (dragging) {
        const dx = e.clientX - lastX, dy = e.clientY - lastY;
        if (Math.abs(dx) + Math.abs(dy) > 3) dragMoved = true;
        view.yaw -= dx * 0.008;                           // [rad] orbit rates
        view.pitch = Math.min(1.45, Math.max(-1.45, view.pitch + dy * 0.008));
        lastX = e.clientX; lastY = e.clientY;
    }
    if (readOnly || finished()) { R.setHover(null); return; }
    const c = pickCell(e.clientX - rect.left, e.clientY - rect.top);   // [-] cell index
    if (c >= 0) {
        const loc = MS3D.fold(c, N, N);                   // display location [-]
        R.setHover(loc);
        updateStatus(`(${loc[0]},${loc[1]},${loc[2]}) ${stateName(game.ids[c])}`);
    } else { R.setHover(null); updateStatus(); }
});
canvas.addEventListener("pointerup", (e) => {
    dragging = false;
    if (dragMoved || readOnly) return;                    // clicks only, not orbit drags
    if (finished()) return;                               // terminal states lock the board (win bug fix:
    const rect = canvas.getBoundingClientRect();         //  won() does not latch `over` in core parity)
    const c = pickCell(e.clientX - rect.left, e.clientY - rect.top);
    if (c < 0) return;
    const flagging = (e.button === 2) || e.shiftKey || flagMode;   // right-click / shift / F-mode
    try {
        if (flagging) {
            game.toggleFlag(c);                           // gauge F <= M enforced in core
        } else if (game.ids[c] === MS3D.HIDDEN) {         // classic rule: flagged cells are click-proof
            if (!game.mines || !game.mines[c]) {          // safe reveal (mines placed on first click)
                game.reveal(c);
                if (t0 === null) t0 = performance.now();  // timer starts at first action [ms]
                moves++;
                if (game.won()) {                         // classic flourish: mines get flagged on win
                    for (let i = 0; i < game.mines.length; i++)
                        if (game.mines[i] && game.ids[i] === MS3D.HIDDEN) game.setId(i, MS3D.FLAGGED);
                    R.uploadIds(game.ids, N);
                    showBanner("YOU WIN — board cleared", "#7fd08a");
                }
            } else {
                game.detonate(c);                         // mine hit: expose ordnance ids, one crater
                moves++;
                revealBtn.disabled = false;               // post-game inspection unlocked
                showBanner("DETONATION — board revealed? press “Reveal board”, R for new game", "#e07050");
            }
        }
    } catch (err) { statusEl.textContent = err.message; return; }
    if (!finished()) revealBtn.disabled = true; else revealBtn.disabled = false;
    R.uploadIds(game.ids, N);                             // id field -> texture (<1ms at demo scale)
    updateStatus();
});
canvas.addEventListener("contextmenu", (e) => e.preventDefault());
canvas.addEventListener("wheel", (e) => {                 // zoom: distance in board-edge units [-]
    e.preventDefault();
    view.distK = Math.min(8, Math.max(1.3, view.distK * (e.deltaY > 0 ? 1.1 : 0.9)));
}, { passive: false });

window.addEventListener("keydown", (e) => {
    if (e.key === "r" || e.key === "R") newGame();
    else if (e.key === "f" || e.key === "F") toggleFlagMode();
    else if (e.key === "PageUp") stepSlice(+1);           // walk slice layers [-]
    else if (e.key === "PageDown") stepSlice(-1);
});
document.getElementById("newGame").addEventListener("click", newGame);
flagBtn.addEventListener("click", toggleFlagMode);
sizeSel.addEventListener("change", () => {
    N = parseInt(sizeSel.value, 10); M = Math.max(6, Math.round(0.03 * N ** 3)); newGame();
});

// post-game inspection: open every safe hidden cell so mines read through the windows
revealBtn.addEventListener("click", () => {
    if (!game.over || readOnly) return;                   // only after a real game-over [-]
    for (let c = 0; c < N ** 3; c++)
        if (!game.mines[c] && game.ids[c] === MS3D.HIDDEN) game.reveal(c);
    R.uploadIds(game.ids, N);
    updateStatus("board revealed for inspection");
});

sliceChk.addEventListener("change", () => { clipOn = sliceChk.checked; view.clipOn = clipOn; applyClip(); });
sliceRange.addEventListener("input", () => { applyClip(); });
function applyClip() {                                    // keep { p.z <= val*h } [m]; INTERSECT=166 semantics
    const val = parseInt(sliceRange.value, 10);           // layers kept from below [-]
    clipZ = (clipOn ? val : N) * game.h;                  // val=N -> plane at board top: no clipping
    view.clipZ = clipZ;
}

function showBanner(text, color) {
    bannerEl.textContent = text; bannerEl.style.color = color; bannerEl.style.display = "block";
}

// ---- resize (devicePixelRatio capped at 2 for march cost) ----------------------------
function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);   // [-]
    canvas.width = Math.floor(canvas.clientWidth * dpr);      // px
    canvas.height = Math.floor(canvas.clientHeight * dpr);
}
window.addEventListener("resize", resize);

// ---- boot: demo snapshot (?demo=1) or fresh game ---------------------------------------
function frame() {
    if (!fatal && R && game) {                           // guarded loop: never throws silently
        resize();
        R.render(game, camera(), view);
    }
    requestAnimationFrame(frame);
}

// ?diag=1 probe: sample the center pixel ~1.5s in — distinguishes "shader ran but missed"
// (center px == background) from "context dead" (no diag text at all).
if (qs.has("diag")) setTimeout(() => {
    try {
        const gl = R.gl, px = new Uint8Array(4);
        gl.readPixels(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2),
                      1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
        if (diagEl) diagEl.textContent += ` | center px ${px[0]},${px[1]},${px[2]}`;
    } catch (e) { /* diagnostics are best-effort */ }
}, 1500);

if (demoMode) {
    fetch("../demo_snapshot.json")                        // Python-exported public bundle (ids only)
        .then((r) => r.json())
        .then((b) => {
            N = b.n[0]; sizeSel.value = String(N);
            game = new MS3D.Game(N, 0, 1);                // M unused in read-only mode
            game.loadBundle(b);                           // ids from the XCO-side export path
            readOnly = true; revealBtn.disabled = true;
            R.uploadIds(game.ids, N);
            sliceRange.max = String(N); sliceRange.value = String(N);
            updateStatus();
        })
        .catch(() => { statusEl.textContent = "demo fetch failed (serve over http) — starting fresh"; newGame(); });
} else {
    newGame();
}
requestAnimationFrame(frame);
})();
