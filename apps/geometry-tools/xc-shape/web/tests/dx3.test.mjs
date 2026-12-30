// .dx3 parser/writer tests: all shipped shapes parse, transforms validate,
// and writeDx3 round-trips to an identical flat program.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { parseDx3, writeDx3 } from '../src/dx3.js';
import { flatten } from '../src/flatten.js';

const shapesDir = fileURLToPath(new URL('../../shapes/', import.meta.url));

test('all shipped .dx3 shapes parse and flatten', () => {
  const files = readdirSync(shapesDir).filter((f) => f.endsWith('.dx3')).sort();
  assert.ok(files.length >= 7, `expected >= 7 shapes, got ${files.join(',')}`);
  for (const f of files) {
    const doc = parseDx3(readFileSync(shapesDir + f, 'utf8'));
    const prog = flatten(doc);
    assert.ok(prog.nodeCount > 0, `${f}: empty program`);
    console.log(`  ${f}: ${prog.nodeCount} nodes`);
  }
});

test('writeDx3 round-trips to an identical flat program', () => {
  for (const f of readdirSync(shapesDir).filter((x) => x.endsWith('.dx3'))) {
    const doc = parseDx3(readFileSync(shapesDir + f, 'utf8'));
    const again = parseDx3(writeDx3(doc));
    assert.deepEqual(flatten(again), flatten(doc), `${f}: round-trip mismatch`);
  }
});

test('transform parsing and validation', () => {
  assert.equal(parseDx3('root = translate 0.5 -0.2 0.1 (sphere 0.25)').nodes.size, 2);
  assert.throws(() => parseDx3('root = scale 1 0 1 (sphere 0.3)'), /non-zero/);
  assert.throws(() => parseDx3('root = rotate 0 0 0 1.0 0 0 0 (sphere 0.3)'), /non-zero/);
  assert.throws(() => parseDx3('root = translate 0.5 0.5 (sphere 0.3)'), /exactly 3/);
  assert.throws(() => parseDx3('root = frobnicate 1 (sphere 0.3)'), /unknown symbol/);
});
