// renderer -- the WebGL2 scene: one program, the xcompute-client-derived GLSL
// served by the backend (env.shaders), driven by the style.h bitfield.
//
// Division of labor: main.js owns semantics (which frame, which colors, which
// clip state); this module owns GPU mechanics -- buffers, VAOs, uniforms and
// draw passes. Attribute locations come from env.attribute_locations (bound
// before link), so CPU and GPU can never disagree about the layout.
//
// Passes per frame:
//   1. skin    -- surface triangles or point cloud (style bits select mode)
//   2. slab    -- cell-slice faces, composited OVER the skin with depth test
//                 off (desktop parity: cells AND remaining clipped faces stay
//                 visible together); clip/region uniforms are deactivated for
//                 this pass exactly as the desktop overlay ignored them
//   3. edges   -- slab element edges as black LINES under UNIFORM_COLOR
//
// WebGL state discipline: every enabled attribute array owns a real buffer in
// its VAO before any draw; unused attributes stay disabled on explicit generic
// constants, so no pass can read an undefined stream.

import { faceNormals } from "./coloring.js";

// xcompute-client look defaults (ported from the desktop GPU view's state)
const LOOK = { saturation: 1.0, shading: 0.6, specular: 0.15, alpha: 1.0, width: 4.0 };
const FILL_DEFAULT = [0.75, 0.78, 0.82, 1.0];   // desktop GPU view's fillcolor default

const IDENTITY = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);

/** Attribute component counts (shader declarations are the source of truth). */
const ATTR_SIZE = { positions: 3, colors: 4, normals: 3, tcoords: 3,
                    displacements: 3, centroids: 3, regions: 1 };

export class GlRenderer {
    constructor(canvas, env) {
        this.canvas = canvas;
        this.env = env;
        const gl = canvas.getContext("webgl2", { antialias: true, alpha: false });
        if (!gl) throw new Error("WebGL2 is not available in this browser");
        this.gl = gl;

        this.prog = this._link(env.shaders.vertex, env.shaders.fragment);
        this.u = {};                       // uniform location cache by name
        for (const name of ["style", "M", "VP", "width", "time", "scale", "resolution",
                            "u_clip_origin", "u_clip_normal", "u_clip_active",
                            "u_clip_box_lo", "u_clip_box_hi", "u_clip_box_active",
                            "u_region_sel", "u_region_active", "tex", "fillcolor",
                            "alpha", "saturation", "shading", "specular"]) {
            this.u[name] = gl.getUniformLocation(this.prog, name);
        }

        // inert 1x1 white texture keeps the TEXTURE_RGBA branch harmless
        this.tex = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, this.tex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE,
                      new Uint8Array([255, 255, 255, 255]));

        this.buffers = new Map();          // `${vao}:${attr}` -> WebGLBuffer
        this._createVaos();

        this.clearColor = env.theme.clear_dark.slice();   // charcoal by default (two-tone dark)
        this.mode = "surface";             // "surface" | "points"
        this.nTris = 0;
        this.nPoints = 0;
        this.indexCount = 0;
        this.slab = null;                  // {nTris, nEdges} when loaded
    }

    /** (Re)create the empty per-pass VAOs; used by the constructor and reset. */
    _createVaos() {
        this.vaos = {};
        for (const key of ["vaoSkin", "vaoSlabTri", "vaoSlabEdge"]) {
            this.vaos[key] = this.gl.createVertexArray();
        }
    }

    /** Drop all GPU geometry state -- reopening a session must never leave a
     *  previous mesh (or a stale slab) on screen. */
    reset() {
        const gl = this.gl;
        for (const buf of this.buffers.values()) gl.deleteBuffer(buf);
        this.buffers.clear();
        if (this.indexBuf) { gl.deleteBuffer(this.indexBuf); this.indexBuf = null; }
        for (const key of Object.keys(this.vaos)) gl.deleteVertexArray(this.vaos[key]);
        this._createVaos();
        this.mode = "surface";
        this.nTris = 0; this.nPoints = 0; this.indexCount = 0; this.slab = null;
        this._drawKey = null;
    }

    // -- program / VAO plumbing ------------------------------------------- //

    _link(vsSrc, fsSrc) {
        const gl = this.gl;
        const compile = (type, src) => {
            const sh = gl.createShader(type);
            gl.shaderSource(sh, src);
            gl.compileShader(sh);
            if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
                throw new Error(`shader compile failed:\n${gl.getShaderInfoLog(sh)}`);
            }
            return sh;
        };
        const prog = gl.createProgram();
        gl.attachShader(prog, compile(gl.VERTEX_SHADER, vsSrc));
        gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, fsSrc));
        for (const [name, loc] of Object.entries(this.env.attribute_locations)) {
            gl.bindAttribLocation(prog, loc, name);      // explicit: no driver drift
        }
        gl.linkProgram(prog);
        if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
            throw new Error(`program link failed:\n${gl.getProgramInfoLog(prog)}`);
        }
        return prog;
    }

    /** Bind a VAO once and pin the attributes this pass does NOT stream to
     *  explicit generic constants (disabled arrays -- never undefined reads). */
    _prepareVao(key, streamedAttrs) {
        const gl = this.gl;
        gl.bindVertexArray(this.vaos[key]);
        for (const [name, loc] of Object.entries(this.env.attribute_locations)) {
            if (streamedAttrs.includes(name)) continue;
            gl.disableVertexAttribArray(loc);
            if (name === "colors") gl.vertexAttrib4f(loc, 0, 0, 0, 1);
            else if (name === "regions") gl.vertexAttrib1f(loc, -1.0);
            else gl.vertexAttrib3f(loc, 0, 0, 0);        // normals/tcoords/displacements/centroids
        }
    }

    /** Upload one streamed attribute inside its VAO (binds the VAO first). */
    _upload(vaoKey, attrName, data) {
        const gl = this.gl;
        const key = `${vaoKey}:${attrName}`;
        let buf = this.buffers.get(key);
        if (!buf) { buf = gl.createBuffer(); this.buffers.set(key, buf); }
        gl.bindVertexArray(this.vaos[vaoKey]);
        gl.bindBuffer(gl.ARRAY_BUFFER, buf);
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
        const loc = this.env.attribute_locations[attrName];
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, ATTR_SIZE[attrName], gl.FLOAT, false, 0, 0);
        return buf;
    }

    // -- geometry ----------------------------------------------------------- //

    /** Upload the session's display surface (or point cloud) once. Every
     *  attribute the shader reads gets a real buffer in this mode. */
    setGeometry(geom) {
        const gl = this.gl;
        this.mode = geom.mode;

        if (geom.mode === "points") {
            const n = geom.nodes.length / 3;
            this.nPoints = n; this.nTris = 0; this.indexCount = 0;
            this._prepareVao("vaoSkin", ["positions", "colors", "normals", "centroids", "regions"]);
            this._upload("vaoSkin", "positions", geom.nodes);                       // [m]
            const zerosN = new Float32Array(n * 3);
            this._upload("vaoSkin", "normals", zerosN);        // no SHADED pass on points
            this._upload("vaoSkin", "centroids", zerosN);      // clip inert for clouds
            this._upload("vaoSkin", "regions", new Float32Array(n).fill(-1));
            const neutral = new Float32Array(n * 4);
            for (let i = 0; i < n; i += 1) {                   // neutral until first frame
                neutral[4 * i] = 0.75; neutral[4 * i + 1] = 0.78;
                neutral[4 * i + 2] = 0.82; neutral[4 * i + 3] = 1;
            }
            this._upload("vaoSkin", "colors", neutral);
            gl.bindVertexArray(null);
            return;
        }

        const nTris = geom.tris.length / 3;
        this.nTris = nTris; this.nPoints = 0;
        // expanded layout: triangle t owns vertices 3t..3t+2 (desktop GPU parity)
        const pos = new Float32Array(nTris * 9);
        for (let t = 0; t < nTris; t += 1) {
            for (let k = 0; k < 3; k += 1) {
                const src = 3 * geom.tris[3 * t + k], dst = 9 * t + 3 * k;
                pos[dst] = geom.nodes[src];
                pos[dst + 1] = geom.nodes[src + 1];
                pos[dst + 2] = geom.nodes[src + 2];
            }
        }
        this._prepareVao("vaoSkin", ["positions", "colors", "normals", "centroids", "regions"]);
        this._upload("vaoSkin", "positions", pos);
        this._upload("vaoSkin", "normals", faceNormals(geom.nodes, geom.tris));   // global space
        // The blob stores centroids/regions PER ELEMENT (one triple/id per
        // triangle); the expanded layout has 3 vertices per triangle, so both
        // streams are repeated across each triangle's vertices -- an attribute
        // short of the drawn vertex count would INVALID_OPERATION the draw.
        const cents = new Float32Array(nTris * 9);
        const regs = new Float32Array(nTris * 3);
        for (let t = 0; t < nTris; t += 1) {
            for (let v = 0; v < 3; v += 1) {
                cents.set(geom.centroids.subarray(3 * t, 3 * t + 3), 9 * t + 3 * v);
                regs[3 * t + v] = geom.regions[t];   // ids are small ints: exact in f32
            }
        }
        this._upload("vaoSkin", "centroids", cents);   // element centroid [m]
        this._upload("vaoSkin", "regions", regs);

        // colors start neutral until the first frame arrives
        const zeros = new Float32Array(nTris * 12);
        for (let t = 0; t < nTris; t += 1) {
            for (let v = 0; v < 3; v += 1) {
                const o = t * 12 + v * 4;
                zeros[o] = 0.75; zeros[o + 1] = 0.78; zeros[o + 2] = 0.82; zeros[o + 3] = 1;
            }
        }
        this._upload("vaoSkin", "colors", zeros);

        // identity index buffer, owned by vaoSkin (element binding is VAO state)
        const idx = new Uint32Array(nTris * 3);
        for (let i = 0; i < idx.length; i += 1) idx[i] = i;
        if (this.indexBuf) gl.deleteBuffer(this.indexBuf);   // no leak on reopen
        this._drawKey = null;                                // fresh identity buffer
        this.indexBuf = gl.createBuffer();
        gl.bindVertexArray(this.vaos.vaoSkin);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.indexBuf);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
        this.indexCount = nTris * 3;
        gl.bindVertexArray(null);
    }

    /** Per-vertex RGBA attribute update (frame / range / cmap / region-color). */
    setColors(colorArray) {
        if (!colorArray || !colorArray.length) return;
        this._upload("vaoSkin", "colors", colorArray);
    }

    /** Cap-cull draw list: kept triangle ids (null = all). Vertex indices are
     *  rebuilt here so the buffer stays a pure index stream. The identity case
     *  is guarded by state key -- camera moves must not re-upload buffers when
     *  nothing is culled; explicit lists always upload (they are rare and
     *  correctness outranks their rebuild cost). */
    setDrawList(triIds) {
        const gl = this.gl;
        if (!this.indexBuf || !this.nTris) return;
        if (!triIds && this._drawKey === "all") return;   // identity already in place
        this._drawKey = triIds ? null : "all";
        gl.bindVertexArray(this.vaos.vaoSkin);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.indexBuf);
        let idx;
        if (!triIds) {
            idx = new Uint32Array(this.nTris * 3);
            for (let i = 0; i < idx.length; i += 1) idx[i] = i;
        } else {
            idx = new Uint32Array(triIds.length * 3);
            for (let t = 0; t < triIds.length; t += 1) {
                idx[3 * t] = 3 * triIds[t];
                idx[3 * t + 1] = 3 * triIds[t] + 1;
                idx[3 * t + 2] = 3 * triIds[t] + 2;
            }
        }
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
        this.indexCount = idx.length;
        gl.bindVertexArray(null);
    }

    /** Cell-slab overlay buffers (lazy: fetched on first enable). */
    setSlab(slabPositions, slabColors, edgePositions) {
        if (!slabPositions || !slabPositions.length) { this.slab = null; return; }
        const nVerts = slabPositions.length / 3;
        this._prepareVao("vaoSlabTri", ["positions", "colors", "normals"]);
        this._upload("vaoSlabTri", "positions", slabPositions);
        this._upload("vaoSlabTri", "colors", slabColors);
        this._upload("vaoSlabTri", "normals", new Float32Array(nVerts * 3));  // flat look
        let nEdges = 0;
        if (edgePositions && edgePositions.length) {
            this._prepareVao("vaoSlabEdge", ["positions"]);
            this._upload("vaoSlabEdge", "positions", edgePositions);
            nEdges = edgePositions.length / 6;
        }
        this.gl.bindVertexArray(null);
        this.slab = { nTris: nVerts / 3, nEdges };
    }

    clearSlab() { this.slab = null; }

    // -- frame --------------------------------------------------------------- //

    resize(width, height) {
        const dpr = Math.min(window.devicePixelRatio || 1, 2);   // cap DPR: perf + crispness
        const w = Math.max(1, Math.round(width * dpr));
        const h = Math.max(1, Math.round(height * dpr));
        if (this.canvas.width !== w || this.canvas.height !== h) {
            this.canvas.width = w;
            this.canvas.height = h;
        }
        return { w, h };
    }

    /** One frame. state: {camera, usePerspective, styleBits, clipUniforms,
     *  timeS, showSlab}. */
    render(state) {
        const gl = this.gl;
        const { w, h } = this.resize(this.canvas.clientWidth || 800,
                                     this.canvas.clientHeight || 600);
        gl.viewport(0, 0, w, h);
        gl.clearColor(...this.clearColor);
        gl.enable(gl.DEPTH_TEST);
        gl.depthFunc(gl.LEQUAL);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

        const cam = state.camera;
        const vp = cam.viewProjection(w, h, state.usePerspective);
        gl.useProgram(this.prog);
        this._setCommonUniforms(state, vp, w, h);

        // -- pass 1: skin ---------------------------------------------------- //
        gl.bindVertexArray(this.vaos.vaoSkin);
        if (this.mode === "points") {
            gl.drawArrays(gl.POINTS, 0, this.nPoints);
        } else if (this.indexCount) {
            gl.drawElements(gl.TRIANGLES, this.indexCount, gl.UNSIGNED_INT, 0);
        }

        // -- passes 2+3: slab overlay (composited over the skin) ------------- //
        if (state.showSlab && this.slab) {
            gl.disable(gl.DEPTH_TEST);           // desktop "composed OVER" parity
            const saved = state.clipUniforms;
            state.clipUniforms = inactiveClip();  // slab ignores clip/region (parity)
            this._setCommonUniforms(state, vp, w, h);

            const perspBit = state.usePerspective ? this.env.style_bits.PERSPECTIVE : 0;
            gl.bindVertexArray(this.vaos.vaoSlabTri);
            gl.uniform1i(this.u.style, (this.env.style_bits.VARYING_COLOR
                | this.env.style_bits.FILL | this.env.style_bits.VIEW_PROJECTION
                | perspBit) | 0);
            gl.drawArrays(gl.TRIANGLES, 0, this.slab.nTris * 3);

            if (this.slab.nEdges) {
                gl.bindVertexArray(this.vaos.vaoSlabEdge);
                gl.uniform1i(this.u.style, (this.env.style_bits.UNIFORM_COLOR
                    | this.env.style_bits.LINES | this.env.style_bits.VIEW_PROJECTION
                    | perspBit) | 0);
                gl.uniform4f(this.u.fillcolor, 0.0, 0.0, 0.0, 1.0);   // black element edges
                gl.drawArrays(gl.LINES, 0, this.slab.nEdges * 2);
            }
            state.clipUniforms = saved;
            gl.enable(gl.DEPTH_TEST);
        }
        gl.bindVertexArray(null);
    }

    _setCommonUniforms(state, vp, w, h) {
        const gl = this.gl, u = this.u;
        gl.uniform1i(u.style, (state.styleBits | 0));
        gl.uniformMatrix4fv(u.M, false, IDENTITY);
        gl.uniformMatrix4fv(u.VP, false, vp);
        gl.uniform1f(u.width, LOOK.width);
        gl.uniform1f(u.time, state.timeS || 0);
        gl.uniform1f(u.scale, state.camera.half);
        gl.uniform2i(u.resolution, w, h);
        const c = state.clipUniforms;
        gl.uniform3fv(u.u_clip_origin, c.plane);
        gl.uniform3fv(u.u_clip_normal, c.normal);
        gl.uniform1f(u.u_clip_active, c.active);
        gl.uniform3fv(u.u_clip_box_lo, c.boxLo);
        gl.uniform3fv(u.u_clip_box_hi, c.boxHi);
        gl.uniform1f(u.u_clip_box_active, c.boxActive);
        gl.uniform1f(u.u_region_sel, c.regionSel);
        gl.uniform1f(u.u_region_active, c.regionActive);
        gl.uniform4f(u.fillcolor, ...FILL_DEFAULT);
        gl.uniform1i(u.tex, 0);
        gl.uniform1f(u.alpha, LOOK.alpha);
        gl.uniform1f(u.saturation, LOOK.saturation);
        gl.uniform1f(u.shading, LOOK.shading);
        gl.uniform1f(u.specular, LOOK.specular);
    }

    /** Render + readback in one task: the save-png path needs no
     *  preserveDrawingBuffer when draw happens immediately before capture. */
    renderNow(state) { this.render(state); return this.canvas; }
}

function inactiveClip() {
    return { plane: [0, 0, 0], normal: [0, 0, 1], active: 0,
             boxLo: [-1e30, -1e30, -1e30], boxHi: [1e30, 1e30, 1e30], boxActive: 0,
             regionSel: -1, regionActive: 0 };
}

export { inactiveClip };
