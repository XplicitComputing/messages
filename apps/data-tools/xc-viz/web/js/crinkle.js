// crinkle -- client-side mirror of the xcviz.clip predicates.
//
// The GPU is the authority for what renders (the shader collapses rejected
// elements wholly outside the clip volume); this module evaluates the SAME
// predicates in SI meters on the CPU so the tris readout, the extrema
// call-outs and the triangle-cap ranking stay honest about visibility --
// whole-element crinkle semantics, no sliced triangles.

/** Clip state -> uniform bundle for the shader (plane AND box conjunction,
 *  plus the region filter; mirrors xcviz.clip.ClipSet.keeps). */
export function clipUniforms(clip) {
    const u = {
        plane: [0, 0, 0], normal: [0, 0, 1], active: 0,
        boxLo: [-1e30, -1e30, -1e30], boxHi: [1e30, 1e30, 1e30], boxActive: 0,
        regionSel: -1, regionActive: 0,
    };
    if (!clip) return u;
    if (clip.plane && clip.plane.active) {
        u.plane = clip.plane.origin.slice();          // [m]
        u.normal = clip.plane.normal.slice();         // unitless, normalized server-side convention
        u.active = 1;
    }
    if (clip.box && clip.box.active) {
        u.boxLo = clip.box.lo.slice();                // [m]
        u.boxHi = clip.box.hi.slice();                // [m]
        u.boxActive = 1;
    }
    if (clip.region !== undefined && clip.region !== null && clip.region !== "All") {
        u.regionSel = Number(clip.region);
        u.regionActive = 1;
    }
    return u;
}

/** Boolean mask over triangles: kept iff the OWNING ELEMENT centroid passes
 *  every active predicate (ClipPlane half-space, ClipBox bounds, region id).
 *
 *  clip state shape (each predicate carries its own enable flag, mirroring a
 *  ClipSet of independent ClipPlane/ClipBox objects):
 *    { plane: {origin:[m], normal:[unitless], active} | null,
 *      box:   {lo:[m], hi:[m], active} | null,
 *      region: "All" | int } */
export function visibleMask(triCount, centroids, regions, clip) {
    const mask = new Array(triCount).fill(true);
    if (!clip) return mask;
    for (let t = 0; t < triCount; t += 1) {
        const c3 = 3 * t;
        const cx = centroids[c3], cy = centroids[c3 + 1], cz = centroids[c3 + 2];
        if (clip.plane && clip.plane.active) {
            const p = clip.plane;
            // dot(normal, centroid - origin) >= 0 keeps the normal's side [m]
            const d = p.normal[0] * (cx - p.origin[0])
                    + p.normal[1] * (cy - p.origin[1])
                    + p.normal[2] * (cz - p.origin[2]);
            if (d < 0.0) { mask[t] = false; continue; }
        }
        if (clip.box && clip.box.active) {
            const b = clip.box;
            if (cx < b.lo[0] || cy < b.lo[1] || cz < b.lo[2] ||
                cx > b.hi[0] || cy > b.hi[1] || cz > b.hi[2]) { mask[t] = false; continue; }
        }
        if (clip.region !== undefined && clip.region !== null && clip.region !== "All") {
            if (Math.abs(regions[t] - Number(clip.region)) >= 0.5) { mask[t] = false; }
        }
    }
    return mask;
}

/** Triangle-cap ranking: drop the deepest triangles until the count fits
 *  `limit` (render3d.cap_triangles parity -- depth is the centroid projected
 *  on the toward-viewer direction; nearest survive). Returns {order, culled}:
 *  order lists kept triangle ids in ascending original order. */
export function capOrder(triCount, centroids, mask, limit, towardViewer) {
    const visible = [];
    for (let t = 0; t < triCount; t += 1) if (!mask || mask[t]) visible.push(t);
    if (visible.length <= limit) return { order: visible, culled: 0 };
    // depth [m]: positive toward the viewer; deepest (lowest) dropped first
    const scored = visible.map((t, i) => ({
        t, d: centroids[3 * t] * towardViewer[0]
           + centroids[3 * t + 1] * towardViewer[1]
           + centroids[3 * t + 2] * towardViewer[2],
    }));
    scored.sort((a, b) => b.d - a.d);                 // nearest first
    const kept = scored.slice(0, limit).map((s) => s.t);
    kept.sort((a, b) => a - b);                       // stable draw order
    return { order: kept, culled: visible.length - limit };
}
