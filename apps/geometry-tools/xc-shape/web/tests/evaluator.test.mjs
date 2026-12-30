// Reference-evaluator parity with tests/transform_test.cpp (analytic checks).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseDx3 } from '../src/dx3.js';
import { evaluate } from '../src/evaluator.js';

const near = (a, b) => Math.abs(a - b) < 1e-5;

test('translate(sphere) is analytic', () => {
  const doc = parseDx3('root = translate 0.3 -0.2 0.1 (sphere 0.4)');
  assert.ok(near(evaluate(doc, doc.rootId, [0.3, -0.2, 0.1]), -0.4));
  assert.ok(near(evaluate(doc, doc.rootId, [0.7, -0.2, 0.1]), 0));
});

test('rotate(translate(sphere)) by +90 deg about z', () => {
  const doc = parseDx3('root = rotate 0 0 1 1.57079633 0 0 0 (translate 0.5 0 0 (sphere 0.25))');
  assert.ok(near(evaluate(doc, doc.rootId, [0, 0.5, 0]), -0.25));
  assert.ok(near(evaluate(doc, doc.rootId, [0, 0.75, 0]), 0));
});

test('non-uniform scale: axis surface points exact', () => {
  const doc = parseDx3('root = scale 1 2 1 (sphere 0.3)');
  assert.ok(near(evaluate(doc, doc.rootId, [0.3, 0, 0]), 0));
  assert.ok(near(evaluate(doc, doc.rootId, [0, 0.6, 0]), 0));
});

test('uniform scale is exact everywhere', () => {
  const doc = parseDx3('root = scale 2 2 2 (sphere 0.3)');
  assert.ok(near(evaluate(doc, doc.rootId, [1.2, 0, 0]), 0.6));
});
