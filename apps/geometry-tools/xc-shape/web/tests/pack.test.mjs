// Byte-exact std140 pack() checks, mirroring tests/pack_test.cpp.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { flatten, pack } from '../src/flatten.js';
import { ShapeDocument } from '../src/document.js';

test('pack layout matches C++ FlatProgram::pack', () => {
  const doc = new ShapeDocument();
  const a = doc.addNode({ name: 'a', keyword: 'sphere', params: [0.5, 0.1, 0.2] });
  const b = doc.addNode({ name: 'b', keyword: 'cuboid', params: [1, 2, 3] });
  const root = doc.addNode({ name: 'root', keyword: 'union', children: [a.id, b.id], k: 0.25 });
  doc.setRoot(root.id);
  const prog = flatten(doc);
  assert.equal(prog.nodes.length, 3);
  assert.equal(prog.params.length, 36); // 12 floats/node
  const blk = pack(prog, 8);
  assert.equal(blk.length, 80 * 8);
  const dv = new DataView(blk.buffer, blk.byteOffset, blk.byteLength);
  assert.equal(dv.getUint32(0, true), 60);        // node0.op = SPHERE2
  assert.equal(dv.getUint32(16, true), 50);       // node1.op = CUBOID2
  assert.equal(dv.getUint32(32, true), 160);      // node2.op = UNION
  assert.equal(dv.getUint32(36, true), 0);        // left
  assert.equal(dv.getUint32(40, true), 1);        // right
  const P = 16 * 8;
  // float32 storage: compare against Math.fround of the source values
  assert.equal(dv.getFloat32(P + 0, true), Math.fround(0.5));
  assert.equal(dv.getFloat32(P + 4, true), Math.fround(0.1));
  assert.equal(dv.getFloat32(P + 8, true), Math.fround(0.2));
  // node1 params are flat idx 12..23 -> vec3 slots 4..7 (slot4 = P+64)
  assert.equal(dv.getFloat32(P + 64, true), 1);
  assert.equal(dv.getFloat32(P + 68, true), 2);
  assert.equal(dv.getFloat32(P + 72, true), 3);
  assert.equal(blk[P + 12], 0); // vec3 pad bytes zero
});

test('flatten dedups shared subtrees (DAG)', () => {
  const doc = new ShapeDocument();
  const s = doc.addNode({ name: 's', keyword: 'sphere', params: [0.4] });
  const root = doc.addNode({ name: 'root', keyword: 'union', children: [s.id, s.id] });
  doc.setRoot(root.id);
  assert.equal(flatten(doc).nodes.length, 2); // sphere emitted once
});
