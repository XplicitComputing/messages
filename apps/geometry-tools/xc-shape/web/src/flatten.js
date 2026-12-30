// Flatten a ShapeDocument into the GPU flat program + std140 pack().
// Mirrors common/sdf_tree.hpp exactly: post-order (children before parents,
// root last), shared subtrees emitted once, 12 param floats per node.
import { KEYWORDS, isTransformOp } from './schema.js';
import { ShapeDocument } from './document.js';

const PARAMS_PER_NODE = 4; // vec3 slots

// `rootOverride` renders only the selected subtree (isolate view).
export function flatten(doc, maxNodes = 204, rootOverride = null) {
  const rootId = rootOverride ?? doc.rootId;
  if (!rootId || !doc.nodes.has(rootId)) throw new Error('flatten: no valid root');
  const nodes = [];      // {op, left, right, k}
  const params = [];     // 12 floats per node
  const emitted = new Map(); // doc id -> flat index (DAG dedup)

  const emit = (id) => {
    if (emitted.has(id)) return emitted.get(id);
    const n = doc.nodes.get(id);
    if (!n) throw new Error(`flatten: unknown node '${id}'`);
    const kw = KEYWORDS[n.keyword];
    let p = [...n.params];
    if (kw.nFixedParams !== undefined) {
      ShapeDocument.validateTransform(n.keyword, p);
      p = ShapeDocument.normalizeTransform(n.keyword, p);
    }
    const left = n.children.length > 0 ? emit(n.children[0]) : -1;
    const right = n.children.length > 1 ? emit(n.children[1]) : -1;
    const flatIndex = nodes.length;
    emitted.set(id, flatIndex);
    nodes.push({ op: kw.code, left: Math.max(left, 0), right: Math.max(right, 0), k: n.k });
    for (let i = 0; i < 12; i++) params.push(p[i] ?? 0);
    return flatIndex;
  };

  emit(rootId);
  if (nodes.length > maxNodes) throw new Error(`flatten: ${nodes.length} nodes exceeds budget ${maxNodes}`);
  return { nodes, params, nodeCount: nodes.length };
}

// Pack a flat program into the std140 NodeBlock byte layout (80 bytes/node):
//   uvec4 nodes[MAX]    @ 0            (x:op y:left z:right w:k bitcast)
//   vec3  params[4*MAX] @ 16*MAX       (std140: each vec3 occupies 16 bytes)
// Byte-identical to SDF::FlatProgram::pack() in common/sdf_tree.hpp.
export function pack(program, maxNodes) {
  const nodeBytes = 16, paramBytes = 16;
  const nodesRegion = nodeBytes * maxNodes;
  const paramsRegion = paramBytes * PARAMS_PER_NODE * maxNodes;
  const buf = new ArrayBuffer(nodesRegion + paramsRegion);
  const view = new DataView(buf); // little-endian host layout, as in C++
  program.nodes.forEach((n, i) => {
    const off = i * nodeBytes;
    view.setUint32(off, n.op, true);
    view.setUint32(off + 4, n.left, true);
    view.setUint32(off + 8, n.right, true);
    view.setFloat32(off + 12, n.k, true);
  });
  program.params.forEach((v, i) => {
    const dst = nodesRegion + Math.floor(i / 3) * paramBytes + (i % 3) * 4;
    view.setFloat32(dst, v, true);
  });
  return new Uint8Array(buf);
}
