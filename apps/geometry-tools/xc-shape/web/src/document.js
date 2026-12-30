// Mutable named-DAG document model for xc-shape.
//
// This is the editor's source of truth (the C++ SDFTree is append-only with
// unstable indices -- fine for parsing, wrong for editing). Flattening is a
// pure derived function over this model; node ids are stable across edits.
import { KEYWORDS, isTransformOp } from './schema.js';

let nextId = 1;
export const newId = () => `n${nextId++}`;

export class ShapeDocument {
  constructor() {
    this.nodes = new Map(); // id -> {id, name, keyword, params: number[], k, children: string[]}
    this.rootId = null;
  }

  static empty() { return new ShapeDocument(); }

  addNode({ name, keyword, params = [], k = 0, children = [] }) {
    const kw = KEYWORDS[keyword];
    if (!kw) throw new Error(`unknown keyword '${keyword}'`);
    if (children.length !== kw.arity) throw new Error(`${keyword} needs ${kw.arity} child(ren), got ${children.length}`);
    for (const c of children) if (!this.nodes.has(c)) throw new Error(`unknown child id '${c}'`);
    const node = { id: newId(), name, keyword, params: [...params], k, children: [...children] };
    this.nodes.set(node.id, node);
    return node;
  }

  get(id) { return this.nodes.get(id); }
  root() { return this.rootId ? this.nodes.get(this.rootId) : null; }
  setRoot(id) {
    if (!this.nodes.has(id)) throw new Error(`unknown root id '${id}'`);
    this.rootId = id;
  }

  // Wrap `childId` in a new node of the given keyword, returning the wrapper.
  wrap(childId, keyword, { name, params = [], k = 0 } = {}) {
    const kw = KEYWORDS[keyword];
    if (!kw || kw.arity !== 1) throw new Error(`wrap needs a unary keyword, got '${keyword}'`);
    return this.addNode({ name: name ?? `${keyword}_${childId}`, keyword, params, k, children: [childId] });
  }

  // The node whose children include `id`, or null if `id` is the root.
  findParent(id) {
    for (const n of this.nodes.values())
      if (n.children.includes(id)) return n;
    return null;
  }

  // Point a parent's child slot from oldId to newId (re-parenting after a
  // wrap/insert, so the new node is reachable from the root).
  replaceChild(parentId, oldId, newId) {
    const parent = this.nodes.get(parentId);
    if (!parent) throw new Error(`unknown parent '${parentId}'`);
    const idx = parent.children.indexOf(oldId);
    if (idx < 0) throw new Error(`'${oldId}' is not a child of '${parent.name}'`);
    parent.children[idx] = newId;
  }

  // Insert a new primitive as a sibling of `anchorId` via union(anchor, new),
  // so it is always reachable from the root. Returns the new node.
  insertPrimitive(anchorId, keyword) {
    const kw = KEYWORDS[keyword];
    if (!kw || kw.kind !== 'primitive') throw new Error(`'${keyword}' is not a primitive`);
    const node = this.addNode({ name: keyword, keyword, params: (kw.fields ?? []).map((f) => f.def) });
    if (!this.rootId) { this.setRoot(node.id); return node; }
    const anchor = this.nodes.has(anchorId) ? anchorId : this.rootId;
    // Capture the parent BEFORE creating the join: afterwards findParent
    // would find the join itself (it now contains the anchor).
    const parent = this.findParent(anchor);
    const join = this.addNode({ name: `union_${this.nodes.get(anchor).name}`, keyword: 'union', children: [anchor, node.id] });
    if (parent) this.replaceChild(parent.id, anchor, join.id); else this.setRoot(join.id);
    return node;
  }

  // Combine `selectedId` under an operator keyword and re-parent the wrapper
  // into the selection's slot. Binary operators take the selection as left
  // child and a fresh default sphere as right child. Returns the wrapper.
  combine(selectedId, keyword) {
    const kw = KEYWORDS[keyword];
    if (!kw || kw.kind === 'primitive') throw new Error(`'${keyword}' is not an operator`);
    const target = this.nodes.get(selectedId);
    if (!target) throw new Error(`unknown node '${selectedId}'`);
    // Capture the parent BEFORE creating the wrapper (same reason as above).
    const parent = this.findParent(selectedId);
    let wrapper;
    if (kw.arity === 1) {
      const params = kw.nFixedParams !== undefined ? (kw.fields ?? []).map((f) => f.def) : [];
      wrapper = this.wrap(selectedId, keyword, { name: `${keyword}_${target.name}`, params });
    } else if (kw.arity === 2) {
      const other = this.addNode({ name: 'sphere', keyword: 'sphere', params: [0.4] });
      wrapper = this.addNode({ name: `${keyword}_${target.name}`, keyword, k: 0.05, children: [selectedId, other.id] });
    } else throw new Error(`'${keyword}' has unsupported arity ${kw.arity}`);
    if (parent) this.replaceChild(parent.id, selectedId, wrapper.id); else this.setRoot(wrapper.id);
    return wrapper;
  }

  // Remove a node, promoting a substitute into its slot: unary/binary nodes
  // promote their first child; leaves leave their sibling in place. Refuses
  // to delete the root or a branch whose removal would empty the document.
  removeNode(id) {
    const start = this.nodes.get(id);
    if (!start) throw new Error(`unknown node '${id}'`);
    if (id === this.rootId) throw new Error('cannot delete the root');
    // Pre-check: refuse only if removal would cascade all the way to the
    // root (every ancestor unary, so nothing would remain).
    let probe = start;
    while (probe.children.length <= 1) {
      const p = this.findParent(probe.id);
      if (!p) throw new Error('cannot delete: nothing would remain');
      if (p.children.length > 1) break; // a sibling remains -> safe
      probe = p;
    }
    let cur = start;
    while (true) {
      const parent = this.findParent(cur.id);
      if (!parent) throw new Error('cannot delete the root');
      if (cur.children.length >= 1) { this.replaceChild(parent.id, cur.id, cur.children[0]); break; }
      // Leaf (or emptied unary): remove it from its parent.
      const siblings = parent.children.filter((c) => c !== cur.id);
      this.nodes.delete(cur.id);
      if (siblings.length === 1) {
        // Binary parent: promote the sibling into the grandparent's slot
        // (or make it the root when the parent itself is the root).
        const gp = this.findParent(parent.id);
        if (!gp) { this.setRoot(siblings[0]); this.nodes.delete(parent.id); break; }
        this.replaceChild(gp.id, parent.id, siblings[0]);
        this.nodes.delete(parent.id);
        break;
      }
      if (siblings.length === 0) { parent.children = []; cur = parent; continue; } // unary parent now empty
      parent.children = siblings; break;
    }
    this.pruneUnreachable();
  }

  pruneUnreachable() {
    const keep = new Set();
    const visit = (id) => { if (keep.has(id)) return; keep.add(id); for (const c of this.nodes.get(id).children) visit(c); };
    if (this.rootId && this.nodes.has(this.rootId)) visit(this.rootId);
    for (const id of [...this.nodes.keys()]) if (!keep.has(id)) this.nodes.delete(id);
  }

  // Change a node's type in place. Only same kind + arity is allowed;
  // parameters reset to the new keyword's defaults (children and k kept).
  changeType(id, newKeyword) {
    const node = this.nodes.get(id); const kw = KEYWORDS[newKeyword];
    if (!node || !kw) throw new Error(`unknown node or keyword '${newKeyword}'`);
    const oldKw = KEYWORDS[node.keyword];
    if (oldKw.kind !== kw.kind || oldKw.arity !== kw.arity)
      throw new Error(`${newKeyword} (${kw.kind}, arity ${kw.arity}) does not match ${node.keyword} (${oldKw.kind}, arity ${oldKw.arity})`);
    node.keyword = newKeyword;
    if (kw.kind === 'primitive' || kw.nFixedParams !== undefined)
      node.params = (kw.fields ?? []).map((f) => f.def);
  }

  // Deep-copy the subtree rooted at `id`; returns the copy's root id.
  duplicate(id) {
    const src = this.nodes.get(id);
    if (!src) throw new Error(`unknown node '${id}'`);
    const children = src.children.map((c) => this.duplicate(c));
    return this.addNode({ name: `${src.name}_copy`, keyword: src.keyword, params: src.params, k: src.k, children }).id;
  }

  // Remove a node and its exclusive descendants; refuses to orphan the root.
  remove(id) {
    const node = this.nodes.get(id);
    if (!node) throw new Error(`unknown node '${id}'`);
    if (id === this.rootId) throw new Error('cannot delete the root');
    for (const n of this.nodes.values())
      if (n.children.includes(id)) throw new Error(`'${node.name}' is still used by '${n.name}'`);
    this.nodes.delete(id);
  }

  // Validate transform parameters the same way SDFTree::addTransform does.
  static validateTransform(keyword, params) {
    const kw = KEYWORDS[keyword];
    if (!kw || kw.nFixedParams === undefined) return;
    if (params.length !== kw.nFixedParams)
      throw new Error(`${keyword} takes exactly ${kw.nFixedParams} numeric parameters`);
    for (const v of params) if (!Number.isFinite(v)) throw new Error(`${keyword}: non-finite parameter`);
    if (keyword === 'rotate' && Math.hypot(params[0], params[1], params[2]) === 0)
      throw new Error('rotate axis must be non-zero');
    if ((keyword === 'scale' || keyword === 'transform') && params.slice(keyword === 'scale' ? 0 : 7, keyword === 'scale' ? 3 : 10).some((v) => v === 0))
      throw new Error(`${keyword} scale components must be non-zero`);
    if (keyword === 'transform' && Math.hypot(params[3], params[4], params[5], params[6]) === 0)
      throw new Error('transform quaternion must be non-zero');
  }

  // Normalize transform params on store (rotate axis / transform quat to unit).
  static normalizeTransform(keyword, params) {
    const p = [...params];
    if (keyword === 'rotate') {
      const len = Math.hypot(p[0], p[1], p[2]); if (len > 0) { p[0] /= len; p[1] /= len; p[2] /= len; }
    }
    if (keyword === 'transform') {
      const len = Math.hypot(p[3], p[4], p[5], p[6]); if (len > 0) { p[3] /= len; p[4] /= len; p[5] /= len; p[6] /= len; }
    }
    return p;
  }

  // Ancestor chain of `id` from the root down to (and including) the node.
  ancestors(id) {
    const path = [];
    const visit = (cur, seen) => {
      if (seen.has(cur)) throw new Error('cycle in document');
      seen.add(cur);
      const n = this.nodes.get(cur); if (!n) return false;
      if (cur === id) { path.push(n); return true; }
      for (const c of n.children) if (visit(c, seen)) { path.unshift(n); return true; }
      return false;
    };
    visit(this.rootId, new Set());
    return path;
  }
}
