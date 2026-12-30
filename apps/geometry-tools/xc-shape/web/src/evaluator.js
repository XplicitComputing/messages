// CPU reference evaluator for xc-shape (top-down, mirroring the shader's
// stack evaluator: position flows down through transforms, distance flows up).
// Covers a core primitive subset plus every scalar operator and all four
// transforms; used by tests and the inspector probe. The GPU evaluates the
// full sdf3d() set from common/sdf3d.h.
import { OP, KEYWORDS } from './schema.js';
const CODE_BY_KEYWORD = Object.fromEntries(Object.entries(KEYWORDS).map(([k, v]) => [k, v.code]));

const len = (v) => Math.hypot(v[0], v[1], v[2]);
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];

function primitive(op, p, params) {
  const P = (slot) => [params[3 * slot] ?? 0, params[3 * slot + 1] ?? 0, params[3 * slot + 2] ?? 0];
  switch (op) {
    case OP.SPHERE2: return len(p) - P(0)[0];
    case OP.CUBOID2: {
      const b = P(0);
      const q = [Math.abs(p[0]) - b[0], Math.abs(p[1]) - b[1], Math.abs(p[2]) - b[2]];
      return len(q.map((v) => Math.max(v, 0))) + Math.min(Math.max(...q), 0);
    }
    case OP.TORUS3: { // rings in the xy-plane (as in sdf3d.h)
      const q = [Math.hypot(p[0], p[1]) - P(0)[0], p[2]];
      return Math.hypot(...q) - P(0)[1];
    }
    case OP.PLANE3: {
      const n = P(0); return p[0] * n[0] + p[1] * n[1] + p[2] * n[2] + (params[3] ?? 0);
    }
    case OP.GYROID2: {
      const a = P(0)[0]; const q = [p[0] / a, p[1] / a, p[2] / a];
      return a * (Math.sin(q[0]) * Math.cos(q[1]) + Math.sin(q[1]) * Math.cos(q[2]) + Math.sin(q[2]) * Math.cos(q[0]));
    }
    case OP.ELLIPSOID3: {
      const r = P(0);
      const k0 = len([p[0] / r[0], p[1] / r[1], p[2] / r[2]]);
      const k1 = len([p[0] / (r[0] * r[0]), p[1] / (r[1] * r[1]), p[2] / (r[2] * r[2])]);
      return k0 * (k0 - 1) / k1;
    }
    default: throw new Error(`evaluator: primitive ${op} not in reference subset`);
  }
}

function unaryScalar(op, d, k) {
  switch (op) {
    case OP.INVERT: return -d;
    case OP.SHELL: return Math.abs(d) - k;
    case OP.THICKEN: return d - k;
    case OP.THIN: return d + k;
    default: throw new Error(`evaluator: unary ${op}`);
  }
}
function binaryScalar(op, a, b, k) {
  const smooth = (fn) => { const r = Math.max(k, 1e-2); return fn(r); };
  switch (op) {
    case OP.UNION: return Math.min(a, b);
    case OP.SMOOTH_UNION: return smooth((r) => -Math.log(Math.exp(-a / r) + Math.exp(-b / r)) * r);
    case OP.SUBTRACT: return Math.max(-a, b);
    case OP.SMOOTH_SUBTRACT: return smooth((r) => { const h = Math.min(1, Math.max(0, 0.5 - 0.5 * (b + a) * r)); return (h * (-a) + (1 - h) * b) + h * (1 - h) / r; });
    case OP.DIFFERENCE: return Math.max(a, -b);
    case OP.SMOOTH_DIFFERENCE: return smooth((r) => { const h = Math.min(1, Math.max(0, 0.5 - 0.5 * (b + a) * r)); return (h * a + (1 - h) * (-b)) + h * (1 - h) / r; });
    case OP.INTERSECT: return Math.max(a, b);
    case OP.SMOOTH_INTERSECT: return smooth((r) => { const h = Math.min(1, Math.max(0, 0.5 - 0.5 * (b - a) * r)); return (h * a + (1 - h) * b) + h * (1 - h) / r; });
    case OP.XOR: return Math.max(Math.min(a, b), -Math.max(a, b));
    case OP.MIX: return k * a + (1 - k) * b;
    default: throw new Error(`evaluator: binary ${op}`);
  }
}

// Evaluate the document node `id` at world point p (array of 3 numbers).
export function evaluate(doc, id, p) {
  const n = doc.nodes.get(id);
  if (!n) throw new Error(`evaluate: unknown node '${id}'`);
  return evalNode(doc, n, p);
}
function evalNode(doc, n, p) {
  const params = n.params;
  const child = (i) => doc.nodes.get(n.children[i]);
  switch (n.keyword) {
    case 'sphere': case 'cuboid': case 'torus': case 'plane': case 'gyroid': case 'ellipsoid':
      return primitive(CODE_BY_KEYWORD[n.keyword], p, params);
    case 'translate':
      return evalNode(doc, child(0), sub(p, [params[0], params[1], params[2]]));
    case 'rotate': {
      const a = normalize([params[0], params[1], params[2]]);
      const ang = params[3]; const piv = [params[4], params[5], params[6]];
      const v = sub(p, piv); const c = Math.cos(ang), s = Math.sin(ang);
      const cr = [a[1] * v[2] - a[2] * v[1], a[2] * v[0] - a[0] * v[2], a[0] * v[1] - a[1] * v[0]];
      const d = a[0] * v[0] + a[1] * v[1] + a[2] * v[2];
      const q = [v[0] * c - cr[0] * s + a[0] * d * (1 - c), v[1] * c - cr[1] * s + a[1] * d * (1 - c), v[2] * c - cr[2] * s + a[2] * d * (1 - c)];
      return evalNode(doc, child(0), [q[0] + piv[0], q[1] + piv[1], q[2] + piv[2]]);
    }
    case 'scale': {
      const s = [params[0], params[1], params[2]];
      const corr = Math.min(Math.abs(s[0]), Math.abs(s[1]), Math.abs(s[2]));
      return evalNode(doc, child(0), [p[0] / s[0], p[1] / s[1], p[2] / s[2]]) * corr;
    }
    case 'transform': {
      const t = [params[0], params[1], params[2]];
      const q = normalize4([params[3], params[4], params[5], params[6]]);
      const s = [params[7], params[8], params[9]];
      const v = [(p[0] - t[0]) / s[0], (p[1] - t[1]) / s[1], (p[2] - t[2]) / s[2]];
      const a = [-q[0], -q[1], -q[2]]; // conjugate quaternion
      const w = [a[1] * v[2] - a[2] * v[1] + v[0] * q[3], a[2] * v[0] - a[0] * v[2] + v[1] * q[3], a[0] * v[1] - a[1] * v[0] + v[2] * q[3]];
      const cr = [a[1] * w[2] - a[2] * w[1], a[2] * w[0] - a[0] * w[2], a[0] * w[1] - a[1] * w[0]];
      const corr = Math.min(Math.abs(s[0]), Math.abs(s[1]), Math.abs(s[2]));
      return evalNode(doc, child(0), [v[0] + 2 * cr[0], v[1] + 2 * cr[1], v[2] + 2 * cr[2]]) * corr;
    }
    default: {
      // scalar unary / binary operators
      const code = CODE_BY_KEYWORD[n.keyword];
      if (code >= 130 && code < 160) return unaryScalar(code, evalNode(doc, child(0), p), n.k);
      if (code >= 160) return binaryScalar(code, evalNode(doc, child(0), p), evalNode(doc, child(1), p), n.k);
      throw new Error(`evaluator: unsupported keyword '${n.keyword}'`);
    }
  }
}
const normalize = (v) => { const l = Math.hypot(...v); return v.map((x) => x / l); };
const normalize4 = (v) => { const l = Math.hypot(...v); return v.map((x) => x / l); };
