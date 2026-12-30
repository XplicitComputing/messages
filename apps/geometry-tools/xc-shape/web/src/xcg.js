// .xcg export: serialize a ShapeDocument as a Messages::Topology protobuf
// (spatial.proto) whose implicit_shape carries the authoring tree. Hand-rolled
// wire encoding for exactly the fields used -- no generated JS bindings needed.
// Verified against protoc-generated Python bindings in tests/xcg_roundtrip.py.
import { KEYWORDS } from './schema.js';

const enc = new TextEncoder();
function varint(n) {
  const out = [];
  let v = BigInt(n);
  do { let b = Number(v & 0x7fn); v >>= 7n; if (v) b |= 0x80; out.push(b); } while (v);
  return Uint8Array.from(out);
}
const tag = (field, wire) => varint((field << 3) | wire);
const lenDelim = (field, payload) => {
  const head = new Uint8Array([...tag(field, 2), ...varint(payload.length)]);
  const out = new Uint8Array(head.length + payload.length);
  out.set(head); out.set(payload, head.length); return out;
};
const varintField = (field, n) => {
  const v = varint(n); const out = new Uint8Array(1 + v.length);
  out[0] = (field << 3); out.set(v, 1); return out; // field numbers < 16 here
};
const stringField = (field, s) => lenDelim(field, enc.encode(s));
const doubleField = (field, x) => {
  const buf = new ArrayBuffer(8); new DataView(buf).setFloat64(0, x, true);
  const head = new Uint8Array([tag(field, 1)[0]]);
  const out = new Uint8Array(head.length + 8); out.set(head); out.set(new Uint8Array(buf), head.length);
  return out;
};
const packedFloatField = (field, values) => {
  const buf = new ArrayBuffer(values.length * 4);
  const dv = new DataView(buf);
  values.forEach((v, i) => dv.setFloat32(i * 4, v, true));
  return lenDelim(field, new Uint8Array(buf));
};
const concat = (...parts) => {
  const total = parts.reduce((s, p) => s + p.length, 0);
  const out = new Uint8Array(total); let off = 0;
  for (const p of parts) { out.set(p, off); off += p.length; }
  return out;
};

function encodeShape(doc, id) {
  const n = doc.nodes.get(id);
  const kw = KEYWORDS[n.keyword];
  const params = [...n.params]; while (params.length < 12) params.push(0);
  return concat(
    ...n.children.map((c) => lenDelim(1, encodeShape(doc, c))), // dependencies
    varintField(2, kw.code),                                     // opcode
    varintField(3, 0),                                           // element_index
    doubleField(4, n.k ?? 0),                                    // value (scalar k)
    packedFloatField(5, params.slice(0, 12)),                    // params
    stringField(6, n.name),                                      // name
  );
}

// Serialize the whole document as a Messages::Topology (.xcg) byte array.
export function encodeXcg(doc) {
  if (!doc.rootId) throw new Error('encodeXcg: no root');
  return concat(
    stringField(1, 'xc-shape'),
    varintField(2, 0),   // type
    varintField(3, 3),   // ndim
    varintField(4, 0),   // basis
    stringField(7, 'exported from xc-shape'),
    lenDelim(14, encodeShape(doc, doc.rootId)), // implicit_shape
  );
}
