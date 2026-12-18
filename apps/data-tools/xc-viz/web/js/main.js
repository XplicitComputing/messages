// main -- xc-viz application shell: boot, state, UI wiring, render loop.
//
// Layout mirrors the desktop window one-for-one (toolbar / control pane /
// scene + view tools / iteration bar), and every convention it can inherit is
// inherited from the backend: theme tokens, style bits, GLSL, colormap list,
// clip axes, playback speeds, metric names all arrive via /api/env or the
// session summary -- nothing is re-declared here.

import { Api, parseGeometry, parseCells, parseFrame } from "./api.js";
import { GlRenderer } from "./renderer.js";
import { Camera, projectToScreen, viewerDirection } from "./camera.js";
import { selectionScalars, finiteRange, triangleVertexColors, nodeVertexColors,
         neutralVertexColors, findExtrema } from "./coloring.js";
import { clipUniforms, visibleMask, capOrder } from "./crinkle.js";
import { buildSlab } from "./slab.js";
import { regionVertexColors } from "./indexcolor.js";
import { sampleLut } from "./cmap.js";
import { fmtG, fmtUnits } from "./fmt.js";
import { drawHistogram, drawProjectionLabels } from "./views2d.js";
import { drawSeriesChart, seriesTableHtml, systemInfoHtml } from "./charts.js";

const $ = (id) => document.getElementById(id);

// frame cache bound: a session's whole series stays resident on the desktop;
// the browser evicts oldest-first past this many frames to stay polite
const FRAME_CACHE_MAX = 24;

const S = {
    env: null, renderer: null, camera: new Camera(),
    session: null,               // summary payload of the opened session
    geom: null,                  // parsed geometry blob (typed-array views)
    cells: null,                 // lazy TET4 slab data {conn, centroids} | "loading"
    slabData: null,              // built slab geometry for recoloring
    frames: new Map(),           // `${field}@${it}` -> Float32Array interleaved values
    rangesCache: new Map(),      // `${field}|${comp}` -> [lo, hi] (locked scale)
    field: null, component: "magnitude", iterIndex: 0,
    scalars: null, vmin: 0, vmax: 1, visibleCount: 0,
    visibleMaskArr: null, drawTriIds: null, culledByCap: 0, clipActiveShown: false,
    viewMode: "3D", plane: "XY", cmap: "jet", lockRange: true,
    regionFilter: "All", colorByRegion: false, cellSlice: false,
    clip: { plane: null, box: null },   // seeded per session from bounds_si [m]
    capOn: true, capLimit: 100_000,
    playing: false, playTimer: null, speedMs: 250,
    dark: true, fetchToken: 0, statsToken: 0,
    dirty: false, rafId: 0, openKind: "geometry", demos: [],
};

// --------------------------------------------------------------------------- //
//  boot                                                                        //
// --------------------------------------------------------------------------- //

async function boot() {
    S.env = await Api.env();
    applyTheme(S.dark);                       // tokens from xcviz.theme via env
    try {
        S.renderer = new GlRenderer($("gl"), S.env);
    } catch (exc) {
        _sceneNotice(`WebGL2 is required: ${exc.message}`);
        return;
    }
    wireToolbar();
    wireControls();
    wireSceneInput();
    wireIterationBar();
    wireDialogs();
    new ResizeObserver(() => requestRender()).observe($("stack"));

    loadDemos();                              // fills the open dialog's demo list

    const m = location.hash.match(/#s=([0-9a-f]{12})/);   // reload resilience + CLI pre-open
    if (m) {
        try { await loadSummary(await Api.session(m[1])); }
        catch (exc) { setStatus(`could not restore session: ${exc.message}`); }
    } else {
        setStatus("Open a system (*.xcs) or geometry (*.xcg) file to begin.");
    }
}

/** Theme tokens -> CSS custom properties; the palette lives in xcviz.theme. */
function applyTheme(dark) {
    S.dark = dark;
    const p = { ...S.env.theme[dark ? "dark" : "light"], marker: S.env.theme.marker };
    for (const [k, v] of Object.entries(p)) {
        document.documentElement.style.setProperty(`--${k}`, v);
    }
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    if (S.renderer) {
        S.renderer.clearColor = (dark ? S.env.theme.clear_dark
                                      : S.env.theme.clear_light).slice();
    }
}

function pal() {
    return { ...S.env.theme[S.dark ? "dark" : "light"], marker: S.env.theme.marker };
}

// --------------------------------------------------------------------------- //
//  session lifecycle                                                            //
// --------------------------------------------------------------------------- //

async function openPath(path, kind) {
    try {
        const summary = await Api.open(path, kind);
        await loadSummary(summary);
        if ($("open-dialog").open) $("open-dialog").close();
    } catch (exc) {
        $("open-error").textContent = exc.message;
        setStatus(`could not open ${path}: ${exc.message}`);
        throw exc;                                   // callers may want to know
    }
}

async function loadSummary(summary) {
    S.session = summary;
    S.frames.clear(); S.rangesCache.clear();
    S.cells = null; S.slabData = null;
    history.replaceState(null, "", `#s=${summary.id}`);

    // geometry blob -> GPU (one upload per session; clips never re-upload)
    if (summary.geometry.error) {
        _sceneNotice(`no display surface: ${summary.geometry.error}`);
        S.renderer.reset();               // a stale mesh must never linger
        S.geom = null;
    } else {
        const buf = await Api.geometryBlob(summary.id);
        S.geom = parseGeometry(buf, summary.geometry);
        S.renderer.setGeometry(S.geom);
        _sceneNotice(null);
    }

    // camera framing from the SI bounds (global physical quantities stay SI)
    if (summary.mesh) {
        const lo = summary.mesh.bounds_si_m.min, hi = summary.mesh.bounds_si_m.max;   // [m]
        seedCamera(lo, hi);
        seedClipControls(lo, hi);             // [m] bounds seed the box + plane slider
    }

    populateSelectors();
    setIterIndex(0);
    updateStatusLine();
    syncModeWidgets();
    selectFirstField();
    requestRender();
}

function seedCamera(lo, hi) {                       // [m]
    const center = [0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1]), 0.5 * (lo[2] + hi[2])];
    const half = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) / 2 || 1;
    S.camera.reset(center, half);
    if (S.viewMode === "2D") applyPlaneView();
}

function selectFirstField() {
    const names = Object.keys(S.session.fields || {});
    if (!names.length) { S.field = null; updateStatsPanel(null); recolor().then(requestRender); return; }
    S.field = names[0];
    $("field-list").value = S.field;
    onFieldSelected();
}

function populateSelectors() {
    // field list
    const fl = $("field-list");
    fl.innerHTML = "";
    for (const name of Object.keys(S.session.fields || {})) {
        const opt = document.createElement("option");
        opt.value = name; opt.textContent = name;
        fl.appendChild(opt);
    }
    // region filter: "All" + every element id present on the mesh
    const rb = $("region-box");
    rb.innerHTML = "";
    for (const rid of ["All", ...(S.session.region_ids || [])]) {
        const opt = document.createElement("option");
        opt.value = String(rid); opt.textContent = String(rid);
        rb.appendChild(opt);
    }
    S.regionFilter = "All"; rb.value = "All";
    // iteration slider over the discovered series root
    const n = (S.session.iterations || []).length;
    $("iter-slider").min = 0;
    $("iter-slider").max = Math.max(n - 1, 1);
    $("iter-slider").disabled = !n;
}

function updateStatusLine() {
    const s = S.session;
    if (!s) return;
    const mesh = s.mesh || {};
    let text = `${s.source} | mode=${s.mode} | ` +
        `mesh '${mesh.name}': ${mesh.nodes ?? 0} nodes, ${mesh.cells ?? 0} cells, ` +
        `${mesh.explicit_faces ?? 0} faces | length units: ${mesh.length_units_source} | ` +
        `iterations: ${(s.iterations || []).length}`;
    for (const note of s.notes || []) {
        if (note.level === "warn") text += `  |  warn: ${note.text}`;
    }
    setStatus(text);
}

function setStatus(text) { $("status-text").textContent = text; }

// --------------------------------------------------------------------------- //
//  selection state + frame pipeline                                             #
// --------------------------------------------------------------------------- //

function currentIteration() {
    const its = S.session ? (S.session.iterations || []) : [];
    return its.length ? its[Math.min(S.iterIndex, its.length - 1)] : null;
}

function onFieldSelected() {
    S.field = $("field-list").value || null;
    // component choices: magnitude only for vector fields (desktop rule)
    const meta = S.session && S.field ? S.session.fields[S.field] : null;
    const nComp = meta ? meta.components : 1;
    const box = $("component-box");
    box.innerHTML = "";
    const choices = (nComp > 1 ? ["magnitude"] : [])
        .concat(Array.from({ length: Math.max(nComp, 1) }, (_, i) => String(i)));
    for (const c of choices) {
        const opt = document.createElement("option");
        opt.value = c; opt.textContent = c;
        box.appendChild(opt);
    }
    S.component = choices[0];
    box.value = S.component;
    loadCurrentFrame();
}

function setIterIndex(i) {
    const n = (S.session && S.session.iterations || []).length;
    S.iterIndex = Math.max(0, Math.min(i, Math.max(n - 1, 0)));
    $("iter-slider").value = String(S.iterIndex);
    const it = currentIteration();
    $("iter-label").textContent = it === null ? "iteration: --" : `iteration: ${it}`;
}

/** Fetch (or reuse) the current frame, then recolor + refresh readouts.
 *  A token guards against out-of-order responses while seeking quickly. */
async function loadCurrentFrame() {
    const token = ++S.fetchToken;
    S.scalars = null;
    updateStatsPanel(null);
    if (!S.session || !S.field) { recolor().then(requestRender); return; }
    const it = currentIteration();
    if (it === null) { recolor().then(requestRender); return; }

    const key = `${S.field}@${it}`;
    let values = S.frames.get(key);
    try {
        if (!values) {
            values = parseFrame(await Api.frame(S.session.id, S.field, it));
            S.frames.set(key, values);
            while (S.frames.size > FRAME_CACHE_MAX) {
                S.frames.delete(S.frames.keys().next().value);   // evict oldest
            }
        }
        if (token !== S.fetchToken) return;         // a newer seek won
        applyFrame(values);
        loadStats(it, token);                       // server-side summarize() is the source
    } catch (exc) {
        if (token === S.fetchToken) setStatus(`frame error: ${exc.message}`);
    }
}

function applyFrame(values) {
    const meta = S.session.fields[S.field];
    const nComp = meta ? meta.components : 1;
    try {
        S.scalars = selectionScalars(values, values.length / nComp, nComp, S.component);
    } catch (exc) {
        setStatus(exc.message);
        S.scalars = null;
    }
    recolor().then(requestRender);
}

/** Locked color range across iterations by default -- one fixed scale for the
 *  whole series so iteration-to-iteration differences stay visually honest. */
async function currentRange() {
    if (!S.scalars) return [0, 1];
    if (S.lockRange && S.field) {
        const key = `${S.field}|${S.component}`;
        let hit = S.rangesCache.get(key);
        if (!hit) {
            try {
                const r = await Api.ranges(S.session.id, S.field, S.component);
                hit = [r.lo, r.hi];              // the pair IS the cache entry
                S.rangesCache.set(key, hit);
            } catch (_) { hit = finiteRange(S.scalars); }
        }
        return hit;
    }
    return finiteRange(S.scalars);                  // per-iteration auto-range
}

/** Recompute the color attribute + slab colors for the current selection. */
async function recolor() {
    if (!S.renderer || !S.session) return;
    const [vmin, vmax] = await currentRange();
    S.vmin = vmin; S.vmax = vmax;

    if (S.geom && S.geom.mode === "points") {
        const colors = S.scalars ? nodeVertexColors(S.scalars, S.cmap, vmin, vmax)
                                 : neutralVertexColors(S.geom.nodes.length / 3);
        S.renderer.setColors(colors);
    } else if (S.geom && S.geom.mode === "surface") {
        const nTris = S.geom.tris.length / 3;
        let colors;
        if (S.colorByRegion) {
            colors = regionVertexColors(S.geom.regions);   // XCOMPUTE color(UIndex) hash
        } else if (S.scalars) {
            const levels = S.viewMode === "2D" ? S.env.contour_levels : null;
            colors = triangleVertexColors(S.scalars, S.geom.tris, S.cmap, vmin, vmax, levels);
        } else {
            colors = neutralVertexColors(nTris);
        }
        S.renderer.setColors(colors);
    }

    if (S.slabData) rebuildSlabColors();
    updateVisibility();
    drawColorbar();
}

/** The 2-D view's histogram panel beside the projection (render2d.histogram
 *  parity: same bins, markers and colors; hidden entirely in 3-D). */
function drawHistogramPanel() {
    const hist = $("histogram");
    const show = S.viewMode === "2D" && !!S.session;
    // explicit value: an empty string would fall back to the CSS display:none
    hist.parentElement.style.display = show ? "block" : "none";
    if (!show) return;
    const units = (S.field && S.session.fields[S.field] || {}).units || "";
    drawHistogram(hist, S.scalars || new Float64Array(0), units, pal(),
                  chartTitle("distribution"), S.env.histogram_bins);
}

function rebuildSlabColors() {
    const nTris = S.slabData.nodeTris.length / 3;
    const colors = S.scalars
        ? triangleVertexColors(S.scalars, S.slabData.nodeTris, S.cmap, S.vmin, S.vmax)
        : neutralVertexColors(nTris);
    S.renderer.setSlab(S.slabData.positions, colors, S.slabData.edges);
}

// --------------------------------------------------------------------------- //
//  visibility: GPU clip/region + optional triangle cap                          #
// --------------------------------------------------------------------------- //

function updateVisibility() {
    if (!S.geom || S.geom.mode !== "surface") return;
    const nTris = S.geom.tris.length / 3;
    const clipState = activeClip();

    // fast path: no predicate can reject and the cap cannot bite -- keeps
    // orbit/zoom O(1) instead of an O(T) mask rebuild per mouse move
    if (!predicatesActive(clipState) && nTris <= S.capLimit) {
        S.visibleMaskArr = null;              // null == all visible downstream
        S.drawTriIds = null;
        S.culledByCap = 0;
        S.clipActiveShown = false;
        S.visibleCount = nTris;
        S.renderer.setDrawList(null);
        $("tris-label").textContent = `tris ${nTris.toLocaleString("en-US")}`;
        return;
    }

    const mask = visibleMask(nTris, S.geom.centroids, S.geom.regions, clipState);
    S.visibleMaskArr = mask;

    // visible count after the GPU-side predicates (readout + call-out honesty)
    let visCount = 0;
    for (let t = 0; t < nTris; t += 1) if (mask[t]) visCount += 1;
    S.visibleCount = visCount;

    // the cap only needs an explicit draw list when it actually culls; below
    // the limit the identity buffer stays put (no per-camera-move rebuilds)
    let culled = 0, drawIds = null;
    if (S.capOn) {
        // depth ranking follows the LIVE camera (the desktop pinned default
        // angles because matplotlib reset views on redraw -- free orbit makes
        // that constraint moot)
        const toward = viewerDirection(S.camera.yaw, S.camera.pitch);
        const res = capOrder(nTris, S.geom.centroids, mask, S.capLimit, toward);
        culled = res.culled;
        if (culled > 0) drawIds = Uint32Array.from(res.order);
    }
    S.drawTriIds = drawIds;
    S.culledByCap = culled;
    S.clipActiveShown = !!(clipState && (clipState.plane || clipState.box));
    S.renderer.setDrawList(S.drawTriIds);

    const rendered = S.drawTriIds ? S.drawTriIds.length : visCount;
    let text = `tris ${rendered.toLocaleString("en-US")}`;
    if (culled) text += `, culled ${culled.toLocaleString("en-US")} by cap`;
    if (S.clipActiveShown) text += " · clip active";
    $("tris-label").textContent = text;
}

/** The ClipSet for current GUI state, in the shape crinkle.js documents.
 *  The region filter is INDEPENDENT of the clip checkboxes (desktop parity:
 *  mesh_surface(region_id=...) always applied); plane/box join when enabled. */
function activeClip() {
    const clip = { region: S.regionFilter };
    if ($("clip-plane-check").checked && S.clip.plane) clip.plane = S.clip.plane;
    if ($("clip-box-check").checked && S.clip.box) clip.box = S.clip.box;
    return clip;
}

/** True when any predicate can actually reject a triangle. */
function predicatesActive(clipState) {
    return !!(clipState && ((clipState.plane && clipState.plane.active)
               || (clipState.box && clipState.box.active)
               || (clipState.region !== undefined && clipState.region !== null
                   && clipState.region !== "All")));
}

/** Seed plane slider + box spinboxes from the mesh bounds (SI meters). */
function seedClipControls(lo, hi) {                    // [m]
    const span = hi.map((v, i) => Math.max(v - lo[i], 1e-12));   // [m]
    S.clip.plane = { origin: [0, 0, 0], normal: [0, 0, 1], active: true };
    S.clip.box = { lo: lo.slice(), hi: hi.slice(), active: false };
    $("clip-pos").value = "0.5";
    for (let r = 0; r < 3; r += 1) {
        const axisName = "xyz"[r];
        const loEl = $(`box-lo-${axisName}`), hiEl = $(`box-hi-${axisName}`);
        loEl.value = fmtG(lo[r]); hiEl.value = fmtG(hi[r]);      // [m]
        for (const el of [loEl, hiEl]) {
            el.step = String(span[r] / 100);                     // [m] per increment
            el.min = String(lo[r]); el.max = String(hi[r]);
        }
    }
    updateClipPlaneFromSlider();
    updateClipPosLabel();
}

function updateClipPlaneFromSlider() {
    if (!S.session || !S.session.mesh) return;
    const lo = S.session.mesh.bounds_si_m.min, hi = S.session.mesh.bounds_si_m.max;  // [m]
    const [axis, sign] = S.env.clip_axes[$("clip-normal").value];
    const t = parseFloat($("clip-pos").value);
    S.clip.plane = {
        origin: [0, 1, 2].map((i) => (i === axis ? lo[i] + t * (hi[i] - lo[i]) : 0)),
        normal: [axis === 0 ? sign : 0, axis === 1 ? sign : 0, axis === 2 ? sign : 0],
        active: true,
    };
}

function updateClipPosLabel() {
    if (!S.session || !S.session.mesh) { $("clip-pos-label").textContent = "plane offset: --"; return; }
    const lo = S.session.mesh.bounds_si_m.min, hi = S.session.mesh.bounds_si_m.max;  // [m]
    const [axis] = S.env.clip_axes[$("clip-normal").value];
    const t = parseFloat($("clip-pos").value);
    const o = lo[axis] + t * (hi[axis] - lo[axis]);                    // [m]
    $("clip-pos-label").textContent = `plane offset: ${"xyz"[axis]} = ${fmtG(o)} m`;
}

function readClipBox() {
    const lo = [], hi = [];
    for (const axis of "xyz") {
        lo.push(parseFloat($(`box-lo-${axis}`).value));
        hi.push(parseFloat($(`box-hi-${axis}`).value));
    }
    if (lo.some((v) => !Number.isFinite(v)) || hi.some((v) => !Number.isFinite(v))) return null;
    return { lo, hi, active: true };                                  // [m]
}

// --------------------------------------------------------------------------- //
//  cell slab overlay (lazy TET4 fetch on first enable)                          #
// --------------------------------------------------------------------------- //

async function ensureSlab() {
    if (!S.session || !S.geom || S.geom.mode !== "surface") return;
    if (!S.slabData && S.cells && S.cells !== "loading") {
        const zLo = S.session.mesh.bounds_si_m.min[2], zHi = S.session.mesh.bounds_si_m.max[2];  // [m]
        const zMid = 0.5 * (zLo + zHi);
        S.slabData = buildSlab(S.geom.nodes, S.cells.conn, S.cells.centroids,
                               zMid, S.env.slab_half_thickness_m);
    }
    if (S.slabData) rebuildSlabColors();
}

async function loadCellsIfNeeded() {
    if (S.cells || !S.session || !(S.session.cells && S.session.cells.n_tet4)) return;
    S.cells = "loading";
    try {
        const buf = await Api.cellsBlob(S.session.id);
        S.cells = parseCells(buf, S.session.cells.n_tet4);
    } catch (exc) {
        S.cells = null;
        setStatus(`cell slab unavailable: ${exc.message}`);
    }
}

// --------------------------------------------------------------------------- //
//  statistics panel + series/system modals                                      #
// --------------------------------------------------------------------------- //

async function loadStats(it, token) {
    const t = ++S.statsToken;
    try {
        const payload = await Api.stats(S.session.id, S.field, it, S.component);
        if (t !== S.statsToken || token !== S.fetchToken) return;
        updateStatsPanel(payload);
    } catch (_) { /* stats are advisory; the frame itself already rendered */ }
}

function updateStatsPanel(payload) {
    const el = $("stats-text");
    if (!payload) { el.textContent = "no data selected"; return; }
    const st = payload.stats;
    const units = payload.units || "(dimensionless)";
    let text = `field : ${payload.field}\nunits : ${units}\niter  : ${payload.iteration}\n` +
               `comp  : ${payload.component}\nn     : ${st.n}\n`;
    if (st.n) {
        text += "\n" + S.env.metrics.map((m) => `${m.padStart(6)} : ${fmtG(st[m])}`).join("\n");
    }
    el.textContent = text;
}

async function openSeriesDialog() {
    if (!S.session || !S.field) { setStatus("Open a session with field data first."); return; }
    const dlg = $("series-dialog");
    let table;
    try {
        table = await Api.series(S.session.id, S.field, S.component);
    } catch (exc) { setStatus(`series error: ${exc.message}`); return; }
    if (!table.iterations.length) { setStatus(`Field '${S.field}' has no iteration frames.`); return; }
    $("series-title").textContent = `Statistics vs iteration -- ${S.field}`;
    $("series-table").innerHTML = seriesTableHtml(table, S.env.metrics);
    drawSeriesChart($("series-chart"), table, {
        pal: pal(),
        title: `${S.field}  (component: ${S.component})`,
        ylabel: table.units ? `statistic [${table.units}]` : "statistic",
    });
    dlg.showModal();
}

function openSystemInfoDialog() {
    $("sysinfo-body").innerHTML = systemInfoHtml(S.session ? S.session.system : null);
    $("system-info-dialog").showModal();
}

// --------------------------------------------------------------------------- //
//  scene overlays: title, call-outs, colorbar                                   #
// --------------------------------------------------------------------------- //

function chartTitle(suffix) {
    const parts = [];
    if (S.session && S.session.mesh) parts.push(S.session.mesh.name);
    if (S.field) {
        const units = (S.session.fields[S.field] || {}).units;
        parts.push(units ? `${S.field} [${units}]` : S.field);
    } else parts.push("geometry only");
    const it = currentIteration();
    if (it !== null) parts.push(`iteration ${it}`);
    const title = parts.join(" · ");
    return suffix ? `${title} — ${suffix}` : title;
}

function drawOverlays() {
    const overlay = $("overlay");
    const stack = $("stack");
    const w = stack.clientWidth, h = stack.clientHeight;
    if (!w || !h) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (overlay.width !== Math.round(w * dpr) || overlay.height !== Math.round(h * dpr)) {
        overlay.width = Math.round(w * dpr); overlay.height = Math.round(h * dpr);
    }
    const ctx = overlay.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    $("title-bar").textContent = chartTitle(S.colorByRegion ? "region index hash" : "");
    updateBoundsReadout();

    if (!S.geom || !S.scalars) return;
    const p = pal();

    // projection-plane axis labels (SI meters), 2-D only
    if (S.viewMode === "2D") {
        drawProjectionLabels(ctx, S.env.plane_labels[S.plane], w, h, p.fg);
    }

    // extrema call-outs over the VISIBLE nodes (interior extrema would be a
    // lie: annotate only what the surface can show) -- black markers everywhere
    if (S.geom.mode !== "surface") return;
    const ex = findExtrema(S.scalars, S.geom.tris, effectiveVisibleTriangles());
    if (!ex) return;
    const vp = S.camera.viewProjection(w * dpr, h * dpr, S.viewMode === "3D");
    const units = (S.session.fields[S.field] || {}).units || "";
    for (const [idx, tag] of [[ex.maxIdx, "max"], [ex.minIdx, "min"]]) {
        if (tag === "min" && ex.minIdx === ex.maxIdx) continue;   // constant field: one call-out
        const pt = projectToScreen([S.geom.nodes[3 * idx], S.geom.nodes[3 * idx + 1],
                                    S.geom.nodes[3 * idx + 2]], vp, w, h);
        if (!pt) continue;                                        // behind the camera plane
        _marker(ctx, pt[0], pt[1], tag === "max");
        ctx.fillStyle = p.marker;
        ctx.font = "11px system-ui, sans-serif";
        ctx.textAlign = "left";
        ctx.fillText(`  ${tag} ${fmtUnits(tag === "max" ? ex.maxVal : ex.minVal, units)}`,
                     pt[0], pt[1] + (tag === "max" ? -6 : 12));
    }
}

/** Triangle visibility after GPU clip/region AND the cap draw list. */
function effectiveVisibleTriangles() {
    const nTris = S.geom.tris.length / 3;
    if (!S.visibleMaskArr) return null;
    if (!S.drawTriIds) return S.visibleMaskArr;
    const mask = new Array(nTris).fill(false);
    for (const t of S.drawTriIds) mask[t] = true;
    return mask;
}

function _marker(ctx, x, y, up) {
    ctx.save();
    ctx.fillStyle = pal().marker;
    ctx.beginPath();                                   // ^ / v marker glyphs
    if (up) { ctx.moveTo(x, y - 5); ctx.lineTo(x - 4.5, y + 3); ctx.lineTo(x + 4.5, y + 3); }
    else { ctx.moveTo(x, y + 5); ctx.lineTo(x - 4.5, y - 3); ctx.lineTo(x + 4.5, y - 3); }
    ctx.closePath();
    ctx.fill();
    ctx.restore();
}

function updateBoundsReadout() {
    const el = $("bounds-readout");
    if (!S.session || !S.session.mesh) { el.textContent = ""; return; }
    const lo = S.session.mesh.bounds_si_m.min, hi = S.session.mesh.bounds_si_m.max;   // [m]
    const axes = ["x", "y", "z"].map((a, i) => `${a}[${fmtG(lo[i])} … ${fmtG(hi[i])}]`).join(" ");
    el.textContent = `bounds [m]: ${axes}` + (S.viewMode === "2D" ? ` · plane ${S.plane}` : "");
}

/** Vertical colorbar with unit label; hidden for region-hash coloring. */
function drawColorbar() {
    const cb = $("colorbar");
    const show = S.scalars && !S.colorByRegion;
    cb.parentElement.style.display = show ? "" : "none";
    if (!show) return;
    const hPx = $("stack").clientHeight || 400;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    cb.width = Math.round(56 * dpr); cb.height = Math.round(hPx * dpr);
    cb.style.height = `${hPx}px`;
    const ctx = cb.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, 56, hPx);

    const barW = 16, top = 8, bot = hPx - 8;
    for (let y = 0; y <= bot - top; y += 1) {          // low values at the bottom
        const t = 1 - y / (bot - top);
        const [r, g, b] = sampleLut(S.cmap, t);
        ctx.fillStyle = `rgb(${Math.round(r * 255)},${Math.round(g * 255)},${Math.round(b * 255)})`;
        ctx.fillRect(4, top + y, barW, 1.5);
    }
    const p = pal();
    ctx.strokeStyle = p.grid;
    ctx.strokeRect(4, top, barW, bot - top);
    ctx.fillStyle = p.fg;
    ctx.font = "10px system-ui, sans-serif";
    ctx.textAlign = "left";
    for (let k = 0; k <= 4; k += 1) {                  // five ticks across the range
        const t = k / 4;
        const v = S.vmin + (S.vmax - S.vmin) * t;
        const y = bot - t * (bot - top);
        ctx.fillText(fmtG(v), barW + 8, y + 3);
        ctx.beginPath();
        ctx.moveTo(4 + barW, y); ctx.lineTo(4 + barW + 3, y);
        ctx.strokeStyle = p.fg; ctx.stroke();
    }
    $("cbar-units").textContent = ((S.session.fields[S.field] || {}).units) || "value";
}

function _sceneNotice(text) {
    const el = $("scene-notice");
    el.textContent = text || "";
    el.style.display = text ? "" : "none";
}

// --------------------------------------------------------------------------- //
//  render loop                                                                  #
// --------------------------------------------------------------------------- //

function styleBits() {
    const b = S.env.style_bits;
    if (S.geom && S.geom.mode === "points") {
        return b.VARYING_COLOR | b.POINTS | b.VIEW_PROJECTION | b.PERSPECTIVE;
    }
    if (S.viewMode === "2D") {
        // flat engineering fill: no SHADED, orthographic snap view
        return b.VARYING_COLOR | b.FILL | b.VIEW_PROJECTION;
    }
    // shaded surface under perspective projection (the client look; the bitfield
    // still offers ortho by dropping PERSPECTIVE)
    return b.VARYING_COLOR | b.FILL | b.SHADED | b.VIEW_PROJECTION | b.PERSPECTIVE;
}

function renderState() {
    return {
        camera: S.camera,
        usePerspective: S.viewMode === "3D",
        styleBits: styleBits(),
        clipUniforms: clipUniforms(activeClip()),
        timeS: performance.now() / 1000.0,
        showSlab: S.cellSlice && !!S.slabData,
    };
}

function requestRender() {
    S.dirty = true;
    if (!S.rafId) {
        S.rafId = requestAnimationFrame(() => {
            S.rafId = 0;
            if (!S.dirty || !S.renderer) return;
            S.dirty = false;
            S.renderer.render(renderState());
            drawOverlays();
            drawHistogramPanel();
        });
    }
}

// --------------------------------------------------------------------------- //
//  UI wiring                                                                    #
// --------------------------------------------------------------------------- //

function wireToolbar() {
    $("open-system-btn").addEventListener("click", () => openDialog("system"));
    $("open-geometry-btn").addEventListener("click", () => openDialog("geometry"));
    $("series-btn").addEventListener("click", openSeriesDialog);
    $("sysinfo-btn").addEventListener("click", openSystemInfoDialog);
    $("dark-mode").checked = S.dark;
    $("dark-mode").addEventListener("change", (e) => {
        applyTheme(e.target.checked);
        requestRender();
    });
}

function wireControls() {
    // colormap + plane + clip-axis + speed combos are seeded from env: the
    // backend owns every convention list, the browser never re-declares one
    fillCombo($("cmap-box"), S.env.cmaps, S.env.default_cmap);
    S.cmap = S.env.default_cmap;
    fillCombo($("plane-box"), Object.keys(S.env.planes), S.plane);
    fillCombo($("clip-normal"), Object.keys(S.env.clip_axes), "+Z");
    const sp = $("speed-box");
    S.env.play_speeds_ms.forEach((ms, i) => {
        const opt = document.createElement("option");
        opt.value = String(i); opt.textContent = `${ms} ms`;
        sp.appendChild(opt);
    });
    sp.value = String(Math.max(0, S.env.play_speeds_ms.indexOf(250)));   // desktop default
    S.speedMs = 250;

    $("field-list").addEventListener("change", onFieldSelected);
    $("component-box").addEventListener("change", (e) => { S.component = e.target.value; loadCurrentFrame(); });

    for (const radio of document.querySelectorAll('input[name="view"]')) {
        radio.addEventListener("change", (e) => setViewMode(e.target.value));
    }
    $("cell-slice-check").addEventListener("change", async (e) => {
        S.cellSlice = e.target.checked;
        if (S.cellSlice) { await loadCellsIfNeeded(); await ensureSlab(); }
        else S.renderer.clearSlab();
        requestRender();
    });
    $("region-color-check").addEventListener("change", (e) => {
        S.colorByRegion = e.target.checked;
        recolor().then(requestRender);
    });

    $("region-box").addEventListener("change", (e) => {
        S.regionFilter = e.target.value === "All" ? "All" : Number(e.target.value);
        updateVisibility(); requestRender();
    });
    $("plane-box").addEventListener("change", (e) => { S.plane = e.target.value; applyPlaneView(); requestRender(); });
    $("cmap-box").addEventListener("change", (e) => { S.cmap = e.target.value; recolor().then(requestRender); });
    $("lock-range").addEventListener("change", (e) => {
        S.lockRange = e.target.checked;
        recolor().then(requestRender);
    });

    // clipping (crinkle): plane preset + offset slider, box spinboxes in SI meters
    $("clip-plane-check").addEventListener("change", () => { updateVisibility(); requestRender(); });
    $("clip-normal").addEventListener("change", () => {
        updateClipPlaneFromSlider(); updateClipPosLabel(); updateVisibility(); requestRender();
    });
    $("clip-pos").addEventListener("input", () => {
        updateClipPlaneFromSlider(); updateClipPosLabel(); updateVisibility(); requestRender();
    });
    $("clip-box-check").addEventListener("change", (e) => {
        S.clip.box = e.target.checked ? readClipBox() : null;
        updateVisibility(); requestRender();
    });
    for (const axis of "xyz") {
        for (const which of ["lo", "hi"]) {
            $(`box-${which}-${axis}`).addEventListener("change", () => {
                if ($("clip-box-check").checked) S.clip.box = readClipBox();
                updateVisibility(); requestRender();
            });
        }
    }
    $("reset-box-btn").addEventListener("click", () => {
        const mesh = S.session && S.session.mesh;
        if (mesh) seedClipControls(mesh.bounds_si_m.min, mesh.bounds_si_m.max);   // [m]
        if ($("clip-box-check").checked) S.clip.box = readClipBox();
        updateVisibility(); requestRender();
    });

    // render limits: triangle cap with screen-space depth culling (optional --
    // the GPU path makes it a legacy safeguard; default limit per env)
    $("cap-check").checked = S.capOn;
    $("cap-limit").value = String(S.env.default_cap);
    $("cap-check").addEventListener("change", (e) => {
        S.capOn = e.target.checked; updateVisibility(); requestRender();
    });
    $("cap-limit").addEventListener("change", (e) => {
        const v = parseInt(e.target.value, 10);
        S.capLimit = Number.isFinite(v) && v > 0 ? v : S.env.default_cap;
        e.target.value = String(S.capLimit);
        updateVisibility(); requestRender();
    });

    // view tools + controls toggle
    $("reset-view-btn").addEventListener("click", resetView);
    $("save-png-btn").addEventListener("click", savePng);
    $("controls-check").checked = true;
    $("controls-check").addEventListener("change", (e) => {
        $("controls").style.display = e.target.checked ? "" : "none";
        requestRender();
    });
}

function fillCombo(el, values, selected) {
    el.innerHTML = "";
    for (const v of values) {
        const opt = document.createElement("option");
        opt.value = String(v); opt.textContent = String(v);
        el.appendChild(opt);
    }
    el.value = String(selected);
}

function setViewMode(mode) {
    S.viewMode = mode;
    syncModeWidgets();
    if (mode === "2D") applyPlaneView();
    else S.camera.up = [0, 0, 1];
    recolor().then(requestRender);      // banding differs between modes
}

/** Mode-aware widgets: irrelevant controls disable themselves instead of
 *  inviting dead clicks (desktop _sync_mode_widgets parity). */
function syncModeWidgets() {
    const twoD = S.viewMode === "2D";
    $("plane-box").disabled = !twoD;
    $("cell-slice-check").disabled = twoD || !(S.session && S.session.cells && S.session.cells.n_tet4);
    $("region-color-check").disabled = twoD;
    const pointsOnly = S.geom && S.geom.mode === "points";
    document.querySelector('input[name="view"][value="2D"]').disabled = !!pointsOnly;
}

/** Snap the camera to a conventional engineering view (render2d.VIEWER_DIRS:
 *  top looks down -z, front along +y, side along -x). */
function applyPlaneView() {
    const cam = S.camera;
    if (S.plane === "XY") { cam.pitch = 90; cam.up = [0, 1, 0]; }
    else if (S.plane === "XZ") { cam.pitch = 0; cam.yaw = -90; cam.up = [0, 0, 1]; }
    else { cam.pitch = 0; cam.yaw = 0; cam.up = [0, 0, 1]; }        // YZ
}

function resetView() {
    const mesh = S.session && S.session.mesh;
    if (mesh) seedCamera(mesh.bounds_si_m.min, mesh.bounds_si_m.max);   // [m]
    else S.camera.reset();
    if (S.viewMode === "2D") applyPlaneView();
    requestRender();
}

function wireSceneInput() {
    const canvas = $("gl");
    let drag = null;      // {button, x, y}
    canvas.addEventListener("contextmenu", (e) => e.preventDefault());
    canvas.addEventListener("mousedown", (e) => {
        if (S.viewMode === "2D" && e.button === 0) return;   // fixed engineering views
        e.preventDefault();     // no native drag/selection stealing the gesture
        drag = { button: e.button, x: e.clientX, y: e.clientY };
    });
    window.addEventListener("mousemove", (e) => {
        if (!drag) return;
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        drag.x = e.clientX; drag.y = e.clientY;
        if (drag.button === 0) S.camera.orbit(dx, dy);
        else if (drag.button === 2 || drag.button === 1) {
            const stack = $("stack");
            const mPerPx = S.camera.metersPerPixel(stack.clientWidth, stack.clientHeight,
                                                   S.viewMode === "3D");   // [m/px]
            S.camera.panPixels(dx, dy, mPerPx);
        } else return;
        if (S.capOn && S.geom && S.geom.mode === "surface") updateVisibility();  // cap follows the camera
        requestRender();
    });
    window.addEventListener("mouseup", () => { drag = null; });
    canvas.addEventListener("wheel", (e) => {
        e.preventDefault();
        S.camera.zoom(e.deltaY < 0 ? 1 / 1.15 : 1.15);      // wheel zoom, desktop rate
        if (S.capOn && S.geom && S.geom.mode === "surface") updateVisibility();
        requestRender();
    }, { passive: false });
}

function wireIterationBar() {
    $("prev-btn").addEventListener("click", () => { setIterIndex(S.iterIndex - 1); loadCurrentFrame(); });
    $("next-btn").addEventListener("click", () => { setIterIndex(S.iterIndex + 1); loadCurrentFrame(); });
    $("iter-slider").addEventListener("input", (e) => {
        const i = parseInt(e.target.value, 10);
        if (Number.isFinite(i) && i !== S.iterIndex) { setIterIndex(i); loadCurrentFrame(); }
    });
    $("play-btn").addEventListener("click", togglePlay);
    $("speed-box").addEventListener("change", (e) => {
        S.speedMs = S.env.play_speeds_ms[parseInt(e.target.value, 10)] || 250;
    });
}

function togglePlay() {
    if (S.playing) return stopPlay();
    const n = (S.session && S.session.iterations || []).length;
    if (n < 2) return;                       // nothing to animate through
    S.playing = true;
    $("play-btn").textContent = "Pause";
    playTick();
}

function playTick() {                        // loop the series, desktop parity
    if (!S.playing) return;
    const n = (S.session && S.session.iterations || []).length;
    setIterIndex((S.iterIndex + 1) % n);
    loadCurrentFrame();
    S.playTimer = setTimeout(playTick, S.speedMs);
}

function stopPlay() {
    S.playing = false;
    $("play-btn").textContent = "Play";
    if (S.playTimer) { clearTimeout(S.playTimer); S.playTimer = null; }
}

// --------------------------------------------------------------------------- //
//  dialogs: open / system info / series                                         #
// --------------------------------------------------------------------------- //

function wireDialogs() {
    for (const id of ["open-dialog", "system-info-dialog", "series-dialog"]) {
        $(id).querySelector(".close-btn").addEventListener("click", () => $(id).close());
    }
    $("open-go-btn").addEventListener("click", submitOpen);
    $("open-path").addEventListener("keydown", (e) => { if (e.key === "Enter") submitOpen(); });
}

function openDialog(kind) {
    S.openKind = kind;
    $("open-error").textContent = "";
    $("open-path").placeholder = kind === "system" ? "/path/to/system.xcs" : "/path/to/geometry.xcg";
    filterDemos(kind);
    $("open-dialog").showModal();
}

function submitOpen() {
    const path = $("open-path").value.trim();
    if (!path) return;
    // kind follows the extension when unambiguous, else the dialog's intent
    const lower = path.toLowerCase();
    const kind = lower.endsWith(".xcs") ? "system"
               : lower.endsWith(".xcg") ? "geometry" : S.openKind;
    openPath(path, kind);
}

async function loadDemos() {
    try {
        S.demos = await Api.demos();
    } catch (_) { /* the demo list is a convenience; absence is not an error */ }
    filterDemos(S.openKind);
}

function filterDemos(kind) {
    const list = $("demo-list");
    if (!list) return;
    list.innerHTML = "";
    for (const d of S.demos || []) {
        if (kind && d.kind !== kind) continue;      // the dialog's intent filters the deck
        const btn = document.createElement("button");
        btn.className = "demo-btn";
        btn.textContent = `${d.label}  (${d.kind})`;
        btn.addEventListener("click", () => openPath(d.path, d.kind));
        list.appendChild(btn);
    }
}

// --------------------------------------------------------------------------- //
//  save png (scene composite: backdrop + GL frame + call-out overlay)           #
// --------------------------------------------------------------------------- //

function savePng() {
    if (!S.renderer) return;
    S.renderer.renderNow(renderState());     // fresh frame, same task as readback
    const gl = $("gl"), overlay = $("overlay");
    const out = document.createElement("canvas");
    out.width = gl.width; out.height = gl.height;
    const ctx = out.getContext("2d");
    ctx.fillStyle = pal().scene;             // scene backdrop, not chrome
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.drawImage(gl, 0, 0);
    ctx.drawImage(overlay, 0, 0, overlay.width, overlay.height, 0, 0, out.width, out.height);
    out.toBlob((blob) => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "xc-viz-view.png";      // desktop initialfile parity
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }, "image/png");
}

// --------------------------------------------------------------------------- //
//  automation hook                                                             //
//                                                                             //
//  make_screenshots.py drives the real UI state through these awaitable       //
//  primitives, so a screenshot is always the app's own output -- never a      //
//  re-implementation. The same hooks are handy in devtools.                   //
// --------------------------------------------------------------------------- //

/** One animation frame: GL draw + overlays have landed by then. */
function settle() {
    return new Promise((resolve) => requestAnimationFrame(() => resolve()));
}

const automation = {
    state: S,
    async open(path, kind) { await openPath(path, kind); await settle(); },
    async select(field, component) {
        $("field-list").value = field;
        onFieldSelected();                                   // resets component choices
        if (component !== undefined && component !== null) {
            S.component = String(component);
            $("component-box").value = String(component);
        }
        await loadCurrentFrame();
        await settle();
    },
    async iteration(i) { setIterIndex(i); await loadCurrentFrame(); await settle(); },
    async view(mode) {
        S.viewMode = mode;
        document.querySelector(`input[name="view"][value="${mode}"]`).checked = true;
        syncModeWidgets();
        if (mode === "2D") applyPlaneView(); else S.camera.up = [0, 0, 1];
        await recolor(); requestRender(); await settle();
    },
    async plane(p) {
        S.plane = p; $("plane-box").value = p;
        if (S.viewMode === "2D") applyPlaneView();
        await recolor(); requestRender(); await settle();
    },
    async cmap(name) {
        S.cmap = name; $("cmap-box").value = name;
        await recolor(); requestRender(); await settle();
    },
    async region(idOrAll) {
        S.regionFilter = idOrAll === "All" ? "All" : Number(idOrAll);
        updateVisibility(); requestRender(); await settle();
    },
    async colorByRegion(on) {
        S.colorByRegion = !!on; $("region-color-check").checked = !!on;
        await recolor(); requestRender(); await settle();
    },
    async cellSlice(on) {
        S.cellSlice = !!on; $("cell-slice-check").checked = !!on;
        if (S.cellSlice) { await loadCellsIfNeeded(); await ensureSlab(); }
        else S.renderer.clearSlab();
        requestRender(); await settle();
    },
    async clipPlane(axisSign, t01) {
        // axisSign: "+Z" style preset from env.clip_axes, or null to disable
        $("clip-plane-check").checked = axisSign !== null;
        if (axisSign === null) { updateVisibility(); requestRender(); await settle(); return; }
        $("clip-normal").value = axisSign;
        $("clip-pos").value = String(t01);
        updateClipPlaneFromSlider(); updateClipPosLabel();
        updateVisibility(); requestRender(); await settle();
    },
    async clipBox(loHi, on) {
        // loHi: [[xlo,xhi],[ylo,yhi],[zlo,zhi]] in SI meters, or null to reset
        $("clip-box-check").checked = !!on;
        if (loHi) {
            "xyz".forEach((axis, r) => {
                $(`box-lo-${axis}`).value = String(loHi[r][0]);
                $(`box-hi-${axis}`).value = String(loHi[r][1]);
            });
        }
        S.clip.box = on ? readClipBox() : null;
        updateVisibility(); requestRender(); await settle();
    },
    async cap(on, limit) {
        S.capOn = !!on; $("cap-check").checked = !!on;
        if (limit !== undefined && limit !== null) {
            S.capLimit = limit; $("cap-limit").value = String(limit);
        }
        updateVisibility(); requestRender(); await settle();
    },
    async dark(on) {
        applyTheme(!!on); $("dark-mode").checked = !!on;
        requestRender(); await settle();
    },
    async resetView() { resetView(); await settle(); },
    seriesDialog: () => openSeriesDialog(),
    systemInfoDialog: () => openSystemInfoDialog(),
};

// --------------------------------------------------------------------------- //
//  entry point -- guarded so the module stays import-safe for the node smoke
//  test (tests/test_web.mjs); in a browser this runs immediately.

if (typeof window !== "undefined") {
    boot().then(() => { window.xcViz = automation; }).catch((exc) => {
        console.error(exc);
        setStatus(`xc-viz failed to start: ${exc.message}`);
    });
}
