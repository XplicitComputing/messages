//Headless end-to-end render check: builds a real SDFTree (translate(sphere)),
//flattens + packs it with common/sdf_tree.hpp, uploads the UBO to an EGL
//surfaceless ES 3.0 context, renders one frame, and asserts the centre pixel
//is shaded (shape hit) while corners stay background. Catches evaluator,
//camera, UBO-layout and uniform-binding bugs that a compile check cannot.
//Usage: egl_render_check <vertex.glsl> <fragment.glsl>
#include "common/sdf_tree.hpp"
#include <EGL/egl.h>
#include <dlfcn.h>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

typedef unsigned int GLuint; typedef int GLint; typedef unsigned int GLenum;
typedef unsigned char GLboolean; typedef int GLsizei; typedef char GLchar;
typedef void GLvoid; typedef int GLbitfield; typedef long GLsizeiptr;
#define GL_VERTEX_SHADER 0x8B31
#define GL_FRAGMENT_SHADER 0x8B30
#define GL_COMPILE_STATUS 0x8B81
#define GL_LINK_STATUS 0x8B82
#define GL_INFO_LOG_LENGTH 0x8B84
#define GL_ARRAY_BUFFER 0x8892
#define GL_UNIFORM_BUFFER 0x8A11
#define GL_STATIC_DRAW 0x88E4
#define GL_DYNAMIC_DRAW 0x88E8
#define GL_TRIANGLES 0x0004
#define GL_FLOAT 0x1406
#define GL_COLOR_BUFFER_BIT 0x4000
#define GL_RGBA 0x1908
#define GL_UNSIGNED_BYTE 0x1401
#define GL_FALSE 0
#define GL_TRUE 1
#define GL_VERSION 0x1F02
#ifndef EGL_PLATFORM_SURFACELESS_MESA
#define EGL_PLATFORM_SURFACELESS_MESA 0x31DD
#endif
static void* g_gl;
template <typename F> static F sym(const char* n) { return reinterpret_cast<F>(dlsym(g_gl, n)); }
using PFNglGetString = const unsigned char* (*)(GLenum);
using PFNglCreateShader = GLuint (*)(GLenum);
using PFNglShaderSource = void (*)(GLuint, GLsizei, const GLchar* const*, const GLint*);
using PFNglCompileShader = void (*)(GLuint);
using PFNglGetShaderiv = void (*)(GLuint, GLenum, GLint*);
using PFNglGetShaderInfoLog = void (*)(GLuint, GLsizei, GLsizei*, GLchar*);
using PFNglCreateProgram = GLuint (*)();
using PFNglAttachShader = void (*)(GLuint, GLuint);
using PFNglLinkProgram = void (*)(GLuint);
using PFNglGetProgramiv = void (*)(GLuint, GLenum, GLint*);
using PFNglGetProgramInfoLog = void (*)(GLuint, GLsizei, GLsizei*, GLchar*);
using PFNglUseProgram = void (*)(GLuint);
using PFNglGenVertexArrays = void (*)(GLsizei, GLuint*);
using PFNglBindVertexArray = void (*)(GLuint);
using PFNglGenBuffers = void (*)(GLsizei, GLuint*);
using PFNglBindBuffer = void (*)(GLenum, GLuint);
using PFNglBufferData = void (*)(GLenum, GLsizeiptr, const GLvoid*, GLenum);
using PFNglEnableVertexAttribArray = void (*)(GLuint);
using PFNglVertexAttribPointer = void (*)(GLuint, GLint, GLenum, GLboolean, GLsizei, const GLvoid*);
using PFNglGetUniformLocation = GLint (*)(GLuint, const GLchar*);
using PFNglUniformMatrix4fv = void (*)(GLint, GLsizei, GLboolean, const float*);
using PFNglUniform2i = void (*)(GLint, GLint, GLint);
using PFNglUniform1ui = void (*)(GLint, GLuint);
using PFNglUniform1f = void (*)(GLint, float);
using PFNglGetUniformBlockIndex = GLuint (*)(GLuint, const GLchar*);
using PFNglUniformBlockBinding = void (*)(GLuint, GLuint, GLuint);
using PFNglBindBufferBase = void (*)(GLenum, GLuint, GLuint);
using PFNglViewport = void (*)(GLint, GLint, GLsizei, GLsizei);
using PFNglClearColor = void (*)(float, float, float, float);
using PFNglClear = void (*)(GLbitfield);
using PFNglDrawArrays = void (*)(GLenum, GLint, GLsizei);
using PFNglFinish = void (*)();
using PFNglReadPixels = void (*)(GLint, GLint, GLsizei, GLsizei, GLenum, GLenum, GLvoid*);
static PFNglGetString p_glGetString; static PFNglCreateShader p_glCreateShader;
static PFNglShaderSource p_glShaderSource; static PFNglCompileShader p_glCompileShader;
static PFNglGetShaderiv p_glGetShaderiv; static PFNglGetShaderInfoLog p_glGetShaderInfoLog;
static PFNglCreateProgram p_glCreateProgram; static PFNglAttachShader p_glAttachShader;
static PFNglLinkProgram p_glLinkProgram; static PFNglGetProgramiv p_glGetProgramiv;
static PFNglGetProgramInfoLog p_glGetProgramInfoLog; static PFNglUseProgram p_glUseProgram;
static PFNglGenVertexArrays p_glGenVertexArrays; static PFNglBindVertexArray p_glBindVertexArray;
static PFNglGenBuffers p_glGenBuffers; static PFNglBindBuffer p_glBindBuffer;
static PFNglBufferData p_glBufferData; static PFNglEnableVertexAttribArray p_glEnableVertexAttribArray;
static PFNglVertexAttribPointer p_glVertexAttribPointer;
static PFNglGetUniformLocation p_glGetUniformLocation;
static PFNglUniformMatrix4fv p_glUniformMatrix4fv; static PFNglUniform2i p_glUniform2i;
static PFNglUniform1ui p_glUniform1ui; static PFNglUniform1f p_glUniform1f;
static PFNglGetUniformBlockIndex p_glGetUniformBlockIndex;
static PFNglUniformBlockBinding p_glUniformBlockBinding; static PFNglBindBufferBase p_glBindBufferBase;
static PFNglViewport p_glViewport; static PFNglClearColor p_glClearColor; static PFNglClear p_glClear;
static PFNglDrawArrays p_glDrawArrays; static PFNglFinish p_glFinish; static PFNglReadPixels p_glReadPixels;
#define glGetString p_glGetString
#define glCreateShader p_glCreateShader
#define glShaderSource p_glShaderSource
#define glCompileShader p_glCompileShader
#define glGetShaderiv p_glGetShaderiv
#define glGetShaderInfoLog p_glGetShaderInfoLog
#define glCreateProgram p_glCreateProgram
#define glAttachShader p_glAttachShader
#define glLinkProgram p_glLinkProgram
#define glGetProgramiv p_glGetProgramiv
#define glGetProgramInfoLog p_glGetProgramInfoLog
#define glUseProgram p_glUseProgram
#define glGenVertexArrays p_glGenVertexArrays
#define glBindVertexArray p_glBindVertexArray
#define glGenBuffers p_glGenBuffers
#define glBindBuffer p_glBindBuffer
#define glBufferData p_glBufferData
#define glEnableVertexAttribArray p_glEnableVertexAttribArray
#define glVertexAttribPointer p_glVertexAttribPointer
#define glGetUniformLocation p_glGetUniformLocation
#define glUniformMatrix4fv p_glUniformMatrix4fv
#define glUniform2i p_glUniform2i
#define glUniform1ui p_glUniform1ui
#define glUniform1f p_glUniform1f
#define glGetUniformBlockIndex p_glGetUniformBlockIndex
#define glUniformBlockBinding p_glUniformBlockBinding
#define glBindBufferBase p_glBindBufferBase
#define glViewport p_glViewport
#define glClearColor p_glClearColor
#define glClear p_glClear
#define glDrawArrays p_glDrawArrays
#define glFinish p_glFinish
#define glReadPixels p_glReadPixels

static std::string readFile(const char* path) {
    std::ifstream f(path); std::ostringstream ss; ss << f.rdbuf(); return ss.str();
}
static bool compile(GLuint sh, const char* what) {
    GLint ok = 0; glCompileShader(sh); glGetShaderiv(sh, GL_COMPILE_STATUS, &ok);
    if (!ok) { GLint len = 0; glGetShaderiv(sh, GL_INFO_LOG_LENGTH, &len);
        std::string log(len, '\0'); glGetShaderInfoLog(sh, len, nullptr, log.data());
        std::printf("%s COMPILE FAILED:\n%s\n", what, log.c_str()); return false; }
    return true;
}
// column-major ortho(-1,1,-1,1) with near=-1, far=1 (identity rotation)
static void orthoVP(float* m) {
    for (int i = 0; i < 16; ++i) m[i] = 0;
    m[0] = 1; m[5] = 1; m[10] = -1; m[15] = 1;
}
static void invert4(const float* a, float* out) { // Gauss-Jordan
    float aug[4][8];
    for (int r = 0; r < 4; ++r) for (int c = 0; c < 4; ++c) {
        aug[r][c] = a[c * 4 + r]; aug[r][4 + c] = (r == c) ? 1.f : 0.f;
    }
    for (int col = 0; col < 4; ++col) {
        int piv = col; float best = std::fabs(aug[col][col]);
        for (int r = col + 1; r < 4; ++r) if (std::fabs(aug[r][col]) > best) { best = std::fabs(aug[r][col]); piv = r; }
        if (piv != col) for (int k = 0; k < 8; ++k) std::swap(aug[col][k], aug[piv][k]);
        float d = aug[col][col];
        for (int k = 0; k < 8; ++k) aug[col][k] /= d;
        for (int r = 0; r < 4; ++r) if (r != col) { float f = aug[r][col];
            for (int k = 0; k < 8; ++k) aug[r][k] -= f * aug[col][k]; }
    }
    for (int r = 0; r < 4; ++r) for (int c = 0; c < 4; ++c) out[c * 4 + r] = aug[r][4 + c];
}

int main(int argc, char** argv) {
    if (argc != 3) { std::printf("usage: %s <vertex.glsl> <fragment.glsl>\n", argv[0]); return 2; }
    g_gl = dlopen("libGLESv2.so.2", RTLD_NOW);
    if (!g_gl) { std::printf("dlopen failed: %s\n", dlerror()); return 1; }
#define LOAD(name) p_##name = sym<PFN##name>(#name)
    LOAD(glGetString); LOAD(glCreateShader); LOAD(glShaderSource); LOAD(glCompileShader);
    LOAD(glGetShaderiv); LOAD(glGetShaderInfoLog); LOAD(glCreateProgram); LOAD(glAttachShader);
    LOAD(glLinkProgram); LOAD(glGetProgramiv); LOAD(glGetProgramInfoLog); LOAD(glUseProgram);
    LOAD(glGenVertexArrays); LOAD(glBindVertexArray); LOAD(glGenBuffers); LOAD(glBindBuffer);
    LOAD(glBufferData); LOAD(glEnableVertexAttribArray); LOAD(glVertexAttribPointer);
    LOAD(glGetUniformLocation); LOAD(glUniformMatrix4fv); LOAD(glUniform2i); LOAD(glUniform1ui);
    LOAD(glUniform1f); LOAD(glGetUniformBlockIndex); LOAD(glUniformBlockBinding);
    LOAD(glBindBufferBase); LOAD(glViewport); LOAD(glClearColor); LOAD(glClear);
    LOAD(glDrawArrays); LOAD(glFinish); LOAD(glReadPixels);
#undef LOAD
    EGLDisplay dpy = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, nullptr);
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, nullptr, nullptr)) { std::printf("EGL init failed\n"); return 1; }
    eglBindAPI(EGL_OPENGL_ES_API);
    const EGLint cfgAttrs[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT, EGL_NONE};
    EGLConfig cfg; EGLint n = 0;
    if (!eglChooseConfig(dpy, cfgAttrs, &cfg, 1, &n) || n < 1) { std::printf("no ES3 config\n"); return 1; }
    const EGLint ctxAttrs[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    EGLContext ctx = eglCreateContext(dpy, cfg, EGL_NO_CONTEXT, ctxAttrs);
    if (ctx == EGL_NO_CONTEXT) { std::printf("no ES3 context\n"); return 1; }
    const EGLint surfAttrs[] = {EGL_WIDTH, 64, EGL_HEIGHT, 64, EGL_NONE};
    EGLSurface surf = eglCreatePbufferSurface(dpy, cfg, surfAttrs);
    if (surf == EGL_NO_SURFACE || !eglMakeCurrent(dpy, surf, surf, ctx)) { std::printf("makeCurrent failed\n"); return 1; }
    std::string vsrc = readFile(argv[1]), fsrc = readFile(argv[2]);
    const char* vp = vsrc.c_str(); const char* fp = fsrc.c_str();
    GLuint vs = glCreateShader(GL_VERTEX_SHADER); glShaderSource(vs, 1, &vp, nullptr);
    GLuint fs = glCreateShader(GL_FRAGMENT_SHADER); glShaderSource(fs, 1, &fp, nullptr);
    if (!compile(vs, "vertex") || !compile(fs, "fragment")) return 1;
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs); glAttachShader(prog, fs); glLinkProgram(prog);
    GLint linked = 0; glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked) { std::printf("LINK FAILED\n"); return 1; }
    // fullscreen triangle
    GLuint vao = 0, vbuf = 0;
    glGenVertexArrays(1, &vao); glBindVertexArray(vao);
    float tri[] = {-1,-1,0, 3,-1,0, -1,3,0};
    glGenBuffers(1, &vbuf); glBindBuffer(GL_ARRAY_BUFFER, vbuf);
    glBufferData(GL_ARRAY_BUFFER, sizeof(tri), tri, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0); glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, 0, nullptr);
    GLuint ubo = 0; glGenBuffers(1, &ubo); glBindBuffer(GL_UNIFORM_BUFFER, ubo);
    GLuint blkIdx = glGetUniformBlockIndex(prog, "NodeBlock");
    if (blkIdx == 0xFFFFFFFFu) { std::printf("NodeBlock not found\n"); return 1; }
    glUniformBlockBinding(prog, blkIdx, 0);
    glBindBufferBase(GL_UNIFORM_BUFFER, 0, ubo);
    float vpM[16], invVP[16]; orthoVP(vpM); invert4(vpM, invVP);
    glUseProgram(prog);
    glUniformMatrix4fv(glGetUniformLocation(prog, "VP"), 1, GL_FALSE, vpM);
    glUniformMatrix4fv(glGetUniformLocation(prog, "invMVP"), 1, GL_FALSE, invVP);
    glUniform2i(glGetUniformLocation(prog, "resolution"), 64, 64);
    glUniform1f(glGetUniformLocation(prog, "time"), 0.f);
    glUniform1ui(glGetUniformLocation(prog, "maxIterations"), 256u);
    glUniform1f(glGetUniformLocation(prog, "epsilon"), 1e-4f);
    glUniform1f(glGetUniformLocation(prog, "clipDepth"), 0.f);
    // Render translate(sphere r=0.4) at (tx,ty,tz) with the given background
    // mode; returns {centre, corner(2,2), corner(61,61)} luminances.
    auto renderScene = [&](float tx, float ty, float tz, GLuint bg) {
        SDF::SDFTree tree;
        int s = tree.addPrimitive(60u, 0.4f); // SPHERE2
        std::array<float, 12> tr{}; tr[0] = tx; tr[1] = ty; tr[2] = tz;
        tree.setRoot(tree.addTransform(136u, s, tr)); // TRANSLATE
        SDF::FlatProgram flat = tree.flatten();
        std::vector<char> block = flat.pack(204);
        glBindBuffer(GL_UNIFORM_BUFFER, ubo);
        glBufferData(GL_UNIFORM_BUFFER, (GLsizeiptr)block.size(), block.data(), GL_DYNAMIC_DRAW);
        glUniform1ui(glGetUniformLocation(prog, "node_count"), (GLuint)flat.nodes.size());
        glUniform1ui(glGetUniformLocation(prog, "background"), bg);
        glViewport(0, 0, 64, 64); glClearColor(0, 0, 0, 1); glClear(GL_COLOR_BUFFER_BIT);
        glDrawArrays(GL_TRIANGLES, 0, 3); glFinish();
        std::vector<unsigned char> px(64 * 64 * 4, 0);
        glReadPixels(0, 0, 64, 64, GL_RGBA, GL_UNSIGNED_BYTE, px.data());
        auto lum = [&](int x, int y) { size_t o = (y * 64 + x) * 4; return (int)px[o] + px[o+1] + px[o+2]; };
        return std::array<int, 3>{lum(32, 32), lum(2, 2), lum(61, 61)};
    };
    // Scenario 1: sphere at (0.2, 0.1, 0), white background -> shaded centre,
    // pure-white corners.
    auto a = renderScene(0.2f, 0.1f, 0.f, 1u);
    std::printf("white-bg:   centre=%d corner=%d corner=%d\n", a[0], a[1], a[2]);
    bool ok1 = a[0] < 700 && a[1] == 765 && a[2] == 765;
    // Scenario 2: sphere entirely behind the clip plane (z in [0.1, 0.9]),
    // background "none" -> no plane exists, so rays must still reach it:
    // shaded centre, pure-black corners.
    auto b = renderScene(0.f, 0.f, 0.5f, 0u);
    std::printf("none-bg:    centre=%d corner=%d corner=%d\n", b[0], b[1], b[2]);
    bool ok2 = b[0] > 30 && b[1] == 0 && b[2] == 0;
    // Scenario 3: perspective projection, sphere in front of the camera at
    // z = -3 (camera looks down -z), background "none". Geometry-space
    // marching must still find it.
    float pM[16] = {};
    {
        float f = 1.f / std::tan(25.f * 3.14159265f / 180.f);
        pM[0] = f; pM[5] = f; pM[10] = (100.f + 0.1f) / (0.1f - 100.f); pM[11] = -1.f;
        pM[14] = (2.f * 100.f * 0.1f) / (0.1f - 100.f);
    }
    float pInv[16]; invert4(pM, pInv);
    glUniformMatrix4fv(glGetUniformLocation(prog, "VP"), 1, GL_FALSE, pM);
    glUniformMatrix4fv(glGetUniformLocation(prog, "invMVP"), 1, GL_FALSE, pInv);
    auto c = renderScene(0.f, 0.f, -3.f, 0u);
    std::printf("persp:     centre=%d corner=%d corner=%d\n", c[0], c[1], c[2]);
    bool ok3 = c[0] > 30 && c[1] == 0 && c[2] == 0;
    std::printf(ok1 && ok2 && ok3 ? "RENDER CHECK PASS\n" : "RENDER CHECK FAIL\n");
    return (ok1 && ok2 && ok3) ? 0 : 1;
}
