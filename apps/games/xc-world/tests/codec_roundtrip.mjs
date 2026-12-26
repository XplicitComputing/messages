// codec_roundtrip.mjs -- read a python-written .xcg with the hand-rolled browser wire
// codec and re-emit it; tests/_codec_check.py then compares both parses semantically.
import fs from "node:fs";
const root = new URL("..", import.meta.url).pathname;
(0, eval)(fs.readFileSync(root + "web/xcw_proto.js", "utf8"));

const [inp, outp] = process.argv.slice(2);
if (!inp || !outp) { console.error("usage: codec_roundtrip.mjs <in.xcg> <out.xcg>"); process.exit(2); }
const bytes = new Uint8Array(fs.readFileSync(inp));
const topo = XCWPROTO.parseTopology(bytes);
const leaves = (topo.nodes.element_types || []).length;
fs.writeFileSync(outp, XCWPROTO.writeTopology(topo));
console.log(`codec: parsed ${leaves} NODE1 rows; implicit_shape opcode `
          + `${topo.implicit_shape.opcode}; re-wrote ${outp}`);
