// parity_test.mjs -- cross-language contract for xc-world.
//
// 1) evaluator parity: the fixture (program + sample points + expected distances) is
//    dumped by the FP64 python reference; XCWSDF must reproduce it to ~1e-9 relative
//    (both are binary64; only libm-vs-V8 transcendentals can differ, by <= 1 ULP).
// 2) generator parity: XCWGEN on the fixture's seed must rebuild an identical tree --
//    same structure exactly, parameters within tolerance.
import fs from "node:fs";

const root = new URL("..", import.meta.url).pathname;
for (const f of ["xcw_sdf.js", "xcw_gen.js"]) {
  (0, eval)(fs.readFileSync(root + "web/" + f, "utf8"));
}

const fixturePath = process.argv[2] || root + "tests/fixtures/parity.json";
const fx = JSON.parse(fs.readFileSync(fixturePath, "utf8"));
let fails = 0;
const check = (name, cond, detail = "") => {
  if (cond) console.log(`  pass  ${name}`);
  else { console.log(`  FAIL  ${name}  ${detail}`); fails++; }
};

console.log("== evaluator parity vs python reference ==");
const prog = fx.program;
const got = XCWSDF.evalProgram(prog, fx.points.flat());
let maxRel = 0, worst = -1;
for (let i = 0; i < got.length; i++) {
  const e = fx.expected[i];
  const scale = Math.max(1.0, Math.abs(e));
  const rel = Math.abs(got[i] - e) / scale;
  if (rel > maxRel) { maxRel = rel; worst = i; }
}
check(`distances agree to 1e-9 relative (max ${maxRel.toExponential(2)} at #${worst})`,
      maxRel < 1e-9);

console.log("== generator parity vs python reference ==");
const { topo, meta } = XCWGEN.generateWorld(fx.meta.seed);
const jsProg = XCWSDF.flattenTopology(topo);
check(`node count identical (${jsProg.nodes.length} vs ${prog.nodes.length})`,
      jsProg.nodes.length === prog.nodes.length);
let structOk = true, paramMax = 0;
for (let i = 0; i < Math.min(jsProg.nodes.length, prog.nodes.length); i++) {
  const a = jsProg.nodes[i], b = prog.nodes[i];
  if (a.op !== b.op || JSON.stringify(a.deps) !== JSON.stringify(b.deps)) { structOk = false; break; }
  const cmp = (x, y) => Math.abs(x - y) / Math.max(1.0, Math.abs(y));
  paramMax = Math.max(paramMax, cmp(a.value, b.value));
  if (a.center && b.center)
    for (let k = 0; k < 3; k++) paramMax = Math.max(paramMax, cmp(a.center[k], b.center[k]));
  if (a.params && b.params)
    for (let k = 0; k < 8; k++) paramMax = Math.max(paramMax, cmp(a.params[k] || 0, b.params[k] || 0));
}
check("tree structure identical (opcodes + dependency graph)", structOk);
check(`parameters agree to 1e-9 relative (max ${paramMax.toExponential(2)})`, paramMax < 1e-9);

console.log();
if (fails) { console.log(`parity_test: ${fails} FAILURE(S)`); process.exit(1); }
console.log("parity_test: all checks passed");
