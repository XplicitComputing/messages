// api -- fetch wrappers and binary blob parsers for the xc-viz backend.
//
// The Python side (xcviz.api) owns every layout convention; this module only
// mirrors them so typed-array views land zero-copy on GPU buffers. Blob
// layouts are documented in xcviz/api.py: geometry.bin is
// nodes f32[3N] | tris u32[3T] | centroids f32[3T] | regions i32[T], and
// cells.bin is conn u32[4C] | centroids f32[3C] (TET4 subset).

async function _json(path) {
    const r = await fetch(path);
    const body = await r.json().catch(() => null);
    if (!r.ok) throw new Error((body && body.error) || `${path} -> HTTP ${r.status}`);
    return body;
}

async function _buffer(path) {
    const r = await fetch(path);
    if (!r.ok) {
        let msg = `HTTP ${r.status}`;
        try { msg = (await r.json()).error || msg; } catch (_) { /* binary 4xx */ }
        throw new Error(msg);
    }
    return r.arrayBuffer();
}

const q = (params) => Object.entries(params)
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");

export const Api = {
    env: () => _json("/api/env"),
    demos: () => _json("/api/demos"),

    // POST /api/open with exactly one of system/geometry (backend contract)
    open: async (path, kind) => {
        const body = kind === "system" ? { system: path } : { geometry: path };
        const r = await fetch("/api/open", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        const out = await r.json().catch(() => null);
        if (!r.ok) throw new Error((out && out.error) || `open -> HTTP ${r.status}`);
        return out;
    },

    session: (sid) => _json(`/api/session/${sid}`),
    geometryBlob: (sid) => _buffer(`/api/session/${sid}/geometry.bin`),
    cellsBlob: (sid) => _buffer(`/api/session/${sid}/cells.bin`),
    frame: (sid, field, iteration) =>
        _buffer(`/api/session/${sid}/frame?${q({ field, iteration })}`),
    stats: (sid, field, iteration, component) =>
        _json(`/api/session/${sid}/stats?${q({ field, iteration, component })}`),
    ranges: (sid, field, component) =>
        _json(`/api/session/${sid}/ranges?${q({ field, component })}`),
    series: (sid, field, component) =>
        _json(`/api/session/${sid}/series?${q({ field, component })}`),
};

/** geometry.bin -> typed-array views (no copies; offsets per xcviz.api). */
export function parseGeometry(buf, geom) {
    if (geom.mode === "points") {
        return { mode: "points", nodes: new Float32Array(buf, 0, 3 * geom.n_nodes) };
    }
    const N = geom.n_nodes, T = geom.n_tris;
    let o = 0;
    const nodes = new Float32Array(buf, o, 3 * N); o += 12 * N;      // bytes [m]
    const tris = new Uint32Array(buf, o, 3 * T); o += 12 * T;
    const centroids = new Float32Array(buf, o, 3 * T); o += 12 * T;  // element centroid [m]
    const regions = new Int32Array(buf, o, T);
    return { mode: "surface", nodes, tris, centroids, regions };
}

/** cells.bin -> TET4 conn + centroids (layout per xcviz.api.cells_blob). */
export function parseCells(buf, nTet4) {
    const conn = new Uint32Array(buf, 0, 4 * nTet4);
    const centroids = new Float32Array(buf, 16 * nTet4, 3 * nTet4);   // [m]
    return { conn, centroids };
}

/** frame.bin -> interleaved FP32 values (N*C): the client-side precision of
 *  xcompute-client's Vector32 convention; statistics stay server-side f64. */
export function parseFrame(buf) {
    return new Float32Array(buf);
}
