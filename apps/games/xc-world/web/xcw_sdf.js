// xcw_sdf.js -- FP64 mirror of xc-world/xcw_sdf.py (the server-side reference).
//
// Parity contract: tests/parity_test.mjs evaluates the same flattened programs and sample
// points through this module and xcw_sdf.py and requires agreement to ~1e-9 relative.
// The WebGL2 fragment shader is a third mirror in FP32 (see web/shader.js); it normalises
// coordinates by the sea radius for precision, which is a presentation transform only.
//
// Operator formulas are literal ports of xcompute common/sdfops.h -- including its
// REVERSED mix(v1,v2,h) = h*v1 + (1-h)*v2 and the SUBTRACT/DIFFERENCE mirror asymmetry.
// Do not "clean up" either without re-running the parity suite.
(function (global) {
  "use strict";

  const OP = {
    UNKNOWN: 0, NODE1: 1, PLANE3: 28, TRI3: 20, QUAD4: 24,
    CUBOID2: 50, SPHERE2: 60, CAPSULE4: 65, ELLIPSOID3: 70, CYLINDER3: 80, TORUS3: 95,
    NO_OP: 0, INVERT: 130, SHELL: 132, THICKEN: 134, THIN: 135,
    UNION: 160, SMOOTH_UNION: 161, SUBTRACT: 162, SMOOTH_SUBTRACT: 163,
    DIFFERENCE: 164, SMOOTH_DIFFERENCE: 165, INTERSECT: 166, SMOOTH_INTERSECT: 167,
    XOR: 170, MIX: 172
  };
  const PRIMITIVES = new Set([OP.PLANE3, OP.TRI3, OP.QUAD4, OP.CUBOID2, OP.SPHERE2,
                              OP.CAPSULE4, OP.ELLIPSOID3, OP.CYLINDER3, OP.TORUS3]);
  const UNARY_OPS = new Set([OP.NO_OP, OP.INVERT, OP.SHELL, OP.THICKEN, OP.THIN]);
  const BINARY_OPS = new Set([OP.UNION, OP.SMOOTH_UNION, OP.SUBTRACT, OP.SMOOTH_SUBTRACT,
                              OP.DIFFERENCE, OP.SMOOTH_DIFFERENCE, OP.INTERSECT,
                              OP.SMOOTH_INTERSECT, OP.XOR, OP.MIX]);
  const SMOOTH_FLOOR = 1e-2;

  // common/sdfops.h convention -- reversed relative to GLSL mix!
  function mix(v1, v2, h) { return h * v1 + (1.0 - h) * v2; }

  function smoothUnion(a, b, k) {
    if (k < SMOOTH_FLOOR) k = SMOOTH_FLOOR;
    const na = -a / k, nb = -b / k;
    const m = Math.max(na, nb);
    return -(m + Math.log(Math.exp(na - m) + Math.exp(nb - m))) * k;
  }
  function smoothSubtract(a, b, k) {
    if (k < SMOOTH_FLOOR) k = SMOOTH_FLOOR;
    const h = Math.min(1.0, Math.max(0.0, 0.5 - 0.5 * (b + a) * k));
    return mix(b, -a, h) + h * (1.0 - h) / k;
  }
  function smoothDifference(a, b, k) {
    if (k < SMOOTH_FLOOR) k = SMOOTH_FLOOR;
    const h = Math.min(1.0, Math.max(0.0, 0.5 - 0.5 * (b + a) * k));
    return mix(-b, a, h) + h * (1.0 - h) / k;
  }
  function smoothIntersect(a, b, k) {
    if (k < SMOOTH_FLOOR) k = SMOOTH_FLOOR;
    const h = Math.min(1.0, Math.max(0.0, 0.5 - 0.5 * (b - a) * k));
    return mix(b, a, h) + h * (1.0 - h) / k;
  }

  function binaryOperator(op, a, b, k) {
    switch (op) {
      case OP.UNION: return Math.min(a, b);
      case OP.SMOOTH_UNION: return smoothUnion(a, b, k);
      case OP.SUBTRACT: return Math.max(-a, b);          // "b minus a"
      case OP.SMOOTH_SUBTRACT: return smoothSubtract(a, b, k);
      case OP.DIFFERENCE: return Math.max(a, -b);        // "a minus b"
      case OP.SMOOTH_DIFFERENCE: return smoothDifference(a, b, k);
      case OP.INTERSECT: return Math.max(a, b);
      case OP.SMOOTH_INTERSECT: return smoothIntersect(a, b, k);
      case OP.XOR: return Math.max(Math.min(a, b), -Math.max(a, b));
      case OP.MIX: return mix(a, b, k);
      default: return a;
    }
  }
  function unaryOperator(op, d, k) {
    switch (op) {
      case OP.INVERT: return -d;
      case OP.SHELL: return Math.abs(d) - k;
      case OP.THIN: return d + k;
      case OP.THICKEN: return d - k;
      default: return d;   // NO_OP and upstream stubs pass through
    }
  }

  // --- primitives (local space about the leaf center) -----------------------
  function primSphere(q, r) { return Math.hypot(q[0], q[1], q[2]) - r; }

  function primEllipsoid(q, radii) {
    const k0 = Math.hypot(q[0] / radii[0], q[1] / radii[1], q[2] / radii[2]);
    const k1 = Math.hypot(q[0] / (radii[0] * radii[0]), q[1] / (radii[1] * radii[1]),
                          q[2] / (radii[2] * radii[2]));
    return k0 * (k0 - 1.0) / k1;
  }

  function primCapsule(q, a, b, r) {
    const pax = q[0] - a[0], pay = q[1] - a[1], paz = q[2] - a[2];
    const bax = b[0] - a[0], bay = b[1] - a[1], baz = b[2] - a[2];
    let h = (pax * bax + pay * bay + paz * baz) / (bax * bax + bay * bay + baz * baz);
    h = Math.min(1.0, Math.max(0.0, h));
    return Math.hypot(pax - bax * h, pay - bay * h, paz - baz * h) - r;
  }

  function primTorus(q, axis, major, minor) {
    let n = Math.hypot(axis[0], axis[1], axis[2]);
    const ax = [axis[0] / n, axis[1] / n, axis[2] / n];
    // orthonormal ring-plane basis (same branch rule as the python mirror)
    const helper = Math.abs(ax[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0];
    let u = [ax[1] * helper[2] - ax[2] * helper[1],
             ax[2] * helper[0] - ax[0] * helper[2],
             ax[0] * helper[1] - ax[1] * helper[0]];
    const un = Math.hypot(u[0], u[1], u[2]);
    u = [u[0] / un, u[1] / un, u[2] / un];
    const v = [ax[1] * u[2] - ax[2] * u[1], ax[2] * u[0] - ax[0] * u[2],
               ax[0] * u[1] - ax[1] * u[0]];
    const qu = q[0] * u[0] + q[1] * u[1] + q[2] * u[2];
    const qv = q[0] * v[0] + q[1] * v[1] + q[2] * v[2];
    const qa = q[0] * ax[0] + q[1] * ax[1] + q[2] * ax[2];
    return Math.hypot(Math.hypot(qu, qv) - major, qa) - minor;
  }

  function primCuboid(q, b) {
    const qx = Math.abs(q[0]) - b[0], qy = Math.abs(q[1]) - b[1], qz = Math.abs(q[2]) - b[2];
    const ox = Math.max(qx, 0), oy = Math.max(qy, 0), oz = Math.max(qz, 0);
    return Math.hypot(ox, oy, oz) + Math.min(Math.max(qx, Math.max(qy, qz)), 0.0);
  }

  function primPlane(q, nrm, h) {
    const nn = Math.hypot(nrm[0], nrm[1], nrm[2]);
    if (nn > 0) { nrm = [nrm[0] / nn, nrm[1] / nn, nrm[2] / nn]; }
    return q[0] * nrm[0] + q[1] * nrm[1] + q[2] * nrm[2] + h;
  }

  function leafDistance(nd, p) {
    const c = nd.center || [0, 0, 0];
    const par = nd.params || [0, 0, 0, 0, 0, 0, 0, 0];
    const q = [p[0] - c[0], p[1] - c[1], p[2] - c[2]];
    switch (nd.op) {
      case OP.SPHERE2: return primSphere(q, nd.value);
      case OP.ELLIPSOID3: return primEllipsoid(q, [par[0], par[1], par[2]]);
      case OP.CAPSULE4: return primCapsule(q, [0, 0, 0], [par[0], par[1], par[2]], nd.value);
      case OP.TORUS3: return primTorus(q, [par[0], par[1], par[2]], par[3], nd.value);
      case OP.CUBOID2: return primCuboid(q, [Math.abs(par[0]), Math.abs(par[1]), Math.abs(par[2])]);
      case OP.PLANE3: return primPlane(q, [par[0], par[1], par[2]], nd.value);
      default:
        throw new Error("unknown primitive opcode " + nd.op);
    }
  }

  // Evaluate a flattened program (post-order; deps always < self) at one point.
  function evalProgramAt(program, p) {
    const nodes = program.nodes;
    const d = new Float64Array(nodes.length);
    for (let i = 0; i < nodes.length; i++) {
      const nd = nodes[i];
      if (!nd.deps || nd.deps.length === 0) {
        if (nd.op < 128) { d[i] = leafDistance(nd, p); continue; }
        throw new Error("node " + i + ": empty unary/unary-op node");
      }
      const k = nd.value;
      if (UNARY_OPS.has(nd.op)) {
        d[i] = unaryOperator(nd.op, d[nd.deps[0]], k);
      } else if (BINARY_OPS.has(nd.op)) {
        d[i] = binaryOperator(nd.op, d[nd.deps[0]], d[nd.deps[1]], k);
      } else {
        throw new Error("node " + i + ": opcode " + nd.op + " is neither primitive nor operator");
      }
    }
    return d[nodes.length - 1];
  }

  // Evaluate at many points; pts = flat array [x,y,z, x,y,z, ...] for speed.
  function evalProgram(program, pts) {
    const out = new Float64Array(pts.length / 3);
    for (let i = 0, j = 0; j < pts.length; j += 3, i++) {
      out[i] = evalProgramAt(program, [pts[j], pts[j + 1], pts[j + 2]]);
    }
    return out;
  }

  // --- flatten a parsed Topology object into the program form ----------------
  // topo: {implicit_shape: shapeTree, nodes: {element_types:[], element_centers:[]},
  //        data: {data:[{name, components, values}]}}  (as produced by xcw_proto.js)
  function flattenTopology(topo) {
    const centers = [];
    if (topo.nodes && topo.nodes.element_types && topo.nodes.element_types.length) {
      for (let i = 0; i < topo.nodes.element_types.length; i++) {
        if (topo.nodes.element_types[i] !== OP.NODE1) {
          throw new Error("Topology.nodes contains non-NODE1 elements at " + i);
        }
      }
      const ec = topo.nodes.element_centers || [];
      for (let i = 0; i < ec.length; i += 3) centers.push([ec[i], ec[i + 1], ec[i + 2]]);
    }
    let params = null;
    if (topo.data && topo.data.data) {
      for (const vec of topo.data.data) {
        if (vec.name === "ShapeParams") {
          const comp = vec.components || 8;
          params = [];
          for (let i = 0; i + comp <= vec.values.length; i += comp) {
            params.push(vec.values.slice(i, i + comp));
          }
        }
      }
    }
    const nodes = [];
    function walk(s) {
      const deps = (s.dependencies || []).map(walk);
      const idx = nodes.length;
      const entry = { op: s.opcode | 0, value: s.value || 0, deps: deps,
                      center: null, params: null };
      if (deps.length === 0 && entry.op < 128) {
        const ei = s.element_index | 0;
        entry.center = centers[ei] ? centers[ei].slice() : [0, 0, 0];
        entry.params = params && params[ei] ? params[ei].slice(0, 8)
                                            : [0, 0, 0, 0, 0, 0, 0, 0];
      }
      nodes.push(entry);
      return idx;
    }
    walk(topo.implicit_shape || { opcode: 0, dependencies: [] });
    if (!nodes.length) throw new Error("empty shape tree");
    return { nodes: nodes };
  }

  // Radial bisection surface radius (mirror of xcw_sdf.surface_radius).
  function surfaceRadius(program, dirsFlat, rMin, rMax, iterations) {
    iterations = iterations || 64;
    const n = dirsFlat.length / 3;
    const lo = new Float64Array(n).fill(rMin);
    const hi = new Float64Array(n).fill(rMax);
    for (let it = 0; it < iterations; it++) {
      for (let i = 0; i < n; i++) {
        const mid = 0.5 * (lo[i] + hi[i]);
        const dm = evalProgramAt(program, [dirsFlat[3 * i] * mid,
                                           dirsFlat[3 * i + 1] * mid,
                                           dirsFlat[3 * i + 2] * mid]);
        if (dm < 0) lo[i] = mid; else hi[i] = mid;
      }
    }
    const out = new Float64Array(n);
    for (let i = 0; i < n; i++) out[i] = 0.5 * (lo[i] + hi[i]);
    return out;
  }

  global.XCWSDF = { OP, PRIMITIVES, UNARY_OPS, BINARY_OPS, mix,
                    binaryOperator, unaryOperator, leafDistance,
                    evalProgramAt, evalProgram, flattenTopology, surfaceRadius };
})(typeof window !== "undefined" ? window : globalThis);
