// cmap -- color-map sampling over the baked LUTs (colormaps.js, generated).
//
// The desktop app colored through matplotlib colormaps; here the same maps
// are sampled at runtime from uint8 LUT data with linear interpolation, so
// jet stays the default and every CMAPS entry behaves identically.

import { LUT_SIZE, CMAP_B64 } from "./colormaps.js";

const _cache = new Map();          // name -> Float32Array(LUT_SIZE * 3), [0,1]

function decode(name) {
    let lut = _cache.get(name);
    if (lut) return lut;
    const b64 = CMAP_B64[name];
    if (!b64) throw new Error(`unknown color map: ${name}`);
    const bin = atob(b64);                       // Node >= 18 and browsers agree
    lut = new Float32Array(LUT_SIZE * 3);
    for (let i = 0; i < LUT_SIZE * 3; i += 1) lut[i] = bin.charCodeAt(i) / 255.0;
    // ^ decoded bytes are RGB triples at t = i/(LUT_SIZE-1), ascending
    _cache.set(name, lut);
    return lut;
}

export function cmapNames() { return Object.keys(CMAP_B64); }

/** Sample a color map at t in [0,1] (clamped), linearly interpolated. */
export function sampleLut(name, t) {
    const lut = decode(name);
    const x = Math.min(1.0, Math.max(0.0, t)) * (LUT_SIZE - 1);
    const i = Math.min(LUT_SIZE - 2, Math.floor(x));
    const f = x - i;
    const a = i * 3, b = a + 3;
    return [lut[a] + (lut[b] - lut[a]) * f,
            lut[a + 1] + (lut[b + 1] - lut[a + 1]) * f,
            lut[a + 2] + (lut[b + 2] - lut[a + 2]) * f];
}

/** Snap t to the center of one of `levels` contour bands.
 *  Parity with tricontourf(n_levels): the 2-D projection fills flat bands,
 *  not a continuous gradient. */
export function bandQuantize(t, levels) {
    const c = Math.min(1.0, Math.max(0.0, t));
    return (Math.floor(c * levels) + 0.5) / levels;
}

/** Normalized coordinate of a value over [vmin, vmax] (degenerate span guard
 *  mirrors render3d._norm: max(span, 1e-30)). */
export function normalize(v, vmin, vmax) {
    const span = Math.max(vmax - vmin, 1e-30);
    return (v - vmin) / span;
}
