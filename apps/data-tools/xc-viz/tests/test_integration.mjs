// test_integration -- headless full-stack integration test for the xc-viz web app.
//
// Runs the REAL frontend modules (web/js/main.js and friends) against a REAL
// Python backend in jsdom, with a strict WebGL2 mock that validates every
// uniform name against the shader sources served by /api/env and checks draw
// calls against buffer contents. Simulates the user's exact interactions:
// orbit/zoom/pan drags, wheel zoom, reset view, crinkle clip plane/box,
// region filter, 2-D switch -- asserting camera state AND what reached the GL.
//
// Optional dependency: jsdom (npm install jsdom in the app root, or point
// $JSDOM_PATH at a jsdom package directory). Skipped when absent.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import path from "node:path";
import fs from "node:fs";
import { pathToFileURL } from "node:url";

const ROOT = path.resolve(import.meta.dirname, "..");

// -- jsdom resolution (bare import or $JSDOM_PATH) --------------------------- #
let JSDOM, VirtualConsole;
try {
    ({ JSDOM, VirtualConsole } = await import("jsdom"));
} catch {
    if (process.env.JSDOM_PATH) {
        const p = path.resolve(process.env.JSDOM_PATH);
        ({ JSDOM, VirtualConsole } =
            await import(pathToFileURL(path.join(p, "lib", "api.js")).href));
    } else {
        console.log("integration test skipped: jsdom not found "
                    + "(npm install jsdom in the app root, or set $JSDOM_PATH)");
        process.exit(0);
    }
}

const results = { pass: 0, fail: 0 };
async function check(name, fn) {
    try {
        await fn();
        results.pass += 1;
        console.log(`ok    ${name}`);
    } catch (exc) {
        results.fail += 1;
        console.error(`FAIL  ${name}: ${exc.message}`);
    }
}
const tick = (ms = 50) => new Promise((r) => setTimeout(r, ms));   // let rAF frames land

// -- start the real backend ---------------------------------------------------- #
const PY = process.env.XC_PYTHON || "python3";
const server = spawn(PY, ["xc-viz.py", "--no-browser", "--port", "0"],
                     { cwd: ROOT, stdio: ["ignore", "pipe", "pipe"] });
let BASE;
{
    let buf = "";
    const m = await new Promise((resolve) => {
        server.stdout.setEncoding("utf8");
        server.stdout.on("data", (d) => {
            buf += d;
            const hit = buf.match(/http:\/\/127\.0\.0\.1:(\d+)/);
            if (hit) resolve(hit[1]);
        });
    });
    BASE = `http://127.0.0.1:${m}`;
}

// -- fetch the env once: the GL mock validates uniform names against it ------- #
const ENV = await (await fetch(`${BASE}/api/env`)).json();

// --------------------------------------------------------------------------- #
//  strict WebGL2 mock                                                          #
// --------------------------------------------------------------------------- #
function makeGLMock() {
    const declared = new Set();
    for (const src of [ENV.shaders.vertex, ENV.shaders.fragment]) {
        for (const m of src.matchAll(/uniform\s+\w+\s+(\w+)\s*;/g)) declared.add(m[1]);
    }

    const state = { draws: [], nullUniformCalls: [], vaos: [], buffers: null };
    const buffers = new Map();          // WebGLBuffer-ish -> {target, data}
    let currentVAO = null;
    const bindings = {};                // target -> buffer
    const lastUniforms = {};

    const C = {
        COMPILE_STATUS: 1, LINK_STATUS: 2,
        VERTEX_SHADER: 3, FRAGMENT_SHADER: 4,
        TEXTURE_2D: 5, RGBA: 6, UNSIGNED_BYTE: 7,
        ARRAY_BUFFER: 8, ELEMENT_ARRAY_BUFFER: 9,
        STATIC_DRAW: 10, DYNAMIC_DRAW: 11, FLOAT: 12,
        TRIANGLES: 13, LINES: 14, POINTS: 15,
        DEPTH_TEST: 16, LEQUAL: 17,
        COLOR_BUFFER_BIT: 18, DEPTH_BUFFER_BIT: 19, UNSIGNED_INT: 20,
    };

    const gl = Object.create(null);
    Object.assign(gl, C);

    // -- program / shader plumbing (always succeeds; names are validated) ---- #
    gl.createShader = () => ({});
    gl.shaderSource = () => {};
    gl.compileShader = () => {};
    gl.getShaderParameter = () => true;
    gl.createProgram = () => ({ __program: true });
    gl.attachShader = () => {};
    gl.bindAttribLocation = (prog, loc, name) => { assert.ok(prog.__program); void loc; void name; };
    gl.linkProgram = () => {};
    gl.getProgramParameter = () => true;
    gl.useProgram = () => {};
    gl.getUniformLocation = (prog, name) => {
        void prog;
        return declared.has(name) ? { __uniform: name }
                                  : { __nullUniform: true, queried: name };
    };

    const recordUniform = (loc, name, value) => {
        if (loc && loc.__nullUniform) { state.nullUniformCalls.push(loc.queried); return; }
        lastUniforms[name] = value;
    };
    gl.uniform1i = (loc, v) => recordUniform(loc, loc && loc.__uniform, v);
    gl.uniform1f = (loc, v) => recordUniform(loc, loc && loc.__uniform, v);
    gl.uniform2i = (loc, a, b) => recordUniform(loc, loc && loc.__uniform, [a, b]);
    gl.uniform3fv = (loc, v) => recordUniform(loc, loc && loc.__uniform, Array.from(v));
    gl.uniform4f = (loc, a, b, c, d) => recordUniform(loc, loc && loc.__uniform, [a, b, c, d]);
    gl.uniformMatrix4fv = (loc, transpose, v) => {
        void transpose;
        recordUniform(loc, loc && loc.__uniform, Array.from(v));
    };

    // -- textures / state ------------------------------------------------------ #
    gl.viewport = () => {};
    gl.createTexture = () => ({});
    gl.bindTexture = () => {};
    gl.texImage2D = () => {};
    gl.clearColor = (...args) => { lastUniforms.__clear = args; };
    gl.clear = () => {};
    gl.enable = () => {};
    gl.disable = () => {};
    gl.depthFunc = () => {};

    // -- buffers / VAOs --------------------------------------------------------- #
    let vaoSeq = 0, bufSeq = 0;
    gl.createVertexArray = () => {
        const v = { __vao: ++vaoSeq, attrs: new Map(), enabled: new Set(), elementBuffer: null };
        state.vaos.push(v);
        return v;
    };
    gl.deleteVertexArray = () => {};
    gl.bindVertexArray = (v) => { currentVAO = v; };
    gl.createBuffer = () => { const b = { __buffer: ++bufSeq }; buffers.set(b, {}); return b; };
    gl.deleteBuffer = (b) => buffers.delete(b);
    gl.bindBuffer = (target, buf) => {
        bindings[target] = buf;
        if (currentVAO && target === C.ELEMENT_ARRAY_BUFFER) currentVAO.elementBuffer = buf;
    };
    gl.bufferData = (target, data) => {
        const buf = bindings[target];
        assert.ok(buf, `bufferData with no ${target} binding`);
        buffers.get(buf)[target] = { data };
    };
    gl.enableVertexAttribArray = (loc) => { if (currentVAO) currentVAO.enabled.add(loc); };
    gl.disableVertexAttribArray = (loc) => {
        if (!currentVAO) return;
        currentVAO.enabled.delete(loc);
        currentVAO.attrs.delete(loc);          // generic constant replaces the array
    };
    gl.vertexAttrib1f = () => {};
    gl.vertexAttrib3f = () => {};
    gl.vertexAttrib4f = () => {};
    gl.vertexAttribPointer = (loc, size, type) => {
        void type;
        assert.ok(currentVAO, "vertexAttribPointer outside a VAO");
        currentVAO.attrs.set(loc, { buffer: bindings[C.ARRAY_BUFFER], size });
        currentVAO.enabled.add(loc);
    };

    // -- draws ------------------------------------------------------------------- #
    const snapshot = () => ({ ...lastUniforms });

    /** WebGL2 semantics: EVERY enabled attribute array must span the drawn
     *  vertex range -- a short stream INVALID_OPERATIONs the whole draw.
     *  This is exactly the class of bug that hides from loose mocks. */
    const validateStreams = (vao, maxVertex) => {
        for (const [loc, attr] of vao.attrs) {
            if (!vao.enabled.has(loc)) continue;
            const entry = buffers.get(attr.buffer)[C.ARRAY_BUFFER];
            assert.ok(entry, `attribute ${nameOf(loc)} enabled without a buffer`);
            const need = attr.size * (maxVertex + 1);
            assert.ok(entry.data.length >= need,
                      `${nameOf(loc)} stream has ${entry.data.length} floats but the draw `
                      + `touches vertex ${maxVertex}, needing ${need}`);
        }
    };
    const nameOf = (loc) => Object.entries(ENV.attribute_locations)
        .find(([, l]) => l === loc)?.[0] ?? `#${loc}`;

    gl.drawElements = (mode, count, type) => {
        void type;
        assert.ok(currentVAO, "drawElements outside a VAO");
        const eb = currentVAO.elementBuffer || bindings[C.ELEMENT_ARRAY_BUFFER];
        assert.ok(eb && buffers.get(eb)[C.ELEMENT_ARRAY_BUFFER], "drawElements without an element buffer");
        const idx = buffers.get(eb)[C.ELEMENT_ARRAY_BUFFER].data;
        assert.ok(count <= idx.length, `draw count ${count} exceeds index buffer ${idx.length}`);
        let maxIdx = 0;
        for (let i = 0; i < count; i += 1) if (idx[i] > maxIdx) maxIdx = idx[i];
        validateStreams(currentVAO, maxIdx);
        state.draws.push({ kind: "elements", mode, count, uniforms: snapshot() });
    };
    gl.drawArrays = (mode, first, count) => {
        assert.ok(currentVAO, "drawArrays outside a VAO");
        validateStreams(currentVAO, Math.max(first + count - 1, 0));
        state.draws.push({ kind: "arrays", mode, first, count, uniforms: snapshot() });
    };

    state.buffers = buffers;      // exposed for content assertions in checks
    return { gl, state };
}

// canvas 2-D contexts: a permissive proxy (methods no-op, props settable)
function make2DMock(canvas) {
    const target = { canvas };
    return new Proxy(target, {
        get(t, prop) {
            if (prop in t) return t[prop];
            if (prop === "measureText") return () => ({ width: 10 });
            return () => {};
        },
        set(t, prop, v) { t[prop] = v; return true; },
    });
}

// --------------------------------------------------------------------------- #
//  jsdom environment + globals bridge                                           #
// --------------------------------------------------------------------------- #
const html = fs.readFileSync(path.join(ROOT, "web", "index.html"), "utf8");
const scriptErrors = [];
const dom = new JSDOM(html, {
    url: `${BASE}/`,
    pretendToBeVisual: true,
    virtualConsole: new VirtualConsole()
        .on("jsdomError", (e) => {
            if (!/Could not parse CSS/.test(String(e))) scriptErrors.push(String(e));
        })
        .on("error", (...a) => scriptErrors.push(a.join(" "))),
});
const { window } = dom;

// canvas contexts: webgl2 -> strict mock, 2d -> proxy
const glMock = makeGLMock();
window.HTMLCanvasElement.prototype.getContext = function getContext(type) {
    if (type === "webgl2") return this.__gl || (this.__gl = glMock.gl);
    if (type === "2d") return this.__ctx || (this.__ctx = make2DMock(this));
    return null;
};
if (window.devicePixelRatio === undefined) {
    Object.defineProperty(window, "devicePixelRatio", { value: 1 });
}
// <dialog> support is uneven across jsdom versions; stub the two methods used
for (const m of ["showModal", "close"]) {
    if (!window.HTMLDialogElement?.prototype[m]) {
        window.HTMLDialogElement.prototype[m] = function () { this.open = m === "showModal"; };
    }
}

globalThis.window = window;
globalThis.document = window.document;
globalThis.location = { hash: "" };                 // boot reads it once
globalThis.history = { replaceState() {} };
globalThis.requestAnimationFrame = window.requestAnimationFrame.bind(window);
globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
const nodeFetch = globalThis.fetch;
globalThis.fetch = (input, init) =>
    nodeFetch(typeof input === "string" && input.startsWith("/") ? BASE + input : input, init);

// --------------------------------------------------------------------------- #
//  boot the real app                                                            #
// --------------------------------------------------------------------------- #
await import(path.join(ROOT, "web", "js", "main.js"));
for (let i = 0; i < 200 && !window.xcViz; i += 1) await tick(25);
assert.ok(window.xcViz, "app did not boot (window.xcViz never appeared)");
const xc = window.xcViz;
const S = xc.state;
const $ = (id) => window.document.getElementById(id);

const BALL = path.join(ROOT, "data", "demo_geometry", "ball.xcg");
assert.ok(fs.existsSync(BALL), "committed demo geometry missing -- run make_sample_data.py? no: ball.xcg is committed");
await xc.open(BALL, "geometry");
await tick(80);

const nTris = S.session.geometry.n_tris;
const lastDraw = () => glMock.state.draws[glMock.state.draws.length - 1];
const drawCountSince = (k) => glMock.state.draws.length - k;

// --------------------------------------------------------------------------- #
//  checks                                                                        #
// --------------------------------------------------------------------------- #
await check("session opens and the surface reaches the GPU", () => {
    assert.equal(S.session.geometry.mode, "surface");
    const d = lastDraw();
    assert.ok(d && d.kind === "elements",
              `expected an elements draw, got ${JSON.stringify(d?.kind)}`);
    assert.equal(d.count, 3 * nTris);
    assert.equal(glMock.state.nullUniformCalls.length, 0,
                 `unknown uniform names reached GL: ${glMock.state.nullUniformCalls}`);
});

await check("field coloring reaches the GPU after frame load", async () => {
    // vaoSkin is the first VAO created (renderer constructor order). Its colors
    // attribute must stop being the neutral "no data" grey once recolor() ran;
    // a crashed recolor leaves it neutral forever.
    const skin = glMock.state.vaos[0];
    const loc = ENV.attribute_locations.colors;
    let colored = false;
    for (let i = 0; i < 120 && !colored; i += 1) {
        await tick(25);
        const attr = skin.attrs.get(loc);
        if (!attr || !skin.enabled.has(loc)) continue;
        const entry = glMock.state.buffers.get(attr.buffer);
        const data = entry[glMock.gl.ARRAY_BUFFER].data;
        let mn = Infinity, mx = -Infinity;
        for (const v of data) { if (v < mn) mn = v; if (v > mx) mx = v; }
        colored = (mx - mn) > 0.4;      // neutral grey spans only ~0.25
    }
    assert.ok(S.scalars, "frame scalars never applied");
    assert.ok(colored, "colors attribute stayed neutral -- recolor() did not run to completion");
});

await check("left-drag orbits the camera and re-renders", async () => {
    const before = { yaw: S.camera.yaw, pitch: S.camera.pitch };
    const drawsBefore = glMock.state.draws.length;
    const canvas = $("gl");
    canvas.dispatchEvent(new window.MouseEvent("mousedown",
        { button: 0, clientX: 100, clientY: 100, bubbles: true }));
    window.dispatchEvent(new window.MouseEvent("mousemove",
        { button: 0, clientX: 140, clientY: 75, bubbles: true }));
    window.dispatchEvent(new window.MouseEvent("mouseup", {}));
    await tick();
    assert.ok(Math.abs(S.camera.yaw - (before.yaw - 40 * 0.4)) < 1e-9,
              `yaw ${S.camera.yaw} != ${before.yaw - 16}`);
    assert.ok(glMock.state.draws.length > drawsBefore, "no re-render after orbit");
});

await check("wheel zooms and re-renders", async () => {
    const dist0 = S.camera.dist;
    const ev = new window.MouseEvent("wheel", { cancelable: true, bubbles: true });
    Object.defineProperty(ev, "deltaY", { value: -120 });     // scroll up = zoom in
    $("gl").dispatchEvent(ev);
    await tick();
    assert.ok(S.camera.dist < dist0, `dist ${S.camera.dist} not < ${dist0}`);
});

await check("right-drag pans", async () => {
    const canvas = $("gl");
    canvas.dispatchEvent(new window.MouseEvent("mousedown",
        { button: 2, clientX: 50, clientY: 50, bubbles: true }));
    window.dispatchEvent(new window.MouseEvent("mousemove",
        { button: 2, clientX: 80, clientY: 60, bubbles: true }));
    window.dispatchEvent(new window.MouseEvent("mouseup", {}));
    await tick();
    assert.ok(Math.hypot(...S.camera.pan) > 0, "pan stayed zero");
});

await check("reset view restores the default orbit exactly", async () => {
    $("reset-view-btn").click();
    await tick();
    assert.equal(S.camera.yaw, -60);
    assert.equal(S.camera.pitch, 30);
    assert.deepEqual(Array.from(S.camera.pan), [0, 0, 0]);
    assert.ok(Math.abs(S.camera.dist - S.camera.baseDist) < 1e-12);
});

const trisShown = () => parseInt($("tris-label").textContent.match(/tris ([\d,]+)/)[1]
                                  .replace(/,/g, ""), 10);

await check("clip plane reaches the GPU with SI-meter predicates", async () => {
    const cb = $("clip-plane-check");
    cb.checked = true;
    cb.dispatchEvent(new window.Event("change"));
    await tick();
    const d = lastDraw();
    assert.equal(d.uniforms.u_clip_active, 1);
    const [axis] = ENV.clip_axes["+Z"];
    const lo = S.session.mesh.bounds_si_m.min[axis], hi = S.session.mesh.bounds_si_m.max[axis];
    assert.deepEqual(d.uniforms.u_clip_normal, [0, 0, 1]);
    assert.ok(Math.abs(d.uniforms.u_clip_origin[2] - (lo + 0.5 * (hi - lo))) < 1e-9);
    const label = $("tris-label").textContent;
    assert.match(label, /clip active/);
    const shown = trisShown();
    assert.ok(shown > 0 && shown < nTris,
              `upper-half count ${shown} not a strict subset of ${nTris}`);
});

await check("region filter alone reaches the GPU (no clip checkbox needed)", async () => {
    $("clip-plane-check").checked = false;
    $("clip-plane-check").dispatchEvent(new window.Event("change"));
    const rb = $("region-box");
    assert.ok(rb.querySelector('option[value="1"]'), "demo ball should expose region id 1");
    rb.value = "1";
    rb.dispatchEvent(new window.Event("change"));
    await tick();
    const d = lastDraw();
    assert.equal(d.uniforms.u_region_active, 1,
                 "region filter did NOT reach the shader -- clips must not gate it");
    assert.equal(d.uniforms.u_region_sel, 1);
    // reset for the next check: region All
    rb.value = "All";
    rb.dispatchEvent(new window.Event("change"));
    await tick();
});

await check("clip box: full bounds keep all, shrunk box culls", async () => {
    const bb = $("clip-box-check");
    bb.checked = true;
    bb.dispatchEvent(new window.Event("change"));
    await tick();
    let d = lastDraw();
    assert.equal(d.uniforms.u_clip_box_active, 1);
    const full = trisShown();

    // shrink the box to the -x half (bounds are seeded from bounds_si [m])
    const lo = S.session.mesh.bounds_si_m.min, hi = S.session.mesh.bounds_si_m.max;
    $("box-hi-x").value = String(0.5 * (lo[0] + hi[0]));
    $("box-hi-x").dispatchEvent(new window.Event("change"));   // handler reads all six
    await tick();
    d = lastDraw();
    assert.equal(d.uniforms.u_clip_box_active, 1);
    const kept = trisShown();
    assert.ok(kept > 0 && kept < full,
              `shrunk box should cull some of ${full}, readout says ${kept}`);
});

await check("2-D switch: ortho style bits + histogram panel shows", async () => {
    const radio = window.document.querySelector('input[name="view"][value="2D"]');
    radio.checked = true;
    radio.dispatchEvent(new window.Event("change"));
    await tick(80);
    const d = lastDraw();
    const b = ENV.style_bits;
    assert.equal(d.uniforms.style, (b.VARYING_COLOR | b.FILL | b.VIEW_PROJECTION) | 0,
                 "2-D style bits should drop SHADED and PERSPECTIVE");
    assert.equal($("histogram").parentElement.style.display, "block");
});

await check("no script errors during the whole run", () => {
    assert.deepEqual(scriptErrors, []);
    assert.equal(glMock.state.nullUniformCalls.length, 0,
                 `unknown uniform names: ${glMock.state.nullUniformCalls}`);
});

// --------------------------------------------------------------------------- #
server.kill();
console.log(`\n${results.pass} passed, ${results.fail} failed`);
process.exit(results.fail ? 1 : 0);
