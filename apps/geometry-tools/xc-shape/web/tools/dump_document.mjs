// Dump a .dx3 file as JSON: the authoring document plus its flat program.
// Used by tests/shape_roundtrip.py to verify XC-Messages Shape round-trips.
import { readFileSync } from 'node:fs';
import { parseDx3 } from '../src/dx3.js';
import { flatten } from '../src/flatten.js';
import { KEYWORDS } from '../src/schema.js';

const path = process.argv[2];
if (!path) { console.error('usage: dump_document.mjs <file.dx3>'); process.exit(2); }
const doc = parseDx3(readFileSync(path, 'utf8'));
console.log(JSON.stringify({
  document: {
    rootId: doc.rootId,
    nodes: [...doc.nodes.values()].map((n) => ({
      id: n.id, name: n.name, keyword: n.keyword, code: KEYWORDS[n.keyword].code,
      params: n.params, k: n.k, children: n.children,
    })),
  },
  flat: flatten(doc),
}));
