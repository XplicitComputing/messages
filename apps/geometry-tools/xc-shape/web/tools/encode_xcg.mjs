// Encode a .dx3 file as a binary .xcg (Messages::Topology).
// Usage: node web/tools/encode_xcg.mjs <input.dx3> <output.xcg>
import { readFileSync, writeFileSync } from 'node:fs';
import { parseDx3 } from '../src/dx3.js';
import { encodeXcg } from '../src/xcg.js';

const [input, output] = process.argv.slice(2);
if (!input || !output) { console.error('usage: encode_xcg.mjs <input.dx3> <output.xcg>'); process.exit(2); }
writeFileSync(output, encodeXcg(parseDx3(readFileSync(input, 'utf8'))));
console.log(`wrote ${output}`);
