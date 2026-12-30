// xc-shape UI: tree panel, inspector, flat-program view over a WebGL2 viewport.
import { KEYWORDS, keywordByCode } from './schema.js';
import { ShapeDocument } from './document.js';
import { flatten } from './flatten.js';
import { parseDx3, writeDx3 } from './dx3.js';
import { encodeXcg } from './xcg.js';
import { evaluate } from './evaluator.js';
import { Renderer } from './renderer.js';

const $ = (id) => document.getElementById(id);
const SHAPES = ['ball', 'basket', 'cheese', 'morph', 'trivet', 'wiggly', 'offset'];
let doc = null, selectedId = null, program = null;
let gateSync = () => {}; // assigned in init(); refresh() re-evaluates control gating
const renderer = new Renderer($('view'));

function setStatus(msg) { $('status').textContent = msg; }

async function loadShape(name) {
  try {
    const text = await fetch(`shapes/${name}.dx3`).then((r) => { if (!r.ok) throw new Error(r.status); return r.text(); });
    doc = parseDx3(text);
    selectedId = doc.rootId;
    refresh();
    setStatus(`${name}.dx3 loaded`);
  } catch (e) { setStatus(`load failed: ${e.message}`); }
}

function refresh() {
  if (!doc) return;
  // Isolate view: render only the selected subtree (root when nothing is
  // selected). The full tree stays editable in the navigator.
  const isolateId = selectedId && doc.nodes.has(selectedId) ? selectedId : null;
  try {
    program = flatten(doc, renderer.maxNodes, isolateId);
    renderer.upload(program);
    $('budget').textContent = `${program.nodeCount} / ${renderer.maxNodes} nodes`;
  } catch (e) { setStatus(`flatten failed: ${e.message}`); }
  renderTree(); renderInspector(); renderFlat();
  gateSync();
}

function renderTree() {
  const el = $('tree'); el.innerHTML = '';
  if (!doc || !doc.rootId) return;
  const walk = (id, depth) => {
    const n = doc.nodes.get(id); if (!n) return;
    const row = document.createElement('div');
    row.className = 'tree-row' + (id === selectedId ? ' selected' : '');
    row.style.paddingLeft = `${0.4 + depth * 1.2}rem`;
    row.innerHTML = `<span class="op">${n.keyword}</span> <span>${n.name}</span>`;
    row.onclick = () => {
      selectedId = id;
      const n = doc.nodes.get(id);
      $('wrap-hint').textContent = `Combines '${n.name}' (${n.keyword}) in the chosen operator.`;
      refresh(); // re-flatten with the new isolate root (was missing: clicks did not update the scene)
    };
    el.appendChild(row);
    n.children.forEach((c) => walk(c, depth + 1));
  };
  walk(doc.rootId, 0);
}

function renderInspector() {
  const el = $('inspector'); el.innerHTML = '';
  const node = doc?.nodes.get(selectedId);
  if (!node) { el.innerHTML = '<p class="hint">Select a node in the tree.</p>'; return; }
  const kw = KEYWORDS[node.keyword];
  const title = document.createElement('h3');
  title.textContent = `${node.keyword} (${node.name})`; el.appendChild(title);
  // Type change: same kind + arity only (children and k are preserved).
  const typeRow = document.createElement('div'); typeRow.className = 'field';
  typeRow.innerHTML = '<label>type</label>';
  const typeSelect = document.createElement('select');
  for (const [name, candidate] of Object.entries(KEYWORDS))
    if (candidate.kind === kw.kind && candidate.arity === kw.arity)
      typeSelect.add(new Option(name, name));
  typeSelect.value = node.keyword;
  typeSelect.onchange = () => {
    try { doc.changeType(selectedId, typeSelect.value); refresh(); }
    catch (e) { setStatus(e.message); renderInspector(); }
  };
  typeRow.appendChild(typeSelect); el.appendChild(typeRow);
  const editParam = (index, value) => {
    node.params[index] = Number(value);
    try { ShapeDocument.validateTransform(node.keyword, node.params); } catch (e) { setStatus(e.message); return; }
    refresh();
  };
  // Slider window around the default: includes 0 and the default with headroom.
  const sliderWindow = (field) => {
    const d = field.def; const pad = Math.max(Math.abs(d), 0.1) * 0.25;
    return [Math.min(0, d) - pad, Math.max(0, d) + pad];
  };
  if (kw.fields) kw.fields.forEach((field, i) => {
    const step = Math.abs(field.def) < 0.1 ? 0.001 : 0.01; // fine spin for small params
    const row = document.createElement('div'); row.className = 'field';
    row.innerHTML = `<label>${field.name}</label>`;
    const [lo, hi] = sliderWindow(field);
    const slider = document.createElement('input');
    slider.type = 'range'; slider.min = lo; slider.max = hi; slider.step = step;
    slider.value = node.params[i] ?? field.def;
    const input = document.createElement('input'); input.type = 'number'; input.step = step;
    input.value = node.params[i] ?? field.def;
    slider.oninput = () => { input.value = slider.value; };
    slider.onchange = () => editParam(i, slider.value);
    input.onchange = () => { slider.value = input.value; editParam(i, input.value); };
    row.append(slider, input); el.appendChild(row);
  });
  if (kw.kind !== 'primitive' && kw.nFixedParams === undefined) {
    const row = document.createElement('div'); row.className = 'field';
    row.innerHTML = `<label>${kw.kLabel ?? 'k'}</label>`;
    const input = document.createElement('input'); input.type = 'number'; input.step = 0.01; input.value = node.k;
    input.onchange = () => { node.k = Number(input.value); refresh(); };
    row.appendChild(input); el.appendChild(row);
  }
  // Duplicate / Delete are always available (except deleting the root).
  // Duplicate inserts an independent copy next to the original via union,
  // so edits to one never affect the other.
  const btns = document.createElement('div');
  const dup = document.createElement('button'); dup.textContent = 'Duplicate subtree';
  dup.title = 'Insert an independent copy of this subtree next to the original (via union)';
  dup.onclick = () => {
    try {
      const copyId = doc.duplicate(selectedId);
      const join = doc.addNode({ name: `union_${node.name}`, keyword: 'union', children: [selectedId, copyId] });
      const parent = doc.findParent(selectedId);
      if (parent) doc.replaceChild(parent.id, selectedId, join.id); else doc.setRoot(join.id);
      selectedId = copyId; refresh();
      setStatus(`duplicated '${node.name}' as an independent copy`);
    } catch (e) { setStatus(e.message); }
  };
  const del = document.createElement('button'); del.textContent = 'Delete';
  del.disabled = selectedId === doc.rootId;
  del.title = del.disabled ? 'The root cannot be deleted' : 'Remove this node, promoting a substitute into its place';
  del.onclick = () => {
    try { doc.removeNode(selectedId); selectedId = doc.rootId; refresh(); }
    catch (e) { setStatus(e.message); }
  };
  btns.append(dup, del); el.appendChild(btns);
}

function renderFlat() {
  const table = $('flat-table');
  if (!program) { table.innerHTML = ''; return; }
  table.innerHTML = '<tr><th>#</th><th>op</th><th>L</th><th>R</th><th>k</th></tr>' +
    program.nodes.map((n, i) => {
      const name = keywordByCode.get(n.op)?.name ?? n.op;
      return `<tr><td>${i}</td><td>${name}</td><td>${n.left}</td><td>${n.right}</td><td>${n.k}</td></tr>`;
    }).join('');
}

function fillSelects() {
  const prim = $('prim-select'), wrap = $('wrap-select');
  for (const [name, kw] of Object.entries(KEYWORDS)) {
    if (kw.kind === 'primitive') prim.add(new Option(name, name));
    if (kw.kind !== 'primitive') wrap.add(new Option(`${name} (${kw.arity})`, name));
  }
  for (const s of SHAPES) $('shape-select').add(new Option(s, s));
}

function init() {
  fillSelects();
  // Context loss (GPU reset, driver hiccup) is recoverable: preventDefault
  // opts into restoration, then rebuild the program and reload the shape.
  $('view').addEventListener('webglcontextlost', (e) => {
    e.preventDefault();
    setStatus('WebGL context lost — waiting for restore…');
  });
  $('view').addEventListener('webglcontextrestored', () => {
    renderer.init().then(() => loadShape($('shape-select').value || 'basket'))
      .catch((err) => setStatus(`renderer failed after restore: ${err.message}`));
  });
  renderer.init().then(() => loadShape('basket')).catch((e) => setStatus(`renderer failed: ${e.message}`));
  $('shape-select').onchange = (e) => loadShape(e.target.value);
  $('add-prim').onclick = () => {
    if (!doc) return;
    const kwName = $('prim-select').value;
    try {
      const node = doc.insertPrimitive(selectedId, kwName);
      selectedId = node.id; refresh();
      setStatus(`added ${kwName} next to selection`);
    } catch (e) { setStatus(e.message); }
  };
  $('wrap-btn').onclick = () => {
    if (!doc || !selectedId) return;
    const kwName = $('wrap-select').value; const kw = KEYWORDS[kwName];
    try {
      const target = doc.nodes.get(selectedId);
      const wrapper = doc.combine(selectedId, kwName);
      selectedId = wrapper.id; refresh();
      setStatus(`combined '${target.name}' in ${kwName}${kw.arity === 2 ? ' (left child; new sphere is right)' : ''}`);
    } catch (e) { setStatus(e.message); }
  };
  $('export-btn').onclick = () => {
    if (!doc) return;
    const blob = new Blob([writeDx3(doc)], { type: 'text/plain' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'shape.dx3'; a.click();
  };
  $('export-xcg-btn').onclick = () => {
    if (!doc) return;
    try {
      const blob = new Blob([encodeXcg(doc)], { type: 'application/octet-stream' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'shape.xcg'; a.click();
    } catch (e) { setStatus(`export failed: ${e.message}`); }
  };
  $('import-file').onchange = async (e) => {
    const file = e.target.files[0]; if (!file) return;
    try { doc = parseDx3(await file.text()); selectedId = doc.rootId; refresh(); setStatus(`${file.name} imported`); }
    catch (err) { setStatus(`import failed: ${err.message}`); }
  };
  // Camera: drag to orbit, Ctrl+drag to pan, wheel to zoom.
  const canvas = $('view'); let dragging = false, lastX = 0, lastY = 0;
  canvas.addEventListener('pointerdown', (e) => { dragging = true; lastX = e.clientX; lastY = e.clientY; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener('pointermove', (e) => {
    if (!dragging) return;
    const dx = e.clientX - lastX, dy = e.clientY - lastY;
    if (e.ctrlKey || e.metaKey) {
      // Pan in world units: ortho spans 2*aspect x 2 over the canvas.
      const aspect = canvas.clientWidth / Math.max(1, canvas.clientHeight);
      renderer.panX += dx * (2 * aspect) / (canvas.clientWidth * renderer.zoom);
      renderer.panY -= dy * 2 / (canvas.clientHeight * renderer.zoom);
    } else {
      renderer.yaw += dx * 0.005 / renderer.zoom;
      renderer.pitch -= dy * 0.005 / renderer.zoom; // drag up tilts view up
    }
    lastX = e.clientX; lastY = e.clientY;
  });
  canvas.addEventListener('pointerup', () => { dragging = false; });
  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    if (renderer.perspective) {
      // Perspective zoom dollies the camera instead of scaling the frustum.
      renderer.camDist *= e.deltaY < 0 ? 1 / 1.05 : 1.05;
      renderer.camDist = Math.min(10, Math.max(1, renderer.camDist));
    } else {
      renderer.zoom *= e.deltaY < 0 ? 1.01 : 1 / 1.01;
      renderer.zoom = Math.min(3, Math.max(0.9, renderer.zoom));
    }
  }, { passive: false });
  // Gate controls that need a document / selection, so the required
  // order of operations is enforced rather than discovered by error.
  const syncGating = () => {
    $('add-prim').disabled = !doc;
    $('wrap-btn').disabled = !doc || !selectedId || !doc.nodes.has(selectedId);
    $('wrap-select').disabled = $('wrap-btn').disabled;
    $('export-btn').disabled = !doc;
    $('export-xcg-btn').disabled = !doc;
  };
  gateSync = syncGating;
  syncGating();
  $('quality-select').onchange = (e) => { renderer.quality = e.target.value; };
  $('perspective-toggle').onchange = (e) => { renderer.perspective = e.target.checked; };
  $('axes-toggle').onchange = (e) => { renderer.showAxes = e.target.checked; };
  $('bbox-toggle').onchange = (e) => { renderer.showBBox = e.target.checked; };
  $('reset-view').onclick = () => {
    renderer.yaw = -Math.PI / 2; renderer.pitch = 0; renderer.zoom = 1;
    renderer.panX = 0; renderer.panY = 0; renderer.perspective = false; renderer.camDist = 3;
    renderer.quality = 'balanced';
    $('perspective-toggle').checked = false;
    $('bg-select').value = '0'; $('clip-z').value = 0; $('quality-select').value = 'balanced';
    syncClipControl();
  };
  // With background "none" there is no clip plane, so the z control is inert.
  const syncClipControl = () => { $('clip-z').disabled = $('bg-select').value === '0'; };
  $('bg-select').onchange = syncClipControl;
  syncClipControl();
  let prevT = null, fpsEma = 0, frameCount = 0;
  const loop = (t) => {
    if (prevT !== null) {
      const dt = t - prevT; // ms
      fpsEma = fpsEma ? fpsEma * 0.9 + dt * 0.1 : dt;
      if (++frameCount % 30 === 0 && fpsEma > 0)
        $('fps').textContent = `${Math.round(1000 / fpsEma)} fps`;
    }
    prevT = t;
    if (renderer.program && program) {
      renderer.render(t / 1000, Number($('bg-select').value), Number($('clip-z').value) || 0);
      try { const probeRoot = selectedId && doc.nodes.has(selectedId) ? selectedId : doc.rootId; $('probe').textContent = `sdf(0,0,0) = ${evaluate(doc, probeRoot, [0, 0, 0]).toFixed(4)}`; }
      catch { $('probe').textContent = ''; }
    }
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
}
init();
