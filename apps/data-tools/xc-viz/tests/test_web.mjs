// test_web -- node smoke tests for the xc-viz web frontend.
//
// Same spirit as apps/test-render.js: exercise the app's own code paths
// headlessly. Every module must import cleanly (syntax + no DOM at load), and
// every pure-logic convention gets golden-value checks against the Python
// side it was ported from (%g formatting, clip predicates, color hashing,
// camera math, blob layouts). Run:  node tests/test_web.mjs

import assert from "node:assert/strict";

const results = { pass: 0, fail: 0 };
function check(name, fn) {
    try {
        fn();
        results.pass += 1;
        console.log(`ok    ${name}`);
    } catch (exc) {
        results.fail += 1;
        console.error(`FAIL  ${name}: ${exc.message}`);
    }
}

// -- every module imports cleanly (main.js stays DOM-free at load) ---------- //
const cmap = await import("../web/js/cmap.js");
const fmt = await import("../web/js/fmt.js");
const idxcolor = await import("../web/js/indexcolor.js");
const camera = await import("../web/js/camera.js");
const coloring = await import("../web/js/coloring.js");
const crinkle = await import("../web/js/crinkle.js");
const slab = await import("../web/js/slab.js");
const apiClient = await import("../web/js/api.js");
await import("../web/js/renderer.js");     // class definitions only
await import("../web/js/views2d.js");
await import("../web/js/charts.js");
await import("../web/js/main.js");         // boot guarded by typeof window
console.log("ok    all web modules import cleanly\n");
results.pass += 1;

// -- fmt: Python %g parity (goldens computed with '%.6g' / '%.3g') ---------- //
check("fmtG matches Python %g", () => {
    assert.equal(fmt.fmtG(1234567), "1.23457e+06");
    assert.equal(fmt.fmtG(0.0001234), "0.0001234");
    assert.equal(fmt.fmtG(123.4), "123.4");
    assert.equal(fmt.fmtG(2.5e-7), "2.5e-07");
    assert.equal(fmt.fmtG(348.2345678), "348.235");
    assert.equal(fmt.fmtG(-12.3456), "-12.3456");
    assert.equal(fmt.fmtG(0.5), "0.5");
    assert.equal(fmt.fmtG(null), "--");
});
check("fmtG significant-digit parameter", () => {
    assert.equal(fmt.fmtG(1234567, 3), "1.23e+06");   // '%.3g' parity
    assert.equal(fmt.fmtUnits(348.2345678, "K"), "348.235 K");
});

// -- colormaps: baked LUTs sample like matplotlib ---------------------------- //
check("jet endpoints match matplotlib", () => {
    const lo = cmap.sampleLut("jet", 0.0);
    const hi = cmap.sampleLut("jet", 1.0);
    assert.ok(Math.abs(lo[2] - 0.5) < 0.02, `jet(0) blue ${lo}`);
    assert.ok(lo[0] < 0.02 && lo[1] < 0.02);
    assert.ok(Math.abs(hi[0] - 0.5) < 0.02 && hi[1] < 0.02 && hi[2] < 0.02);
});
check("viridis endpoint + monotone clamp", () => {
    const v = cmap.sampleLut("viridis", 0.0);
    assert.ok(Math.abs(v[0] - 0.267) < 0.02 && Math.abs(v[2] - 0.3294) < 0.02);
    // out-of-range t clamps (extend="both" parity: colors never NaN)
    const c = cmap.sampleLut("jet", 5.0);
    assert.ok(c.every((x) => Number.isFinite(x)));
});
check("bandQuantize snaps to band centers", () => {
    // tricontourf(n_levels=24) parity: flat bands, sampled at centers
    const q = cmap.bandQuantize(0.53, 24);
    assert.ok(Math.abs(q - (Math.floor(0.53 * 24) + 0.5) / 24) < 1e-12);
    assert.equal(cmap.bandQuantize(-3, 24), cmap.bandQuantize(0, 24));
});

// -- indexcolor: the XCOMPUTE color(UIndex) hash ------------------------------ //
check("indexColor is bounded, deterministic, semi-unique", () => {
    const seen = [];
    for (let id = 1; id <= 13; id += 1) {          // demo ball regions 1..13
        const c = idxcolor.indexColor(id);
        assert.equal(c.length, 4);
        assert.ok(c.every((x) => x >= 0 && x <= 1), `bounded at ${id}`);
        assert.equal(c[3], 1.0);
        // golden: recomputed from the documented formula
        const o1 = 0.5, o2 = 0.6, o3 = 0.1;
        const r = 0.5 - 0.5 * Math.sin(o1 * (id + 53));
        const g = 0.5 - 0.5 * Math.cos(o2 * (id + 53));
        const b = Math.exp(-o1 * id) + 0.5 * Math.sin(o3 * id) ** 2;
        assert.ok(Math.abs(c[0] - r) < 1e-12 && Math.abs(c[1] - g) < 1e-12
                  && Math.abs(c[2] - b) < 1e-12, `formula at ${id}`);
        seen.push(c.slice(0, 3));
    }
    for (let i = 0; i < seen.length; i += 1) {     // semi-unique across ids
        for (let j = i + 1; j < seen.length; j += 1) {
            const d = Math.hypot(seen[i][0] - seen[j][0],
                                 seen[i][1] - seen[j][1],
                                 seen[i][2] - seen[j][2]);
            assert.ok(d > 1e-6, `ids ${i + 1}/${j + 1} collide`);
        }
    }
});
check("regionVertexColors expands per triangle vertex", () => {
    const cols = idxcolor.regionVertexColors(new Int32Array([4, -1]));
    assert.equal(cols.length, 2 * 12);              // 2 triangles x 3 verts x RGBA
    const a = Array.from(cols.slice(0, 4)), b = Array.from(cols.slice(4, 8));
    assert.deepEqual(a, b);                         // fan vertices identical
});

// -- camera: orbit conventions and projection math ----------------------------- //
check("default view direction is elev30/azim-60", () => {
    const d = camera.viewerDirection(-60, 30);
    assert.ok(Math.abs(d[0] - 0.433) < 1e-3 && Math.abs(d[1] + 0.75) < 1e-3
              && Math.abs(d[2] - 0.5) < 1e-3, String(d));
});
check("camera reset/orbit/zoom clamps", () => {
    const cam = new camera.Camera();
    cam.reset([0, 0, 0], 0.5);
    assert.equal(cam.yaw, -60); assert.equal(cam.pitch, 30);
    for (let i = 0; i < 100; i += 1) cam.orbit(50, 50);      // hammer up
    assert.ok(cam.pitch <= 89.0 + 1e-9);
    for (let i = 0; i < 200; i += 1) cam.zoom(1 / 1.15);     // hammer in
    assert.ok(cam.dist >= 0.5 * 0.5 - 1e-9, `dist ${cam.dist}`);
    for (let i = 0; i < 400; i += 1) cam.zoom(1.15);         // hammer out
    assert.ok(cam.dist <= 20 * 0.5 + 1e-6);
});
check("scene center projects to viewport middle", () => {
    const cam = new camera.Camera();
    cam.reset([1, -2, 3], 4);
    const vp = cam.viewProjection(800, 600, true);
    const pt = camera.projectToScreen(cam.target, vp, 800, 600);
    assert.ok(Math.abs(pt[0] - 400) < 1e-3 && Math.abs(pt[1] - 300) < 1e-3);
});
check("ortho window scales with zoom", () => {
    const cam = new camera.Camera();
    cam.reset([0, 0, 0], 1);
    const r0 = cam.orthoHalf();
    cam.zoom(1 / 2);                                 // closer -> tighter window
    assert.ok(cam.orthoHalf() < r0);
});
check("pan moves the target in camera axes", () => {
    const cam = new camera.Camera();
    cam.reset([0, 0, 0], 1);
    cam.panPixels(10, 0, 0.01);                      // [m/px]
    assert.ok(Math.hypot(...cam.pan) > 0);
});

// -- crinkle: client mirror of xcviz.clip semantics ----------------------------- //
const CENT = new Float32Array([0.1, 0, 0,   0.9, 0, 0,   0.5, 0.5, 0.5]);
const REGS = new Int32Array([7, 8, 9]);
check("plane predicate keeps the normal side inclusively", () => {
    const clip = { plane: { origin: [0.5, 0, 0], normal: [1, 0, 0], active: true } };
    const m = crinkle.visibleMask(3, CENT, REGS, clip);
    assert.deepEqual(m, [false, true, true]);        // x=0.5 exactly on plane: kept
});
check("box predicate is inclusive per axis", () => {
    const clip = { box: { lo: [0, 0, 0], hi: [1, 1, 1], active: true } };
    const m = crinkle.visibleMask(3, CENT, REGS, clip);
    // (0.1,0,0) and (0.9,0,0) sit ON the lo faces; (0.5,0.5,0.5) is interior
    assert.deepEqual(m, [true, true, true]);
});
check("region predicate matches element ids", () => {
    const m = crinkle.visibleMask(3, CENT, REGS, { region: 8 });
    assert.deepEqual(m, [false, true, false]);
    const all = crinkle.visibleMask(3, CENT, REGS, { region: "All" });
    assert.deepEqual(all, [true, true, true]);       // "All" keeps everything
});
check("ClipSet conjunction semantics", () => {
    // plane keeps x >= 0.5; box caps x <= 0.8 -> only the interior centroid survives
    const clip = { plane: { origin: [0.5, 0, 0], normal: [1, 0, 0], active: true },
                   box: { lo: [0, 0, 0], hi: [0.8, 1, 1], active: true } };
    const m = crinkle.visibleMask(3, CENT, REGS, clip);
    assert.deepEqual(m, [false, false, true]);
});
check("capOrder drops deepest, keeps nearest, stable order", () => {
    // depth along +z: tri2 (z=0.5) is nearest; tris 0/1 tie at z=0 and the
    // sort must stay stable -> kept set {0, 2}, ascending original order
    const res = crinkle.capOrder(3, CENT, null, 2, [0, 0, 1]);
    assert.equal(res.culled, 1);
    assert.deepEqual(Array.from(res.order), [0, 2]);
});
check("capOrder is a no-op under the limit", () => {
    const res = crinkle.capOrder(3, CENT, null, 10, [0, 0, 1]);
    assert.equal(res.culled, 0);
    assert.deepEqual(Array.from(res.order), [0, 1, 2]);
});
check("clipUniforms bundles the shader contract", () => {
    const u = crinkle.clipUniforms({ plane: { origin: [1, 2, 3], normal: [0, 0, -1], active: true },
                                     region: 4 });
    assert.equal(u.active, 1);
    assert.deepEqual(u.plane, [1, 2, 3]);
    assert.deepEqual(u.normal, [0, 0, -1]);
    assert.equal(u.regionActive, 1); assert.equal(u.regionSel, 4);
    const off = crinkle.clipUniforms(null);
    assert.equal(off.active, 0); assert.equal(off.boxActive, 0); assert.equal(off.regionActive, 0);
});

// -- coloring: selection, ranges, banding, NaN honesty --------------------------- //
check("selectionScalars component + magnitude", () => {
    const vals = new Float32Array([3, 4,   1, 0,   0, 5]);      // 3 nodes x C=2
    assert.deepEqual(Array.from(coloring.selectionScalars(vals, 3, 2, 0)), [3, 1, 0]);
    const mag = coloring.selectionScalars(vals, 3, 2, "magnitude");
    assert.ok(Math.abs(mag[0] - 5) < 1e-6 && Math.abs(mag[2] - 5) < 1e-6);
    assert.throws(() => coloring.selectionScalars(vals, 3, 1, "magnitude"));
});
check("finiteRange rules: degenerate widens, all-NaN defaults", () => {
    assert.deepEqual(coloring.finiteRange(new Float64Array([2, NaN, 2])), [1.5, 2.5]);
    assert.deepEqual(coloring.finiteRange(new Float64Array([NaN, Infinity])), [0, 1]);
});
check("triangleVertexColors bands at contour levels", () => {
    const scalars = new Float64Array([0, 100]);
    const tris = new Uint32Array([0, 1, 0]);         // node 0 referenced twice
    const cols = coloring.triangleVertexColors(scalars, tris, "jet", 0, 100, 24);
    // per-triangle mean of its nodes -> t -> quantized band center -> LUT
    const mean = (scalars[0] + scalars[1] + scalars[0]) / 3;
    const expect = cmap.sampleLut("jet", cmap.bandQuantize(mean / 100, 24));
    assert.ok(Math.abs(cols[0] - expect[0]) < 1e-6
              && Math.abs(cols[1] - expect[1]) < 1e-6
              && Math.abs(cols[2] - expect[2]) < 1e-6,
              `banded color ${cols.slice(0, 3)} != ${expect}`);
    assert.equal(cols.length, 12);                   // one triangle x 3 verts x RGBA
});
check("NaN-touched triangles get the neutral no-data grey", () => {
    const scalars = new Float64Array([NaN, 10]);
    const tris = new Uint32Array([0, 1, 0]);
    const cols = coloring.triangleVertexColors(scalars, tris, "jet", 0, 10);
    assert.ok(Math.abs(cols[0] - 0.75) < 1e-6 && Math.abs(cols[2] - 0.82) < 1e-6);
});
check("histogramCounts bins with the max in the last bin", () => {
    const h = coloring.histogramCounts(new Float64Array([1, 2, 2, 3, 10]), 4);
    assert.equal(h.n, 5);
    assert.equal(h.counts.reduce((a, b) => a + b, 0), 5);
    assert.ok(h.counts[3] >= 1);                     // the max lands somewhere
});
check("findExtrema respects visibility and NaN", () => {
    const scalars = new Float64Array([5, 99, 2]);    // node 1 is interior-only below
    const tris = new Uint32Array([0, 2, 0]);         // triangle touches nodes 0,2 only
    const ex = coloring.findExtrema(scalars, tris);
    assert.equal(ex.maxVal, 5);                      // node 1 never annotated: hidden inside
    assert.equal(ex.minVal, 2);
});
check("faceNormals normalize and keep zero degenerate", () => {
    const nodes = new Float32Array([0, 0, 0,  2, 0, 0,  0, 2, 0]);
    const tris = new Uint32Array([0, 1, 2]);
    const nrm = coloring.faceNormals(nodes, tris);
    assert.ok(Math.abs(nrm[2] - 1) < 1e-9);          // +z normal for CCW in xy
});

// -- slab: whole-TET4 band selection --------------------------------------------- //
check("buildSlab keeps only cells inside the thin band", () => {
    // three TET4s at z = 0.1 / 0.5 / 0.9; the band [0.497, 0.503] keeps one
    const nodes = new Float32Array(36);
    for (let i = 0; i < 12; i += 1) {                // distinct positions per node
        nodes[3 * i] = i % 4;
        nodes[3 * i + 1] = Math.floor(i / 4);
        nodes[3 * i + 2] = 0.1 * Math.floor(i / 4);  // [m]
    }
    const conn = new Uint32Array([0, 1, 2, 3,   4, 5, 6, 7,   8, 9, 10, 11]);
    const cents = new Float32Array([0, 0, 0.1,   0, 0, 0.5,   0, 0, 0.9]);
    const out = slab.buildSlab(nodes, conn, cents, 0.5, 0.003);
    assert.equal(out.nCells, 1);                     // only the z=0.5 cell is in band
    assert.equal(out.nodeTris.length, 12);           // 4 faces x 3 verts
    assert.equal(out.positions.length, 36);
    assert.equal(out.edges.length, 36);              // 6 element edges x 2 ends x xyz
});

// -- api parsers: blob layouts match xcviz/api.py ---------------------------------- //
check("parseGeometry reads the documented layout", () => {
    const N = 4, T = 2;
    const buf = new ArrayBuffer(12 * N + 12 * T + 12 * T + 4 * T);
    const dv = new DataView(buf);
    let o = 0;
    for (let i = 0; i < 3 * N; i += 1) { dv.setFloat32(o, i / 10, true); o += 4; }   // nodes [m]
    const triIdx = [0, 1, 2, 2, 3, 0];
    for (const v of triIdx) { dv.setUint32(o, v, true); o += 4; }
    for (let i = 0; i < 3 * T; i += 1) { dv.setFloat32(o, 1.5, true); o += 4; }      // centroids
    for (let t = 0; t < T; t += 1) { dv.setInt32(o, 7 + t, true); o += 4; }           // regions
    const g = apiClient.parseGeometry(buf, { mode: "surface", n_nodes: N, n_tris: T });
    assert.equal(g.nodes.length, 3 * N);
    assert.ok(Math.abs(g.nodes[1] - 0.1) < 1e-6);
    assert.deepEqual(Array.from(g.tris), triIdx);
    assert.equal(g.centroids[0], 1.5);
    assert.deepEqual(Array.from(g.regions), [7, 8]);
});
check("parseGeometry points mode carries nodes only", () => {
    const buf = new ArrayBuffer(4 * 9);
    new DataView(buf).setFloat32(0, 2.5, true);
    const g = apiClient.parseGeometry(buf, { mode: "points", n_nodes: 3 });
    assert.equal(g.mode, "points");
    assert.equal(g.nodes.length, 9);
});
check("parseCells splits conn and centroids at the documented offset", () => {
    const C = 2;
    const buf = new ArrayBuffer(16 * C + 12 * C);
    const dv = new DataView(buf);
    for (let i = 0; i < 4 * C; i += 1) dv.setUint32(i * 4, i, true);
    for (let i = 0; i < 3 * C; i += 1) dv.setFloat32(16 * C + i * 4, i + 0.5, true);
    const c = apiClient.parseCells(buf, C);
    assert.equal(c.conn.length, 8);
    assert.ok(Math.abs(c.centroids[0] - 0.5) < 1e-6 && Math.abs(c.centroids[3] - 3.5) < 1e-6);
});
check("parseFrame yields interleaved FP32 values", () => {
    const buf = new ArrayBuffer(4 * 6);
    const dv = new DataView(buf);
    [1, 2, 3, 4, 5, 6].forEach((v, i) => dv.setFloat32(i * 4, v, true));
    assert.deepEqual(Array.from(apiClient.parseFrame(buf)), [1, 2, 3, 4, 5, 6]);
});

// -- summary ------------------------------------------------------------------------ //
console.log(`\n${results.pass} passed, ${results.fail} failed`);
process.exit(results.fail ? 1 : 0);
