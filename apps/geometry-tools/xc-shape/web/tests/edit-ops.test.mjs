// Edit-operation tests: wrapped/added nodes must stay reachable from the
// root (the orphan bug), and the perspective projection must map near/far.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseDx3 } from '../src/dx3.js';
import { flatten } from '../src/flatten.js';
import { m4perspective, m4inverse, m4mul, m4identity } from '../src/renderer.js';

test('wrapping a non-root node re-parents it into the tree', () => {
  const doc = parseDx3('a = sphere 0.3\nb = sphere 0.2\nroot = union a b');
  const before = flatten(doc).nodeCount; // 3
  const wrapper = doc.wrap(doc.nodes.get('x')?.id ?? [...doc.nodes.values()][0].id, 'shell', { params: [] });
  // wrap() alone is an orphan until re-parented -- simulate the UI handler:
  const targetId = [...doc.nodes.values()][0].id;
  const parent = doc.findParent(targetId);
  assert.ok(parent, 'first node should have a parent');
  doc.replaceChild(parent.id, targetId, wrapper.id);
  assert.equal(flatten(doc).nodeCount, before + 1); // shell now reachable
});

test('adding as sibling of the selection stays reachable', () => {
  const doc = parseDx3('root = sphere 0.4');
  const anchor = doc.rootId;
  const fresh = doc.addNode({ name: 'torus', keyword: 'torus', params: [0.4, 0.05] });
  const join = doc.addNode({ name: 'union_root', keyword: 'union', children: [anchor, fresh.id] });
  doc.setRoot(join.id);
  assert.equal(flatten(doc).nodeCount, 3); // sphere + torus + union
});

test('insertPrimitive adds a reachable node of the requested type', () => {
  const doc = parseDx3('root = sphere 0.4');
  const added = doc.insertPrimitive(doc.rootId, 'torus');
  assert.equal(added.keyword, 'torus');
  assert.deepEqual(added.params, [0.4, 0.05]); // schema defaults for torus
  assert.equal(flatten(doc).nodeCount, 3);     // sphere + torus + union
});

test('combine re-parents unary and binary wrappers', () => {
  const doc = parseDx3('a = sphere 0.3\nb = sphere 0.2\nroot = union a b');
  const ids = [...doc.nodes.values()];
  const w1 = doc.combine(ids[0].id, 'shell');
  assert.equal(flatten(doc).nodeCount, 4); // shell reachable
  const w2 = doc.combine(w1.id, 'smooth_union');
  assert.equal(w2.children.length, 2);
  assert.equal(flatten(doc).nodeCount, 6); // + smooth_union + fresh sphere
});

test('removeNode promotes substitutes and prunes', () => {
  const doc = parseDx3('a = sphere 0.3\nb = sphere 0.2\nroot = union a b');
  const ids = [...doc.nodes.values()];
  doc.removeNode(ids[0].id); // leaf: sibling promoted to root
  assert.equal(doc.root().keyword, 'sphere');
  assert.equal(flatten(doc).nodeCount, 1);
  assert.ok([...doc.nodes.values()].some((n) => n.keyword === 'sphere' && n.params[0] === 0.2));
  assert.throws(() => doc.removeNode(doc.rootId), /root/);
});

test('removeNode cascades through emptied unary parents', () => {
  const doc = parseDx3('a = sphere 0.3\nb = sphere 0.2\nroot = union (shell a) b');
  const leaf = [...doc.nodes.values()].find((n) => n.keyword === 'sphere' && n.params[0] === 0.3);
  doc.removeNode(leaf.id); // shell empties -> sibling promoted to root
  assert.equal(doc.root().keyword, 'sphere');
  assert.equal(flatten(doc).nodeCount, 1);
});

test('changeType keeps children and resets params', () => {
  const doc = parseDx3('root = sphere 0.4');
  doc.changeType(doc.rootId, 'cuboid');
  assert.equal(doc.root().keyword, 'cuboid');
  assert.deepEqual(doc.root().params, [0.3, 0.3, 0.3]);
  assert.throws(() => doc.changeType(doc.rootId, 'union'), /does not match/);
});

test('flatten with rootOverride renders only the selected subtree', () => {
  const doc = parseDx3('a = sphere 0.3\nb = sphere 0.2\nroot = union a b');
  const leafId = [...doc.nodes.values()][0].id;
  assert.equal(flatten(doc, 204, leafId).nodeCount, 1);
  assert.equal(flatten(doc).nodeCount, 3);
});

test('perspective maps near/far planes to NDC z = -1 / +1', () => {
  const m = m4perspective(50, 1, 0.1, 100);
  const apply = (v) => [
    m[0] * v[0] + m[4] * v[1] + m[8] * v[2] + m[12] * v[3],
    m[1] * v[0] + m[5] * v[1] + m[9] * v[2] + m[13] * v[3],
    m[2] * v[0] + m[6] * v[1] + m[10] * v[2] + m[14] * v[3],
    m[3] * v[0] + m[7] * v[1] + m[11] * v[2] + m[15] * v[3]];
  const near = apply([0, 0, -0.1, 1]); assert.ok(Math.abs(near[2] / near[3] + 1) < 1e-6);
  const far = apply([0, 0, -100, 1]); assert.ok(Math.abs(far[2] / far[3] - 1) < 1e-6);
  const back = m4mul(m4inverse(m), m);
  for (let i = 0; i < 16; i++) assert.ok(Math.abs(back[i] - m4identity()[i]) < 1e-5, `element ${i}`);
});
