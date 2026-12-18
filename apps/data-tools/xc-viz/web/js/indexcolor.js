// indexcolor -- the XCOMPUTE color(UIndex) hash, ported from the desktop
// renderer's render3d.index_color (region coloring by element id).
//
//     t     = double(index)
//     omega = (0.5, 0.6, 0.1)
//     r     = .5 - .5 sin(omega1 (t + 53))
//     g     = .5 - .5 cos(omega2 (t + 53))
//     b     = exp(-omega1 t) + .5 sin^2(omega3 t)
//
// Semi-unique RGBA per index, no colormap involved; bounded in [0, 1].

const OMEGA1 = 0.5, OMEGA2 = 0.6, OMEGA3 = OMEGA2 - OMEGA1;   // 0.1

/** One index -> [r, g, b, a] floats in [0, 1]. */
export function indexColor(index) {
    const t = Number(index);
    const r = 0.5 - 0.5 * Math.sin(OMEGA1 * (t + 53.0));
    const g = 0.5 - 0.5 * Math.cos(OMEGA2 * (t + 53.0));
    const beta = Math.sin(OMEGA3 * t);
    const b = Math.exp(-OMEGA1 * t) + 0.5 * beta * beta;
    return [r, g, b, 1.0];
}

/** Per-triangle RGBA (expanded layout: each triangle's color repeated over
 *  its three vertices), one hash per owning element region id. */
export function regionVertexColors(regions) {
    const out = new Float32Array(regions.length * 12);   // 3 verts x RGBA per triangle
    for (let t = 0; t < regions.length; t += 1) {
        const [r, g, b, a] = indexColor(regions[t]);
        for (let v = 0; v < 3; v += 1) {
            const o = (t * 3 + v) * 4;
            out[o] = r; out[o + 1] = g; out[o + 2] = b; out[o + 3] = a;
        }
    }
    return out;
}
