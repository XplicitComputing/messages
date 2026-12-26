// xcw_view.js -- shared WebGL2 view for the xc-world viewer and editor.
//
// Upload contract: a flattened program (post-order; deps < self) plus the sea radius in
// world metres. All leaf geometry is divided by the sea radius on upload so the shader
// works in normalized units where sea level == 1.0 exactly -- fp32 stays precise at O(1)
// magnitudes instead of ~6.4e6 m. Unit-vector parameters (torus axis, plane normal) are
// NOT scaled; length-like parameters and operator k values are.
(function (global) {
  "use strict";

  const OP = { SPHERE2: 60, CAPSULE4: 65, ELLIPSOID3: 70, TORUS3: 95, CUBOID2: 50, PLANE3: 28 };

  function normalizeNode(nd, invR) {
    const out = { op: nd.op, value: (nd.value || 0) * invR,
                  deps: nd.deps.slice(), center: null, params: null };
    if (!nd.deps.length && nd.center) {
      out.center = [nd.center[0] * invR, nd.center[1] * invR, nd.center[2] * invR];
      const p = (nd.params || [0, 0, 0, 0, 0, 0, 0, 0]).slice();
      switch (out.op) {
        case OP.TORUS3:                       // axis stays unit; major + tube scale
          p[3] *= invR; out.value = nd.value * invR; break;
        case OP.CAPSULE4:
        case OP.ELLIPSOID3:
        case OP.CUBOID2:
          p[0] *= invR; p[1] *= invR; p[2] *= invR; break;
        default: break;                       // SPHERE2/PLANE3: value already scaled
      }
      out.params = p;
    } else if (!nd.deps.length) {
      out.center = [0, 0, 0];
      out.params = [0, 0, 0, 0, 0, 0, 0, 0];
    }
    return out;
  }

  function create(canvas, opts) {
    opts = opts || {};
    const gl = canvas.getContext("webgl2", { antialias: false, preserveDrawingBuffer: true });
    if (!gl) throw new Error("WebGL2 unavailable -- this viewer needs a WebGL2 context");

    function compile(type, src) {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
        throw new Error("shader compile: " + gl.getShaderInfoLog(s));
      }
      return s;
    }
    const prog = gl.createProgram();
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, XCWSHADER.VERT));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, XCWSHADER.FRAG));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      throw new Error("program link: " + gl.getProgramInfoLog(prog));
    }
    gl.useProgram(prog);

    const U = {};
    for (const name of ["u_res", "u_camPos", "u_camBasis", "u_fovTan", "u_progTex",
                        "u_nodeCount", "u_steps", "u_sunDir", "u_relief", "u_showWater"]) {
      U[name] = gl.getUniformLocation(prog, name);
    }

    const tex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);

    const state = {
      program: null, nodeCount: 0,
      yaw: 0.6, pitch: 0.25, dist: 3.1,
      steps: opts.steps || 160,
      sunAz: 0.9, sunEl: 0.45,
      showWater: true,
      reliefNorm: 0.04,
      fovTan: Math.tan(22.5 * Math.PI / 180),
      seaRadiusM: 6371000.0
    };

    function upload(program, seaRadiusM) {
      const invR = 1.0 / seaRadiusM;
      state.program = program.nodes.map(nd => normalizeNode(nd, invR));
      state.nodeCount = state.program.length;
      state.seaRadiusM = seaRadiusM;
      if (state.nodeCount > 512) {
        throw new Error("node count " + state.nodeCount + " exceeds shader capacity 512");
      }
      const rows = state.nodeCount * 4;
      const data = new Float32Array(4 * rows);
      for (let i = 0; i < state.nodeCount; i++) {
        const nd = state.program[i];
        const d0 = nd.deps.length > 0 ? nd.deps[0] : -1;
        const d1 = nd.deps.length > 1 ? nd.deps[1] : -1;
        data[(i * 4 + 0) * 4 + 0] = nd.op;
        data[(i * 4 + 0) * 4 + 1] = nd.value;
        data[(i * 4 + 0) * 4 + 2] = d0;
        data[(i * 4 + 0) * 4 + 3] = d1;
        const c = nd.center || [0, 0, 0];
        const p = nd.params || [0, 0, 0, 0, 0, 0, 0, 0];
        data[(i * 4 + 1) * 4 + 0] = c[0];
        data[(i * 4 + 1) * 4 + 1] = c[1];
        data[(i * 4 + 1) * 4 + 2] = c[2];
        data[(i * 4 + 1) * 4 + 3] = p[0];
        data[(i * 4 + 2) * 4 + 0] = p[1];
        data[(i * 4 + 2) * 4 + 1] = p[2];
        data[(i * 4 + 2) * 4 + 2] = p[3];
        data[(i * 4 + 2) * 4 + 3] = p[4];
        data[(i * 4 + 3) * 4 + 0] = p[5];
        data[(i * 4 + 3) * 4 + 1] = p[6];
        data[(i * 4 + 3) * 4 + 2] = p[7];
        data[(i * 4 + 3) * 4 + 3] = 0;
      }
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, 4, rows, 0, gl.RGBA, gl.FLOAT, data);
    }

    function cameraBasis() {
      const cp = Math.cos(state.pitch), sp = Math.sin(state.pitch);
      const cy = Math.cos(state.yaw), sy = Math.sin(state.yaw);
      const ro = [state.dist * cp * sy, state.dist * sp, state.dist * cp * cy];
      const fwd = [-ro[0], -ro[1], -ro[2]];
      const fn = Math.hypot(fwd[0], fwd[1], fwd[2]);
      fwd[0] /= fn; fwd[1] /= fn; fwd[2] /= fn;
      // right = normalize(cross(fwd, worldUp)); cross(f,[0,1,0]) == (-f.z, 0, f.x)
      let rx = -fwd[2], ry = 0.0, rz = fwd[0];
      const rn = Math.hypot(rx, ry, rz) || 1;
      rx /= rn; ry /= rn; rz /= rn;
      const ux = ry * fwd[2] - rz * fwd[1];
      const uy = rz * fwd[0] - rx * fwd[2];
      const uz = rx * fwd[1] - ry * fwd[0];
      return { ro, basis: [rx, ux, fwd[0], ry, uy, fwd[1], rz, uz, fwd[2]] };
    }

    function render() {
      gl.useProgram(prog);
      const w = canvas.width, h = canvas.height;
      gl.viewport(0, 0, w, h);
      gl.uniform2f(U.u_res, w, h);
      const cam = cameraBasis();
      gl.uniform3f(U.u_camPos, cam.ro[0], cam.ro[1], cam.ro[2]);
      gl.uniformMatrix3fv(U.u_camBasis, false, new Float32Array(cam.basis));
      gl.uniform1f(U.u_fovTan, state.fovTan);
      gl.uniform1i(U.u_progTex, 0);
      gl.uniform1i(U.u_nodeCount, state.nodeCount);
      gl.uniform1i(U.u_steps, state.steps);
      const sa = state.sunAz, se = state.sunEl;
      gl.uniform3f(U.u_sunDir, Math.cos(se) * Math.sin(sa), Math.sin(se),
                   Math.cos(se) * Math.cos(sa));
      gl.uniform1f(U.u_relief, state.reliefNorm);
      gl.uniform1f(U.u_showWater, state.showWater ? 1 : 0);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }

    // --- orbit controls -------------------------------------------------------
    let dragging = false, lx = 0, ly = 0;
    canvas.addEventListener("pointerdown", (e) => {
      dragging = true; lx = e.clientX; ly = e.clientY;
      canvas.setPointerCapture(e.pointerId);
    });
    canvas.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      state.yaw += (e.clientX - lx) * 0.005;
      state.pitch = Math.min(1.45, Math.max(-1.45, state.pitch + (e.clientY - ly) * 0.005));
      lx = e.clientX; ly = e.clientY;
    });
    canvas.addEventListener("pointerup", (e) => {
      dragging = false;
      if (canvas.hasPointerCapture(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
    });
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      state.dist *= Math.exp(e.deltaY * 0.0012);
      state.dist = Math.min(20, Math.max(1.35, state.dist));
    }, { passive: false });

    function resize() {
      const dpr = Math.min(2, global.devicePixelRatio || 1);
      const w = Math.floor(canvas.clientWidth * dpr), h = Math.floor(canvas.clientHeight * dpr);
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    }

    return { gl, state, upload, render, resize, cameraBasis };
  }

  global.XCWVIEW = { create, normalizeNode };
})(typeof window !== "undefined" ? window : globalThis);
