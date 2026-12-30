// .dx3 scene-description parser and writer (port of common/sdf_text.hpp).
// Line-oriented prefix notation with named bindings:
//   name = <expr>     bind an intermediate sub-expression (reusable below)
//   <expr>            bare expression; the last one is the root if no 'root'
// An <expr> is HEAD arg... : leading numbers are parameters, remaining args
// are child sub-expressions (a bound name or a '( expr )' group).
import { KEYWORDS } from './schema.js';
import { ShapeDocument } from './document.js';

const isIdentStart = (c) => /[A-Za-z_]/.test(c);
const isIdentChar = (c) => /[A-Za-z0-9_]/.test(c);

function tokenize(line, lineNo) {
  const toks = [];
  let i = 0;
  const fail = (m) => { throw new Error(`line ${lineNo}: ${m}`); };
  while (i < line.length) {
    const c = line[i];
    if (/\s/.test(c)) { i++; continue; }
    if (c === '(') { toks.push({ type: 'lparen' }); i++; continue; }
    if (c === ')') { toks.push({ type: 'rparen' }); i++; continue; }
    if (c === '=') { toks.push({ type: 'eq' }); i++; continue; }
    const sign = (c === '-' || c === '+') && i + 1 < line.length && /[0-9.]/.test(line[i + 1]);
    if (/[0-9.]/.test(c) || sign) {
      let j = i;
      if (line[j] === '-' || line[j] === '+') j++;
      while (j < line.length && /[0-9.]/.test(line[j])) j++;
      if (j < line.length && (line[j] === 'e' || line[j] === 'E')) {
        j++; if (j < line.length && (line[j] === '-' || line[j] === '+')) j++;
        while (j < line.length && /[0-9]/.test(line[j])) j++;
      }
      const numstr = line.slice(i, j);
      if (!/[0-9]/.test(numstr)) fail(`malformed number near '${numstr}'`);
      toks.push({ type: 'number', value: Number(numstr) });
      i = j; continue;
    }
    if (isIdentStart(c)) {
      let j = i; while (j < line.length && isIdentChar(line[j])) j++;
      toks.push({ type: 'name', value: line.slice(i, j) }); i = j; continue;
    }
    fail(`unexpected character '${c}'`);
  }
  return toks;
}

class Parser {
  constructor(toks, lineNo, env, doc) { this.t = toks; this.i = 0; this.lineNo = lineNo; this.env = env; this.doc = doc; }
  fail(m) { throw new Error(`line ${this.lineNo}: ${m}`); }
  atEnd() { return this.i >= this.t.length; }

  evalExpr() {
    if (this.atEnd()) this.fail('unexpected end of expression');
    const tok = this.t[this.i];
    if (tok.type === 'lparen') {
      this.i++;
      const idx = this.evalExpr();
      if (this.atEnd() || this.t[this.i].type !== 'rparen') this.fail("expected ')'");
      this.i++; return idx;
    }
    if (tok.type === 'name') {
      const name = tok.value;
      if (this.env.has(name)) { this.i++; return this.env.get(name); } // bound name
      const kw = KEYWORDS[name];
      if (!kw) this.fail(`unknown symbol '${name}'`);
      this.i++;
      const params = [];
      while (!this.atEnd() && this.t[this.i].type === 'number') { params.push(this.t[this.i].value); this.i++; }
      if (kw.nFixedParams !== undefined) {
        if (params.length !== kw.nFixedParams)
          this.fail(`operator '${name}' takes exactly ${kw.nFixedParams} numeric parameters`);
      } else if (kw.kind !== 'primitive' && params.length > 1) {
        this.fail(`operator '${name}' takes at most one scalar parameter`);
      }
      if (params.length > 12) this.fail(`too many parameters for '${name}'`);
      const children = [];
      for (let c = 0; c < kw.arity; c++) {
        if (this.atEnd()) this.fail(`'${name}' is missing a child sub-expression`);
        children.push(this.evalExpr());
      }
      const k = params.length ? params[0] : 0;
      if (kw.nFixedParams !== undefined) { // validate + normalize like SDFTree::addTransform
        ShapeDocument.validateTransform(name, params);
        return this.doc.addNode({ name, keyword: name, params: ShapeDocument.normalizeTransform(name, params), k, children }).id;
      }
      return this.doc.addNode({ name, keyword: name, params, k, children }).id;
    }
    this.fail('unexpected token in expression');
  }
}

// Parse .dx3 text into a ShapeDocument. Throws Error with line number on bad input.
export function parseDx3(text) {
  const doc = new ShapeDocument();
  const env = new Map(); // binding name -> node id
  let lastExpr = null;
  const lines = text.split(/\r?\n/);
  for (let ln = 0; ln < lines.length; ln++) {
    const lineNo = ln + 1;
    let raw = lines[ln];
    // strip '#' / '//' comments
    let cut = raw.indexOf('#'); if (cut >= 0) raw = raw.slice(0, cut);
    const slash = raw.indexOf('//'); if (slash >= 0) raw = raw.slice(0, slash);
    const line = raw.trim();
    if (!line) continue;
    const toks = tokenize(line, lineNo);
    const p = new Parser(toks, lineNo, env, doc);
    let idx;
    if (toks.length >= 2 && toks[0].type === 'name' && toks[1].type === 'eq') {
      const name = toks[0].value;
      if (KEYWORDS[name]) throw new Error(`line ${lineNo}: '${name}' is a reserved keyword and cannot be bound`);
      p.i = 2;
      idx = p.evalExpr();
      env.set(name, idx); // RHS saw prior bindings only; then shadow
    } else {
      idx = p.evalExpr();
    }
    if (!p.atEnd()) throw new Error(`line ${lineNo}: trailing tokens after expression`);
    lastExpr = idx;
  }
  const rootId = env.has('root') ? env.get('root') : lastExpr;
  if (!rootId) throw new Error("no root expression (add a 'root = ...' line or a final expression)");
  doc.setRoot(rootId);
  return doc;
}

const fmtNum = (v) => {
  const s = String(v);
  return /^-?\d+$/.test(s) ? `${s}.0` : s; // keep floats float-looking in text
};

// Serialize a document back to .dx3: every non-root node as a named binding
// (topological order), then `root = <expr>` using child names. Parses back to
// an equivalent flat program.
export function writeDx3(doc) {
  if (!doc.rootId) throw new Error('writeDx3: no root');
  const usedNames = new Set();
  const uniqueName = (base) => {
    let name = base.replace(/[^A-Za-z0-9_]/g, '_') || 'node';
    if (KEYWORDS[name] || name === 'root') name += '_1';
    let candidate = name, n = 2;
    while (usedNames.has(candidate)) candidate = `${name}_${n++}`;
    usedNames.add(candidate); return candidate;
  };
  const order = []; // post-order reachable nodes
  const seen = new Set();
  const visit = (id) => {
    if (seen.has(id)) return; seen.add(id);
    for (const c of doc.nodes.get(id).children) visit(c);
    order.push(id);
  };
  visit(doc.rootId);
  const names = new Map(order.map((id) => [id, uniqueName(doc.nodes.get(id).name)]));
  const exprOf = (node) => {
    const kw = KEYWORDS[node.keyword];
    const head = node.keyword + (kw.nFixedParams !== undefined || kw.kind === 'primitive'
      ? (node.params.length ? ` ${node.params.map(fmtNum).join(' ')}` : '')
      : (node.k ? ` ${fmtNum(node.k)}` : ''));
    return [head, ...node.children.map((c) => names.get(c))].filter(Boolean).join(' ');
  };
  const lines = order.filter((id) => id !== doc.rootId)
    .map((id) => `${names.get(id)} = ${exprOf(doc.nodes.get(id))}`);
  lines.push(`root = ${exprOf(doc.nodes.get(doc.rootId))}`);
  return lines.join('\n') + '\n';
}
