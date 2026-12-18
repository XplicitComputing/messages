// slab -- cell-slice overlay geometry (whole TET4s in a thin Z band).
//
// Port of render3d.cell_slab_surface: every kept tetrahedron contributes its
// four faces, drawn with element edges so the interior discretization reads
// in cross-section -- the boundary skin alone cannot show it. The band is
// mid-height +/- slab_half_thickness_m along Z (desktop parity: a fixed thin
// band; the checkbox toggles it, no thickness control existed).

const TET4_FACES = [[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]];
const TET4_EDGES = [[0, 1], [0, 2], [0, 3], [1, 2], [1, 3], [2, 3]];

/** Select + expand the slab. Pure typed-array math; GL-agnostic.
 *  nodes         Float32Array(3N)   node coordinates [m]
 *  conn          Uint32Array(4C)    TET4 connectivity (cells.bin)
 *  cellCentroids Float32Array(3C)   cell centroids [m]
 *  returns {nodeTris, positions, edges, nCells}: F = kept cells * 4 faces,
 *  E = kept cells * 6 element edges. */
export function buildSlab(nodes, conn, cellCentroids, zMid, halfThickness) {
    const nCells = conn.length / 4;
    const keep = [];
    for (let c = 0; c < nCells; c += 1) {
        const z = cellCentroids[3 * c + 2];               // [m] along the slab axis
        if (Math.abs(z - zMid) <= halfThickness) keep.push(c);
    }
    const nodeTris = new Uint32Array(keep.length * 12);   // 4 faces x 3 verts per cell
    const positions = new Float32Array(keep.length * 36); // 4 faces x 3 verts x xyz
    const edges = new Float32Array(keep.length * 36);     // 6 edges x 2 ends x xyz
    let ft = 0, fe = 0;
    for (const c of keep) {
        for (let f = 0; f < 4; f += 1) {
            const face = TET4_FACES[f];
            for (let k = 0; k < 3; k += 1) {
                const nodeIdx = conn[4 * c + face[k]];
                nodeTris[ft + k] = nodeIdx;
                positions.set(nodes.subarray(3 * nodeIdx, 3 * nodeIdx + 3), ft * 3 + k * 3);
            }
            ft += 3;
        }
        for (let e = 0; e < 6; e += 1) {
            const [a, b] = TET4_EDGES[e];
            const na = conn[4 * c + a], nb = conn[4 * c + b];
            edges.set(nodes.subarray(3 * na, 3 * na + 3), fe);
            edges.set(nodes.subarray(3 * nb, 3 * nb + 3), fe + 3);
            fe += 6;
        }
    }
    return { nodeTris: nodeTris.subarray(0, ft), positions: positions.subarray(0, ft * 3),
             edges: edges.subarray(0, fe), nCells: keep.length };
}
