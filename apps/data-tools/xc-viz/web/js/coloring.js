// coloring -- value selection, color mapping and extrema over typed arrays.
//
// Conventions ported from the desktop renderer (render3d.face_colors /
// annotate_extrema) so colors read identically: each triangle carries the MEAN
// of its nodes' values through the color map; call-outs mark the peak min/max
// over the VISIBLE (surface) nodes only -- an interior extremum would otherwise
// be annotated at a point hidden inside the mesh.

import { sampleLut, bandQuantize, normalize } from "./cmap.js";

/** Per-node scalar selection of an interleaved (N, C) FP32 frame.
 *  component: "magnitude" (Euclidean norm; requires C >= 2) or an index. */
export function selectionScalars(values, nNodes, components, component) {
    const out = new Float64Array(nNodes);
    if (component === "magnitude") {
        if (components < 2) throw new Error("magnitude requires a vector field with >= 2 components");
        for (let n = 0; n < nNodes; n += 1) {
            let s = 0;
            for (let c = 0; c < components; c += 1) { const v = values[n * components + c]; s += v * v; }
            out[n] = Math.sqrt(s);
        }
    } else {
        const ci = Number(component);
        if (!(ci >= 0 && ci < components)) throw new Error(`component ${ci} out of range`);
        for (let n = 0; n < nNodes; n += 1) out[n] = values[n * components + ci];
    }
    return out;
}

/** Finite min/max of a scalar selection; degenerate span widens by +/-0.5
 *  (the desktop _current_range rule -- avoids a dead color map). */
export function finiteRange(scalars) {
    let lo = Infinity, hi = -Infinity;
    for (let i = 0; i < scalars.length; i += 1) {
        const v = scalars[i];
        if (Number.isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
    }
    if (!Number.isFinite(lo)) return [0.0, 1.0];
    if (lo === hi) return [lo - 0.5, hi + 0.5];
    return [lo, hi];
}

/** Per-triangle flat colors -> per-vertex RGBA attribute buffer (expanded
 *  layout: triangle t owns vertices 3t..3t+2). `levels` quantizes to contour
 *  bands for the 2-D projection; null keeps the continuous 3-D look. */
export function triangleVertexColors(scalars, tris, lutName, vmin, vmax, levels = null) {
    const nTris = tris.length / 3;
    const out = new Float32Array(nTris * 12);          // 3 vertices x RGBA per triangle
    for (let t = 0; t < nTris; t += 1) {
        const i0 = tris[3 * t], i1 = tris[3 * t + 1], i2 = tris[3 * t + 2];
        const mean = (scalars[i0] + scalars[i1] + scalars[i2]) / 3.0;   // [field unit]
        let r, g, b;
        if (!Number.isFinite(mean)) {
            // NaN-touched triangle: matplotlib composited these transparent
            // (a hole); unblended WebGL would show a black one instead -- the
            // neutral "no data" grey says so honestly.
            [r, g, b] = [0.75, 0.78, 0.82];
        } else {
            let tt = normalize(mean, vmin, vmax);
            if (levels) tt = bandQuantize(tt, levels);
            [r, g, b] = sampleLut(lutName, tt);
        }
        for (let v = 0; v < 3; v += 1) {
            const o = t * 12 + v * 4;
            out[o] = r; out[o + 1] = g; out[o + 2] = b; out[o + 3] = 1.0;
        }
    }
    return out;
}

/** Per-node colors for the point-cloud fallback (scatter parity). */
export function nodeVertexColors(scalars, lutName, vmin, vmax) {
    const out = new Float32Array(scalars.length * 4);
    for (let n = 0; n < scalars.length; n += 1) {
        const v = scalars[n];
        const [r, g, b] = Number.isFinite(v)
            ? sampleLut(lutName, normalize(v, vmin, vmax))
            : [0.75, 0.78, 0.82];                     // "no data" grey (see above)
        out[4 * n] = r; out[4 * n + 1] = g; out[4 * n + 2] = b; out[4 * n + 3] = 1.0;
    }
    return out;
}

/** Neutral fill for geometry-only sessions (draw_scene's default surface). */
export function neutralVertexColors(nTris) {
    const out = new Float32Array(nTris * 12);
    for (let t = 0; t < nTris; t += 1) {
        for (let v = 0; v < 3; v += 1) {
            const o = t * 12 + v * 4;
            out[o] = 0.75; out[o + 1] = 0.78; out[o + 2] = 0.82; out[o + 3] = 1.0;
        }
    }
    return out;
}

/** Peak min/max over the nodes referenced by `visibleTris` (a boolean mask or
 *  null for all triangles). Returns {maxIdx, maxVal, minIdx, minVal} with
 *  NaN-safe guards; indices are node ids into the surface vertex array. */
export function findExtrema(scalars, tris, visibleTris = null) {
    let iMax = -1, vMax = -Infinity, iMin = -1, vMin = Infinity;
    const nTris = tris.length / 3;
    for (let t = 0; t < nTris; t += 1) {
        if (visibleTris && !visibleTris[t]) continue;
        for (let k = 0; k < 3; k += 1) {
            const idx = tris[3 * t + k];
            const v = scalars[idx];
            if (!Number.isFinite(v)) continue;
            if (v > vMax) { vMax = v; iMax = idx; }
            if (v < vMin) { vMin = v; iMin = idx; }
        }
    }
    if (iMax < 0) return null;                        // no finite values at all
    return { maxIdx: iMax, maxVal: vMax, minIdx: iMin, minVal: vMin };
}

/** Face normals per triangle from node positions [m]: cross((p1-p0),(p2-p0)),
 *  normalized; zero-length stays zero (the shader's rms==0 guard). Expanded
 *  layout: each face normal repeated over its three vertices. */
export function faceNormals(nodes, tris) {
    const nTris = tris.length / 3;
    const out = new Float32Array(nTris * 9);
    for (let t = 0; t < nTris; t += 1) {
        const a = 3 * tris[3 * t], b = 3 * tris[3 * t + 1], c = 3 * tris[3 * t + 2];
        const e1 = [nodes[b] - nodes[a], nodes[b + 1] - nodes[a + 1], nodes[b + 2] - nodes[a + 2]];
        const e2 = [nodes[c] - nodes[a], nodes[c + 1] - nodes[a + 1], nodes[c + 2] - nodes[a + 2]];
        let n = [e1[1] * e2[2] - e1[2] * e2[1],
                 e1[2] * e2[0] - e1[0] * e2[2],
                 e1[0] * e2[1] - e1[1] * e2[0]];
        const len = Math.hypot(n[0], n[1], n[2]);
        if (len > 0) { n[0] /= len; n[1] /= len; n[2] /= len; }   // zero stays zero
        for (let v = 0; v < 3; v += 1) out.set(n, t * 9 + v * 3);
    }
    return out;
}

/** Histogram counts over finite values with `bins` uniform bins on [min,max]
 *  (render2d.histogram convention: the distribution of the same selection). */
export function histogramCounts(scalars, bins) {
    const fin = [];
    for (let i = 0; i < scalars.length; i += 1) {
        if (Number.isFinite(scalars[i])) fin.push(scalars[i]);
    }
    if (!fin.length) return { counts: new Array(bins).fill(0), lo: 0, hi: 1, n: 0 };
    const lo = Math.min(...fin), hi = Math.max(...fin);
    const span = (hi - lo) || 1.0;
    const counts = new Array(bins).fill(0);
    for (const v of fin) {
        let b = Math.floor(((v - lo) / span) * bins);
        if (b >= bins) b = bins - 1;                  // the max lands in the last bin
        counts[b] += 1;
    }
    return { counts, lo, hi, n: fin.length };
}
