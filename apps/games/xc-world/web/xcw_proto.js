// xcw_proto.js -- minimal protobuf wire codec for the XC-Messages subset xc-world uses.
//
// Why hand-rolled: the repo's generated JavaScript bindings are CommonJS, which cannot be
// loaded from a file:// page without bundling (noted in apps/simulation/xc-testbed).
// This module implements just enough of the proto3 wire format for Topology/Shape/
// Elements/Vector64/Record64/Extrema/GridControl/MeshControl/Revision, and is parity-tested
// against google.protobuf (python) in tests/codec_roundtrip: python writes -> JS reads ->
// JS re-writes -> python parses; trees must compare equal.
//
// Field numbers mirror schema/*.proto verbatim. Unknown fields are skipped on read and
// dropped on write (documented limitation: this codec round-trips the xc-world subset).
(function (global) {
  "use strict";

  // ---- varint / wire primitives -------------------------------------------
  // Accumulation uses *53-bit-exact* arithmetic (multiply/divide), never <<, because JS
  // bitwise operators wrap at 32 bits. Exact for all values < 2^53 -- ample for the
  // uint32 fields and small u64 revisions this codec carries.
  function readVarint(buf, pos) {
    let result = 0, shift = 0, byte;
    do {
      if (pos >= buf.length) throw new Error("varint truncated");
      byte = buf[pos++];
      result += (byte & 0x7f) * Math.pow(2, shift);
      shift += 7;
    } while (byte >= 0x80 && shift <= 63);
    return [result, pos];
  }

  function writeVarint(out, value) {
    let v = Math.floor(value);
    if (v < 0) throw new Error("negative varint not supported by this codec subset");
    while (v >= 0x80) { out.push((v % 128) | 0x80); v = Math.floor(v / 128); }
    out.push(v);
  }

  function tag(field, wireType) { return (field << 3) | wireType; }

  function pushLD(out, field, bytes) {
    writeVarint(out, tag(field, 2));
    writeVarint(out, bytes.length);
    for (let i = 0; i < bytes.length; i++) out.push(bytes[i]);
  }

  function readDoubleLE(buf, pos) {
    const dv = new DataView(buf.buffer, buf.byteOffset + pos, 8);
    return [dv.getFloat64(0, true), pos + 8];
  }

  function pushDoubles(out, field, arr) {
    const bytes = new Uint8Array(arr.length * 8);
    const dv = new DataView(bytes.buffer);
    for (let i = 0; i < arr.length; i++) dv.setFloat64(i * 8, arr[i], true);
    pushLD(out, field, bytes);
  }

  function pushUint32Packed(out, field, arr) {
    const bytes = [];
    for (const v of arr) writeVarint(bytes, v >>> 0);
    pushLD(out, field, Uint8Array.from(bytes));
  }

  // ---- reader ---------------------------------------------------------------
  function parseMessage(buf, pos, end, schema) {
    const obj = {};
    while (pos < end) {
      let t;
      [t, pos] = readVarint(buf, pos);
      const field = t >>> 3, wt = t & 7;
      const def = schema[field];
      if (!def) { pos = skipField(buf, pos, wt); continue; }
      switch (wt) {
        case 0: { // varint
          let v;
          [v, pos] = readVarint(buf, pos);
          if (def.kind === "double") obj[def.name] = v;   // not used in subset
          else if (def.kind === "bool") obj[def.name] = !!v;
          else if (def.repeated) { (obj[def.name] = obj[def.name] || []).push(v); }
          else obj[def.name] = v;
          break;
        }
        case 1: { // fixed64
          const [d, np] = readDoubleLE(buf, pos);
          pos = np;
          if (def.repeated) { (obj[def.name] = obj[def.name] || []).push(d); }
          else obj[def.name] = d;
          break;
        }
        case 2: { // length-delimited
          let len;
          [len, pos] = readVarint(buf, pos);
          const sub = buf.subarray(pos, pos + len);
          pos += len;
          if (def.kind === "bytes") obj[def.name] = sub;
          else if (def.kind === "string") {
            const s = new TextDecoder().decode(sub);
            if (def.repeated) { (obj[def.name] = obj[def.name] || []).push(s); }
            else obj[def.name] = s;
          } else if (def.kind === "msg") {
            const m = parseMessage(sub, 0, sub.length, def.schema);
            if (def.repeated) { (obj[def.name] = obj[def.name] || []).push(m); }
            else obj[def.name] = m;
          } else if (def.kind === "double") {
            const dv = new DataView(sub.buffer, sub.byteOffset, sub.length);
            for (let i = 0; i + 8 <= sub.length; i += 8) {
              (obj[def.name] = obj[def.name] || []).push(dv.getFloat64(i, true));
            }
          } else if (def.kind === "uint32") {
            let p = 0;
            while (p < sub.length) { let v; [v, p] = readVarint(sub, p);
              (obj[def.name] = obj[def.name] || []).push(v >>> 0); }
          } else if (def.kind === "int32") {
            let p = 0;
            while (p < sub.length) { let v; [v, p] = readVarint(sub, p);
              // sign-extend 64-bit varints to JS number (ids are small in practice)
              (obj[def.name] = obj[def.name] || []).push(v | 0); }
          }
          break;
        }
        case 5: { pos += 4; break; } // fixed32: skip
        default: throw new Error("unsupported wire type " + wt);
      }
    }
    return obj;
  }

  function skipField(buf, pos, wt) {
    if (wt === 0) { while (buf[pos] >= 0x80) pos++; return pos + 1; }
    if (wt === 1) return pos + 8;
    if (wt === 2) { let len; [len, pos] = readVarint(buf, pos); return pos + len; }
    if (wt === 5) return pos + 4;
    throw new Error("cannot skip wire type " + wt);
  }

  // ---- schemas ---------------------------------------------------------------
  const REV_SCHEMA = { 1: { name: "major_rev", kind: "uint32" },
                       2: { name: "minor_rev", kind: "uint32" } };
  const SHAPE_SCHEMA = {
    1: { name: "dependencies", kind: "msg", repeated: true, schema: null }, // filled below
    2: { name: "opcode", kind: "uint32" },
    3: { name: "element_index", kind: "uint32" },
    4: { name: "value", kind: "double" }
  };
  const ELEMENTS_SCHEMA = {
    1: { name: "element_indices", kind: "uint32", repeated: true },
    2: { name: "element_types", kind: "uint32", repeated: true },
    3: { name: "element_ids", kind: "int32", repeated: true },
    4: { name: "node_indices", kind: "uint32", repeated: true },
    10: { name: "element_centers", kind: "double", repeated: true },
    11: { name: "element_measures", kind: "double", repeated: true }
  };
  const VECTOR64_SCHEMA = {
    1: { name: "name", kind: "string" },
    2: { name: "components", kind: "uint32" },
    3: { name: "interleaved", kind: "bool" },
    5: { name: "units", kind: "string" },
    6: { name: "comment", kind: "string" },
    9: { name: "offset", kind: "uint32" },
    10: { name: "values", kind: "double", repeated: true },
    11: { name: "size_hint", kind: "uint32", repeated: true }
  };
  const RECORD64_SCHEMA = {
    1: { name: "name", kind: "string" },
    8: { name: "length_units", kind: "uint32" },
    10: { name: "data", kind: "msg", repeated: true, schema: VECTOR64_SCHEMA }
  };
  const EXTREMA_SCHEMA = {
    1: { name: "dims", kind: "uint32" },
    2: { name: "min", kind: "double", repeated: true },
    3: { name: "max", kind: "double", repeated: true },
    4: { name: "is_set", kind: "bool" },
    5: { name: "coordinate_space", kind: "uint32" }
  };
  const GRID_SCHEMA = { 8: { name: "length_units", kind: "uint32" },
                        10: { name: "bounds", kind: "msg", schema: EXTREMA_SCHEMA } };
  const MESH_SCHEMA = { 10: { name: "bounds", kind: "msg", schema: EXTREMA_SCHEMA },
                        11: { name: "length_units", kind: "uint32" } };
  SHAPE_SCHEMA[1].schema = SHAPE_SCHEMA; // recursive
  const TOPOLOGY_SCHEMA = {
    1: { name: "name", kind: "string" },
    2: { name: "type", kind: "uint32" },
    3: { name: "ndim", kind: "uint32" },
    4: { name: "basis", kind: "uint32" },
    5: { name: "filename", kind: "string" },
    6: { name: "revision", kind: "msg", schema: REV_SCHEMA },
    7: { name: "info", kind: "string" },
    10: { name: "nodes", kind: "msg", schema: ELEMENTS_SCHEMA },
    14: { name: "implicit_shape", kind: "msg", schema: SHAPE_SCHEMA },
    15: { name: "data", kind: "msg", schema: RECORD64_SCHEMA },
    20: { name: "grid_control", kind: "msg", schema: GRID_SCHEMA },
    21: { name: "mesh_control", kind: "msg", schema: MESH_SCHEMA }
  };

  function parseTopology(bytes) {
    const buf = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    return parseMessage(buf, 0, buf.length, TOPOLOGY_SCHEMA);
  }
  function parseVector64(bytes) {
    const buf = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    return parseMessage(buf, 0, buf.length, VECTOR64_SCHEMA);
  }

  // ---- writer ------------------------------------------------------------------
  function writeShape(out, s) {
    for (const d of (s.dependencies || [])) pushLD(out, 1, encodeShape(d));
    if (s.opcode) { writeVarint(out, tag(2, 0)); writeVarint(out, s.opcode >>> 0); }
    if (s.element_index) { writeVarint(out, tag(3, 0)); writeVarint(out, s.element_index >>> 0); }
    if (s.value !== undefined && s.value !== 0) {
      writeVarint(out, tag(4, 1));
      const dv = new DataView(new ArrayBuffer(8));
      dv.setFloat64(0, s.value, true);
      for (let i = 0; i < 8; i++) out.push(dv.getUint8(i));
    }
  }
  function encodeShape(s) { const o = []; writeShape(o, s); return Uint8Array.from(o); }

  function pushString(out, field, str) {
    if (!str) return;
    const bytes = new TextEncoder().encode(str);
    pushLD(out, field, bytes);
  }

  function writeVector64(vec) {
    const out = [];
    pushString(out, 1, vec.name);
    if (vec.components) { writeVarint(out, tag(2, 0)); writeVarint(out, vec.components >>> 0); }
    if (vec.interleaved) { writeVarint(out, tag(3, 0)); out.push(1); }
    pushString(out, 5, vec.units);
    pushString(out, 6, vec.comment);
    if (vec.values && vec.values.length) pushDoubles(out, 10, vec.values);
    if (vec.size_hint && vec.size_hint.length) pushUint32Packed(out, 11, vec.size_hint);
    return Uint8Array.from(out);
  }

  function writeTopology(topo) {
    const out = [];
    pushString(out, 1, topo.name);
    if (topo.ndim) { writeVarint(out, tag(3, 0)); writeVarint(out, topo.ndim >>> 0); }
    pushString(out, 7, topo.info);
    if (topo.revision && (topo.revision.major_rev || topo.revision.minor_rev)) {
      const rev = [];
      if (topo.revision.major_rev) { writeVarint(rev, tag(1, 0)); writeVarint(rev, topo.revision.major_rev); }
      if (topo.revision.minor_rev) { writeVarint(rev, tag(2, 0)); writeVarint(rev, topo.revision.minor_rev); }
      pushLD(out, 6, Uint8Array.from(rev));
    }
    if (topo.nodes && ((topo.nodes.element_types || []).length ||
                       (topo.nodes.element_centers || []).length)) {
      const ne = [];
      if (topo.nodes.element_types) pushUint32Packed(ne, 2, topo.nodes.element_types);
      if (topo.nodes.element_ids) pushUint32Packed(ne, 3, topo.nodes.element_ids.map(v => v >>> 0));
      if (topo.nodes.element_centers) pushDoubles(ne, 10, topo.nodes.element_centers);
      pushLD(out, 10, Uint8Array.from(ne));
    }
    if (topo.implicit_shape) pushLD(out, 14, encodeShape(topo.implicit_shape));
    if (topo.data && (topo.data.data || []).length) {
      const re = [];
      pushString(re, 1, topo.data.name);
      for (const vec of topo.data.data) pushLD(re, 10, writeVector64(vec));
      pushLD(out, 15, Uint8Array.from(re));
    }
    // grid_control / mesh_control are MESSAGES: their bounds live one level down at
    // field 10 (GridControl.bounds / MeshControl.bounds). Emitting the Extrema payload
    // directly as the control's content produces wire-corrupt bytes -- caught by
    // tests/_codec_check.py against google.protobuf.
    if (topo.grid_control && topo.grid_control.bounds) {
      const ge = [];
      if (topo.grid_control.length_units) { writeVarint(ge, tag(8, 0)); writeVarint(ge, topo.grid_control.length_units); }
      const ext = [];
      pushExtrema(ext, topo.grid_control.bounds);
      pushLD(ge, 10, Uint8Array.from(ext));
      pushLD(out, 20, Uint8Array.from(ge));
    }
    if (topo.mesh_control && topo.mesh_control.bounds) {
      const me = [];
      const extm = [];
      pushExtrema(extm, topo.mesh_control.bounds);
      pushLD(me, 10, Uint8Array.from(extm));
      if (topo.mesh_control.length_units) { writeVarint(me, tag(11, 0)); writeVarint(me, topo.mesh_control.length_units); }
      pushLD(out, 21, Uint8Array.from(me));
    }
    return Uint8Array.from(out);
  }

  function pushExtrema(out, ext) {
    if (ext.dims) { writeVarint(out, tag(1, 0)); writeVarint(out, ext.dims >>> 0); }
    if (ext.min && ext.min.length) pushDoubles(out, 2, ext.min);
    if (ext.max && ext.max.length) pushDoubles(out, 3, ext.max);
    if (ext.is_set) { writeVarint(out, tag(4, 0)); out.push(1); }
    if (ext.coordinate_space) { writeVarint(out, tag(5, 0)); writeVarint(out, ext.coordinate_space >>> 0); }
  }

  global.XCWPROTO = { parseTopology, parseVector64, writeTopology, writeVector64,
                      encodeShape };
})(typeof window !== "undefined" ? window : globalThis);
