// Drift check: web/src/schema.js must agree with common/sdf_text.hpp's
// keyword table (code, kind, arity, nFixedParams) and common/sdf.hpp codes.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { KEYWORDS, OP } from '../src/schema.js';

const root = fileURLToPath(new URL('../..', import.meta.url));
const textHpp = readFileSync(root + 'common/sdf_text.hpp', 'utf8');
const sdfHpp = readFileSync(root + 'common/sdf.hpp', 'utf8');

test('keyword table matches common/sdf_text.hpp', () => {
  const entryRe = /\{"([a-z_]+)",\s*\{(\w+),\s*KwKind::(\w+),\s*(\d+)(?:,\s*(\d+))?\}\}/g;
  let m; const seen = new Set();
  while ((m = entryRe.exec(textHpp))) {
    const [, name, codeName, kind, arity, nFixed] = m;
    seen.add(name);
    const kw = KEYWORDS[name];
    assert.ok(kw, `schema.js missing keyword '${name}'`);
    assert.equal(kw.code, OP[codeName], `${name}: code ${kw.code} != ${codeName}=${OP[codeName]}`);
    assert.equal(kw.kind, kind.toLowerCase(), `${name}: kind`);
    assert.equal(kw.arity, Number(arity), `${name}: arity`);
    assert.equal(kw.nFixedParams ?? -1, nFixed === undefined ? -1 : Number(nFixed), `${name}: nFixedParams`);
  }
  for (const name of Object.keys(KEYWORDS)) assert.ok(seen.has(name), `sdf_text.hpp missing keyword '${name}'`);
});

test('op codes match common/sdf.hpp', () => {
  const enumRe = /(\w+)\s*=\s*(\d+)u/g;
  let m; const seen = new Set();
  while ((m = enumRe.exec(sdfHpp))) {
    if (m[1] in OP) { seen.add(m[1]); assert.equal(OP[m[1]], Number(m[2]), `${m[1]} code drift`); }
  }
  for (const name of Object.keys(OP)) assert.ok(seen.has(name), `sdf.hpp missing ${name}`);
});
