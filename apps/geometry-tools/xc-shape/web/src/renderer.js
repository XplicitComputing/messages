// WebGL2 renderer for xc-shape: fullscreen-triangle raymarcher over the
// std140 NodeBlock UBO, assembled from the gold-standard headers by
// tools/assemble_shaders.py. Camera convention mirrors the desktop host:
// VP = scale(zoom) * ortho(-aspect, aspect, -1, 1) * Rotation(pitch, -yaw, 0).
import { pack } from './flatten.js';

// --- minimal column-major mat4 helpers (glm-compatible layout) -------------
// Exported for web/tests/camera.test.mjs.
export const m4identity = () => new Float32Array([1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]);
export function m4mul(a, b) { // a * b
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++)
    out[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  return out;
}
export function m4ortho(l, r, b, t) {
  const m = m4identity();
  m[0] = 2 / (r - l); m[5] = 2 / (t - b); m[10] = -1; m[12] = -(r + l) / (r - l); m[13] = -(t + b) / (t - b);
  return m;
}
export function m4scale(s) { const m = m4identity(); m[0] = s; m[5] = s; m[10] = s; return m; }
export function m4translate(x, y, z) {
  const m = m4identity(); m[12] = x; m[13] = y; m[14] = z; return m;
}
export function m4perspective(fovDeg, aspect, near, far) {
  const f = 1 / Math.tan((fovDeg * Math.PI / 180) / 2);
  const m = new Float32Array(16);
  m[0] = f / aspect; m[5] = f;
  m[10] = (far + near) / (near - far); m[11] = -1;
  m[14] = (2 * far * near) / (near - far);
  return m;
}
// Rotation(v) ported verbatim from src/gpu_implicit_render_test_3d.cpp
export function rotation(x, y, z) {
  const cx = Math.cos(x), sx = Math.sin(x), cy = Math.cos(y), sy = Math.sin(y), cz = Math.cos(z), sz = Math.sin(z);
  return new Float32Array([
    cy * cz, cz * sx * sy - cx * sz, cx * cz * sy + sx * sz, 0,
    cy * sz, cx * cz + sx * sy * sz, -cz * sx + cx * sy * sz, 0,
    -sy, cy * sx, cx * cy, 0,
    0, 0, 0, 1]);
}
export function m4inverse(m) { // general 4x4 inverse (Gauss-Jordan)
  const a = Array.from(m); const inv = m4identity();
  for (let col = 0; col < 4; col++) {
    let piv = col, best = Math.abs(a[col * 4 + col]);
    for (let r = col + 1; r < 4; r++) if (Math.abs(a[r * 4 + col]) > best) { best = Math.abs(a[r * 4 + col]); piv = r; }
    if (piv !== col) for (let k = 0; k < 4; k++) { [a[col * 4 + k], a[piv * 4 + k]] = [a[piv * 4 + k], a[col * 4 + k]]; [inv[col * 4 + k], inv[piv * 4 + k]] = [inv[piv * 4 + k], inv[col * 4 + k]]; }
    const d = a[col * 4 + col];
    for (let k = 0; k < 4; k++) { a[col * 4 + k] /= d; inv[col * 4 + k] /= d; }
    for (let r = 0; r < 4; r++) if (r !== col) {
      const f = a[r * 4 + col];
      for (let k = 0; k < 4; k++) { a[r * 4 + k] -= f * a[col * 4 + k]; inv[r * 4 + k] -= f * inv[col * 4 + k]; }
    }
  }
  return new Float32Array(inv);
}

// Quality presets trade raymarch iterations and pixel density for speed.
// The desktop renderer used a 2000-iteration cap at fixed 720x720; browsers
// pay per-pixel, so the default is balanced (160 iterations, DPR <= 1.25).
export const QUALITY_PRESETS = {
  full:     { dprCap: 2,    iterations: 256 },
  balanced: { dprCap: 1.25, iterations: 160 },
  fast:     { dprCap: 1,    iterations: 96  },
};

export class Renderer {
  constructor(canvas) {
    this.canvas = canvas;
    const gl = canvas.getContext('webgl2', { antialias: false });
    if (!gl) throw new Error('WebGL2 is not available in this browser');
    this.gl = gl;
    this.yaw = -Math.PI / 2; this.pitch = 0; this.zoom = 1;
    this.panX = 0; this.panY = 0; this.perspective = false;
    this.camDist = 3; // perspective dolly: scene sits this far in front of the camera
    this.showAxes = false; this.showBBox = false;
    this.quality = 'balanced';
    this.maxNodes = Math.min(204, Math.floor(gl.getParameter(gl.MAX_UNIFORM_BLOCK_SIZE) / 80));
    this.program = null; this.ubo = null; this.uniforms = {};
  }

  async init() {
    const gl = this.gl;
    // Fail fast with an actionable message if the context died (createShader
    // returns null on a lost context, which otherwise surfaces as a cryptic
    // shaderSource TypeError).
    if (gl.isContextLost())
      throw new Error('WebGL2 context was lost before init — check GPU/WebGL support (chrome://gpu), try another browser, or disable hardware-acceleration blocklists');
    const fetchShader = async (path) => {
      const r = await fetch(path);
      if (!r.ok) throw new Error(`failed to load ${path} (HTTP ${r.status}) — run tools/assemble_shaders.py and serve from web/`);
      return r.text();
    };
    const [vsSrc, fsSrc] = await Promise.all([fetchShader('generated/vertex.glsl'), fetchShader('generated/fragment.glsl')]);
    if (gl.isContextLost()) throw new Error('WebGL2 context was lost while loading shaders');
    const compile = (type, src) => {
      const sh = gl.createShader(type);
      if (!sh) throw new Error('gl.createShader returned null — WebGL2 context is lost; check chrome://gpu and try another browser');
      gl.shaderSource(sh, src); gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
      return sh;
    };
    this.program = gl.createProgram();
    gl.attachShader(this.program, compile(gl.VERTEX_SHADER, vsSrc));
    gl.attachShader(this.program, compile(gl.FRAGMENT_SHADER, fsSrc));
    gl.linkProgram(this.program);
    if (!gl.getProgramParameter(this.program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(this.program));
    // fullscreen triangle (positions attribute 0)
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1,0, 3,-1,0, -1,3,0]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    this.vao = vao;
    // NodeBlock UBO at binding 0. getUniformBlockIndex is core WebGL2;
    // getProgramResourceIndex is extension-only (WEBGL_program_resources)
    // and undefined on many browsers, so do not use it here.
    const blockIndex = gl.getUniformBlockIndex(this.program, 'NodeBlock');
    if (blockIndex === gl.INVALID_INDEX) throw new Error('NodeBlock uniform block not found');
    gl.uniformBlockBinding(this.program, blockIndex, 0);
    this.ubo = gl.createBuffer();
    gl.bindBuffer(gl.UNIFORM_BUFFER, this.ubo);
    gl.bufferData(gl.UNIFORM_BUFFER, 80 * this.maxNodes, gl.DYNAMIC_DRAW);
    gl.bindBufferBase(gl.UNIFORM_BUFFER, 0, this.ubo);
    for (const name of ['VP', 'invMVP', 'resolution', 'node_count', 'background', 'time',
                        'maxIterations', 'epsilon', 'clipDepth'])
      this.uniforms[name] = gl.getUniformLocation(this.program, name);
  }

  upload(program) {
    const gl = this.gl;
    gl.bindBuffer(gl.UNIFORM_BUFFER, this.ubo);
    gl.bufferData(gl.UNIFORM_BUFFER, pack(program, this.maxNodes), gl.DYNAMIC_DRAW);
    // Uniform calls apply to the *currently bound* program; bind ours first
    // (at load time nothing is bound yet, so an unbound call is silently lost
    // and node_count would stay 0 -> sdf() reports everything outside).
    gl.useProgram(this.program);
    gl.uniform1ui(this.uniforms.node_count, program.nodeCount);
    this._nodeCount = program.nodeCount;
  }

  render(timeSeconds, background = 0, clipDepth = 0) {
    const gl = this.gl;
    const preset = QUALITY_PRESETS[this.quality] ?? QUALITY_PRESETS.balanced;
    const dpr = Math.min(window.devicePixelRatio || 1, preset.dprCap);
    // Fall back to a sane size if the canvas has no layout box yet (e.g. it
    // is still being laid out); rendering into a 0-size buffer looks blank.
    const cw = this.canvas.clientWidth || this.canvas.parentElement?.clientWidth || 640;
    const ch = this.canvas.clientHeight || this.canvas.parentElement?.clientHeight || 480;
    const w = Math.max(1, Math.floor(cw * dpr));
    const h = Math.max(1, Math.floor(ch * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
    gl.viewport(0, 0, w, h);
    const aspect = w / h;
    const proj = this.perspective ? m4perspective(50, aspect, 0.1, 100) : m4ortho(-aspect, aspect, -1, 1);
    // Perspective needs a dolly: without it the camera sits at the origin,
    // inside the scene, so everything is huge/clipped.
    const dolly = this.perspective ? m4translate(0, 0, -this.camDist) : m4identity();
    const vp = m4mul(m4scale(this.zoom), m4mul(proj, m4mul(rotation(this.pitch, -this.yaw, 0), m4mul(m4translate(this.panX, this.panY, 0), dolly))));
    gl.useProgram(this.program);
    // Re-assert node_count every frame: it is cheap and immune to any
    // program-binding state left over from upload()/other draws.
    gl.uniform1ui(this.uniforms.node_count, this._nodeCount ?? 0);
    gl.uniformMatrix4fv(this.uniforms.VP, false, vp);
    gl.uniformMatrix4fv(this.uniforms.invMVP, false, m4inverse(vp));
    gl.uniform2i(this.uniforms.resolution, w, h);
    gl.uniform1ui(this.uniforms.background, background);
    gl.uniform1f(this.uniforms.time, timeSeconds);
    gl.uniform1ui(this.uniforms.maxIterations, preset.iterations);
    gl.uniform1f(this.uniforms.epsilon, 2e-4);
    gl.uniform1f(this.uniforms.clipDepth, clipDepth);
    gl.bindVertexArray(this.vao);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    if (this.showAxes || this.showBBox) this.drawOverlay(vp);
  }

  // --- axes / bounding-box overlay (simple line program, drawn on top) -----
  ensureOverlay() {
    if (this.overlayProgram) return;
    const gl = this.gl;
    const compile = (type, src) => {
      const sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
      return sh;
    };
    const prog = gl.createProgram();
    gl.attachShader(prog, compile(gl.VERTEX_SHADER,
      '#version 300 es\nlayout(location=0) in vec3 position; layout(location=1) in vec3 color;\n' +
      'uniform mat4 VP; out vec3 vColor; void main(){ vColor = color; gl_Position = VP * vec4(position, 1.0); }'));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER,
      '#version 300 es\nprecision mediump float; in vec3 vColor; out vec4 fragColor;\n' +
      'void main(){ fragColor = vec4(vColor, 0.85); }'));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
    this.overlayProgram = prog;
    this.overlayVP = gl.getUniformLocation(prog, 'VP');
    const makeLines = (segments) => { // segments: [[x,y,z,r,g,b], ...] pairs
      const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
      const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(segments.flat()), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0);
      gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12);
      return { vao, count: segments.length / 2 };
    };
    const seg = (a, b, c) => [[...a, ...c], [...b, ...c]];
    this.axesLines = makeLines([
      ...seg([-1.5, 0, 0], [1.5, 0, 0], [1, 0.25, 0.25]),
      ...seg([0, -1.5, 0], [0, 1.5, 0], [0.25, 1, 0.25]),
      ...seg([0, 0, -1.5], [0, 0, 1.5], [0.3, 0.5, 1]),
    ]);
    // Bounding box [-1,1]^3 with scale ticks at +/-0.5 along every edge.
    const corners = [[-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1],[-1,-1,1],[1,-1,1],[1,1,1],[-1,1,1]];
    const edges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
    const grey = [0.75, 0.75, 0.8];
    const bboxSegs = [];
    for (const [i, j] of edges) {
      bboxSegs.push(...seg(corners[i], corners[j], grey));
      // ticks at -0.5 and +0.5 along the edge, perpendicular in the next axis
      const axis = corners[i].findIndex((v, k) => v !== corners[j][k]);
      const tickAxis = (axis + 1) % 3;
      for (const t of [0.25, 0.75]) {
        const p = corners[i].map((v, k) => v + (corners[j][k] - v) * t);
        const a = [...p], b = [...p]; a[tickAxis] -= 0.06; b[tickAxis] += 0.06;
        bboxSegs.push(...seg(a, b, [1, 1, 1]));
      }
    }
    this.bboxLines = makeLines(bboxSegs);
  }

  drawOverlay(vp) {
    const gl = this.gl;
    this.ensureOverlay();
    gl.useProgram(this.overlayProgram);
    gl.uniformMatrix4fv(this.overlayVP, false, vp);
    gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    if (this.showAxes) { gl.bindVertexArray(this.axesLines.vao); gl.drawArrays(gl.LINES, 0, this.axesLines.count * 2); }
    if (this.showBBox) { gl.bindVertexArray(this.bboxLines.vao); gl.drawArrays(gl.LINES, 0, this.bboxLines.count * 2); }
    gl.disable(gl.BLEND);
  }
}
