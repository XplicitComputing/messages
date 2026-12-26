// xcw_gen.js -- browser mirror of xc-world/xcw_gen.py (the canonical generator).
//
// Parity contract: tests/gen_parity.mjs runs both generators on shared seeds and requires
// identical tree structure plus parameter agreement to ~1e-12 relative. Both languages use
// IEEE-754 binary64 for all arithmetic; the only divergence source is libm vs V8 for
// cos/sin/sqrt/tan (<= 1 ULP), which the tolerance absorbs. PRNG draws are exact uint32
// integer arithmetic in both, so placement decisions never diverge.
//
// Draw order must mirror xcw_gen.py statement-for-statement; any change there needs a
// matching change here plus a parity run.
(function (global) {
  "use strict";

  const M32 = 4294967296; // 2^32 as exact double

  function seedStates(seedStr) {
    const bytes = new TextEncoder().encode("xc-world|" + seedStr);
    let h = 0x811c9dc5;
    for (let i = 0; i < bytes.length; i++) {
      h ^= bytes[i];
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    const states = [];
    let x = h;
    for (let k = 0; k < 4; k++) {
      x = (x + 0x9e3779b9) >>> 0;
      let z = x;
      z = Math.imul(z ^ (z >>> 16), 0x21f0aaad) >>> 0;
      z = Math.imul(z ^ (z >>> 15), 0x735a2d97) >>> 0;
      states.push((z ^ (z >>> 15)) >>> 0);
    }
    if (states[0] === 0 && states[1] === 0 && states[2] === 0 && states[3] === 0) states[0] = 1;
    return states;
  }

  function Rng(seedStr) {
    const s = seedStates(seedStr);
    this.a = s[0]; this.b = s[1]; this.c = s[2]; this.d = s[3];
  }
  Rng.prototype.nextU32 = function () {
    // sfc32 step, exact uint32 semantics: additions wrap via >>>0 (sums stay < 2^53 so
    // the double add is exact before truncation); c*9 and c*2^21 stay below 2^53.
    let a = this.a, b = this.b, c = this.c, d = this.d;
    const t = (a + b) >>> 0;
    a = (b ^ (b >>> 9)) >>> 0;
    b = ((c * 9) % M32);                       // c + (c << 3), mod 2^32
    c = (((c * Math.pow(2, 21)) % M32) + Math.floor(c / 2048)) % M32;   // rotl 21
    d = (d + 1) >>> 0;
    const t2 = (t + d) >>> 0;
    this.a = a; this.b = b; this.c = c; this.d = d;
    return t2;
  };
  Rng.prototype.uniform = function (lo, hi) {
    if (lo === undefined) lo = 0.0;
    if (hi === undefined) hi = 1.0;
    const hiBits = this.nextU32() >>> 5;   // 27 bits
    const loBits = this.nextU32() >>> 6;   // 26 bits
    const v = (hiBits * 67108864.0 + loBits) / 9007199254740992.0;
    return lo + (hi - lo) * v;
  };
  Rng.prototype.randint = function (lo, hi) {
    const span = hi - lo + 1;
    return lo + Math.trunc(this.uniform(0, span)) % span;
  };

  // ---- vector helpers (operation order mirrors xcw_gen.py) ------------------
  const vAdd = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
  const vScale = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
  const vDot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const vCross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                            a[0] * b[1] - a[1] * b[0]];
  const vNorm = (a) => Math.sqrt(vDot(a, a));
  function vNormalize(a) {
    const n = vNorm(a);
    return n > 0 ? [a[0] / n, a[1] / n, a[2] / n] : [0.0, 0.0, 0.0];
  }
  function tangentBasis(d) {
    const helper = Math.abs(d[0]) < 0.9 ? [1.0, 0.0, 0.0] : [0.0, 1.0, 0.0];
    const t1 = vNormalize(vCross(d, helper));
    const t2 = vCross(d, t1);
    return [t1, t2];
  }
  function fibonacciDir(i, n) {
    const golden = Math.PI * (3.0 - Math.sqrt(5.0));
    const y = 1.0 - 2.0 * ((i + 0.5) / n);
    const r = Math.sqrt(Math.max(0.0, 1.0 - y * y));
    const theta = golden * i;
    return [Math.cos(theta) * r, y, Math.sin(theta) * r];
  }
  function randomUnitDir(rng) {
    const z = rng.uniform(-1.0, 1.0);
    const phi = rng.uniform(0.0, 2.0 * Math.PI);
    const r = Math.sqrt(Math.max(0.0, 1.0 - z * z));
    return [r * Math.cos(phi), z, r * Math.sin(phi)];
  }
  function jitterDir(d, rng, maxAngle) {
    const tb = tangentBasis(d);
    const ang = rng.uniform(0.0, maxAngle);
    const phi = rng.uniform(0.0, 2.0 * Math.PI);
    const off = vAdd(vScale(tb[0], Math.cos(phi) * Math.tan(ang)),
                     vScale(tb[1], Math.sin(phi) * Math.tan(ang)));
    return vNormalize(vAdd(d, off));
  }

  // ---- builder (mirrors WorldBuilder) ---------------------------------------
  function WorldBuilder() {
    this.centers = [];
    this.paramsRows = [];
    this.nLeaves = 0;
  }
  WorldBuilder.prototype.addLeaf = function (opcode, center, value, params8) {
    const ei = this.centers.length / 3;
    this.centers.push(center[0], center[1], center[2]);
    const row = [0, 0, 0, 0, 0, 0, 0, 0];
    if (params8) for (let i = 0; i < Math.min(8, params8.length); i++) row[i] = params8[i];
    this.paramsRows.push(row);
    this.nLeaves++;
    return { opcode: opcode, value: value || 0.0, element_index: ei, dependencies: [] };
  };
  WorldBuilder.prototype.op = function (opcode, deps, value) {
    return { opcode: opcode, value: value || 0.0, element_index: 0,
             dependencies: deps.map(d => ({ opcode: d.opcode, value: d.value,
                                            element_index: d.element_index,
                                            dependencies: d.dependencies })) };
  };
  WorldBuilder.prototype.sphereAt = function (center, radius) {
    return this.addLeaf(60 /* SPHERE2 */, center, radius);
  };

  const DEFAULT_PARAMS = {
    radius_m: 6371000.0,
    relief_frac: [0.020, 0.045],
    continents: 4,
    continent_blobs: [3, 6],
    continent_radius_frac: [0.10, 0.22],
    mountain_chains: 5,
    mountain_spheres: [4, 8],
    mountain_radius_frac: [0.015, 0.040],
    craters: 6,
    crater_radius_frac: [0.020, 0.060],
    canyons: 3,
    boulders: 12
  };

  function generateWorld(seedStr, paramsOverride) {
    const p = Object.assign({}, DEFAULT_PARAMS, paramsOverride || {});
    const R = Number(p.radius_m);
    const rng = new Rng(seedStr);
    const relief = R * rng.uniform(p.relief_frac[0], p.relief_frac[1]);
    const wb = new WorldBuilder();

    let world = wb.sphereAt([0.0, 0.0, 0.0], R);
    const continentDirs = [];

    // -- large scale: continents ---------------------------------------------
    const nCont = p.continents | 0;
    for (let i = 0; i < nCont; i++) {
      const dC = jitterDir(randomUnitDir(rng), rng, 0.35);
      continentDirs.push(dC);
      const m = rng.randint(p.continent_blobs[0], p.continent_blobs[1]);
      let sub = null;
      let eSum = 0.0;
      for (let j = 0; j < m; j++) {
        const dB = (i + j) ? jitterDir(dC, rng, 0.22) : dC;
        const rr = R * rng.uniform(p.continent_radius_frac[0], p.continent_radius_frac[1]);
        const eJ = relief * rng.uniform(0.3, 1.0) / Math.pow(Math.max(1, m), 0.5);
        eSum += eJ;
        const cB = vScale(dB, R + eJ - rr);
        const leaf = wb.sphereAt(cB, rr);
        sub = (sub === null)
          ? leaf
          : wb.op(161 /* SMOOTH_UNION */, [sub, leaf], 0.5 * eSum / m);
      }
      const kBig = 0.35 * (eSum / m) + 0.15 * relief;
      world = wb.op(161, [world, sub], kBig);
    }

    // -- medium scale: mountain ranges ----------------------------------------
    const nChains = p.mountain_chains | 0;
    for (let i = 0; i < nChains; i++) {
      const baseDir = continentDirs.length
        ? continentDirs[rng.randint(0, continentDirs.length - 1)]
        : randomUnitDir(rng);
      const d0 = jitterDir(baseDir, rng, 0.18);
      const u12 = tangentBasis(d0);
      const u1 = u12[0], u2 = u12[1];
      const stepAng = rng.uniform(0.045, 0.095);
      const heading = rng.uniform(0.0, 2.0 * Math.PI);
      const nSph = rng.randint(p.mountain_spheres[0], p.mountain_spheres[1]);
      const rBase = R * rng.uniform(p.mountain_radius_frac[0], p.mountain_radius_frac[1]);
      const peakE = relief * rng.uniform(1.0, 1.6);
      let sub = null;
      for (let j = 0; j < nSph; j++) {
        const ang = stepAng * (j + 1);
        const hdg = heading + 0.6 * Math.sin(2.3 * j + i);
        const dirJ = vNormalize(vAdd(
          vScale(d0, Math.cos(ang)),
          vScale(vAdd(vScale(u1, Math.cos(hdg)), vScale(u2, Math.sin(hdg))), Math.sin(ang))));
        const env = Math.pow(Math.sin(Math.PI * (j + 0.5) / nSph), 0.7);
        const rr = rBase * env * rng.uniform(0.75, 1.25);
        const eJ = peakE * env;
        const cM = vScale(dirJ, R + eJ - rr);
        const leaf = wb.sphereAt(cM, rr);
        sub = (sub === null)
          ? leaf
          : wb.op(161, [sub, leaf], 0.5 * rBase);
      }
      world = wb.op(161, [world, sub], 0.4 * rBase);
    }

    // -- small scale: craters with torus rims ----------------------------------
    const nCr = p.craters | 0;
    for (let i = 0; i < nCr; i++) {
      const baseC = continentDirs.length
        ? continentDirs[rng.randint(0, continentDirs.length - 1)]
        : randomUnitDir(rng);
      const dK = jitterDir(baseC, rng, 0.30);
      const rc = R * rng.uniform(p.crater_radius_frac[0], p.crater_radius_frac[1]);
      const depthFrac = rng.uniform(0.5, 0.9);
      const hOff = rc * (1.0 - depthFrac);
      const rS = R + relief * rng.uniform(-0.2, 0.8);
      const cCut = vScale(dK, rS + hOff);
      const cutter = wb.sphereAt(cCut, rc);
      world = wb.op(164 /* DIFFERENCE */, [world, cutter]);
      if (rng.uniform(0.0, 1.0) < 0.8) {
        const mouthR = Math.sqrt(Math.max(rc * rc - hOff * hOff, 1e-9)) *
                     rng.uniform(0.95, 1.15);
        const tube = rc * rng.uniform(0.03, 0.06);
        const cRim = vScale(dK, rS + tube * 0.2);
        const rim = wb.addLeaf(95 /* TORUS3 */, cRim, tube,
                               [dK[0], dK[1], dK[2], mouthR]);
        world = wb.op(161, [world, rim], 0.5 * tube);
      }
    }

    // -- small scale: canyons ---------------------------------------------------
    const nCan = p.canyons | 0;
    for (let i = 0; i < nCan; i++) {
      const baseDir = continentDirs.length
        ? continentDirs[rng.randint(0, continentDirs.length - 1)]
        : randomUnitDir(rng);
      const d0 = jitterDir(baseDir, rng, 0.15);
      const u12 = tangentBasis(d0);
      const u1 = u12[0], u2 = u12[1];
      const stepAng = rng.uniform(0.03, 0.06);
      const heading = rng.uniform(0.0, 2.0 * Math.PI);
      const nSph = rng.randint(4, 7);
      const rCav = R * rng.uniform(0.012, 0.025);
      let sub = null;
      for (let j = 0; j < nSph; j++) {
        const ang = stepAng * (j + 1);
        const hdg = heading + 0.9 * Math.sin(3.1 * j + 2.0 * i);
        const dirJ = vNormalize(vAdd(
          vScale(d0, Math.cos(ang)),
          vScale(vAdd(vScale(u1, Math.cos(hdg)), vScale(u2, Math.sin(hdg))), Math.sin(ang))));
        const cX = vScale(dirJ, R * rng.uniform(0.995, 1.005));
        const leaf = wb.sphereAt(cX, rCav * rng.uniform(0.8, 1.2));
        sub = (sub === null)
          ? leaf
          : wb.op(161, [sub, leaf], 0.3 * rCav);
      }
      world = wb.op(164, [world, sub]);
    }

    // -- small scale: boulders ---------------------------------------------------
    const nBld = p.boulders | 0;
    for (let i = 0; i < nBld; i++) {
      const dB = jitterDir(fibonacciDir((i * 13) % Math.max(1, nBld), nBld + 7), rng, 0.5);
      const rB = R * rng.uniform(0.002, 0.006);
      const cB = vScale(dB, R + relief * rng.uniform(-0.3, 1.0) - 0.4 * rB);
      const leaf = wb.sphereAt(cB, rB);
      world = wb.op(161, [world, leaf], 0.25 * rB);
    }

    // -- assemble topology object (xcw_proto.js shape) ---------------------------
    const nNodes = wb.centers.length / 3;
    const elementTypes = new Array(nNodes).fill(1);   // NODE1
    const elementIds = new Array(nNodes).fill(0);
    const topo = {
      name: "world_" + seedStr,
      ndim: 3,
      revision: { major_rev: 1, minor_rev: 0 },
      info: "xc-world generated planet; seed=" + seedStr + "; generator js-mirror",
      nodes: { element_types: elementTypes, element_ids: elementIds,
               element_centers: wb.centers.slice() },
      implicit_shape: world
    };
    if (wb.paramsRows.length) {
      const flat = [];
      for (const row of wb.paramsRows) flat.push.apply(flat, row);
      topo.data = { name: "world_shape_params", length_units: 0,
                    data: [{ name: "ShapeParams", components: 8, interleaved: false,
                             units: "", values: flat, size_hint: [wb.paramsRows.length, 8] }] };
    }
    const lim = R * 1.6;
    topo.grid_control = { length_units: 0,
                          bounds: { dims: 3, min: [-lim, -lim, -lim], max: [lim, lim, lim],
                                    is_set: true, coordinate_space: 0 } };
    topo.mesh_control = { length_units: 0,
                          bounds: { dims: 3, min: [-lim, -lim, -lim], max: [lim, lim, lim],
                                    is_set: true, coordinate_space: 0 } };

    const meta = {
      generator: "xc-world-js/1.0",
      seed: seedStr,
      params: p,
      relief_m: relief,
      radius_m: R,
      node_count: nNodes,
      leaf_count: wb.nLeaves,
      continent_dirs: continentDirs
    };
    return { topo, meta };
  }

  global.XCWGEN = { DEFAULT_PARAMS, generateWorld, Rng, seedStates,
                    fibonacciDir, randomUnitDir, jitterDir, tangentBasis };
})(typeof window !== "undefined" ? window : globalThis);
