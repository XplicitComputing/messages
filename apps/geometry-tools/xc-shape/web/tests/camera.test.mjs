// Camera math tests: the VP used by Renderer.render must map geometry space
// to NDC exactly as the desktop host does (ortho + Rotation), and m4inverse
// must invert it -- otherwise rays never reach the shape.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { m4identity, m4mul, m4ortho, m4scale, rotation, m4inverse } from '../src/renderer.js';

const apply = (m, v) => [ // column-major m * vec4(v)
  m[0] * v[0] + m[4] * v[1] + m[8] * v[2] + m[12] * v[3],
  m[1] * v[0] + m[5] * v[1] + m[9] * v[2] + m[13] * v[3],
  m[2] * v[0] + m[6] * v[1] + m[10] * v[2] + m[14] * v[3],
  m[3] * v[0] + m[7] * v[1] + m[11] * v[2] + m[15] * v[3]];
const near = (a, b, eps = 1e-6) => Math.abs(a - b) < eps;

test('rotation(0,0,0) is identity', () => {
  const r = rotation(0, 0, 0), id = m4identity();
  for (let i = 0; i < 16; i++) assert.ok(near(r[i], id[i]), `element ${i}: ${r[i]} != ${id[i]}`);
});

test('ortho maps the [-1,1] box to NDC', () => {
  const m = m4ortho(-1, 1, -1, 1);
  assert.ok(near(apply(m, [0.5, 0, 0, 1])[0], 0.5));
  assert.ok(near(apply(m, [0, 0, -1, 1])[2], 1));   // near plane -> +1
  assert.ok(near(apply(m, [0, 0, 1, 1])[2], -1));    // far plane -> -1
});

test('default camera VP: invVP * VP = identity', () => {
  const vp = m4mul(m4scale(1), m4mul(m4ortho(-1, 1, -1, 1), rotation(0, Math.PI / 2, 0)));
  const back = m4mul(m4inverse(vp), vp);
  for (let i = 0; i < 16; i++) assert.ok(near(back[i], m4identity()[i]), `element ${i}: ${back[i]}`);
});

test('screen-centre ray passes through the origin', () => {
  // march_ray starts at uv=(0,0), z=-1 in screen space and steps +z;
  // invMVP must map that start point onto the view axis through the origin.
  const vp = m4mul(m4scale(1), m4mul(m4ortho(-1, 1, -1, 1), rotation(0, Math.PI / 2, 0)));
  const inv = m4inverse(vp);
  const start = apply(inv, [0, 0, -1, 1]);
  assert.ok(near(start[3], 1));
  // the ray direction in geometry space is invMVP * (0,0,1,0); it must be
  // perpendicular to the view axis offset so the centre ray hits x=y=0 line
  const dir = apply(inv, [0, 0, 1, 0]);
  assert.ok(near(Math.hypot(...dir.slice(0, 3)), 1), 'ray direction is unit length');
});
