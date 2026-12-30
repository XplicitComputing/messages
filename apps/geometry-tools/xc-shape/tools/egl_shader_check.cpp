//Headless GLSL ES 3.00 compile/link check for the assembled WebGL shaders.
//Uses a surfaceless EGL (Mesa) context -- no window, no X server -- so CI can
//prove the stack evaluator compiles exactly as WebGL2 will see it.
//Usage: egl_shader_check <vertex.glsl> <fragment.glsl>
#include <EGL/egl.h>
// No GLES3 headers on this system: pull the few entry points we need from
// libGLESv2 via dlsym (the ES 3.0 context is created through EGL above).
#include <dlfcn.h>
typedef unsigned int GLuint; typedef int GLint; typedef unsigned int GLenum;
typedef unsigned char GLboolean; typedef int GLsizei; typedef char GLchar;
#define GL_VERSION 0x1F02
#ifndef EGL_PLATFORM_SURFACELESS_MESA
#define EGL_PLATFORM_SURFACELESS_MESA 0x31DD
#endif
#define GL_VERTEX_SHADER 0x8B31
#define GL_FRAGMENT_SHADER 0x8B30
#define GL_COMPILE_STATUS 0x8B81
#define GL_LINK_STATUS 0x8B82
#define GL_INFO_LOG_LENGTH 0x8B84
static void* g_gl;
template <typename F> static F sym(const char* name) {
    return reinterpret_cast<F>(dlsym(g_gl, name));
}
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
static PFNglGetString p_glGetString; static PFNglCreateShader p_glCreateShader;
static PFNglShaderSource p_glShaderSource; static PFNglCompileShader p_glCompileShader;
static PFNglGetShaderiv p_glGetShaderiv; static PFNglGetShaderInfoLog p_glGetShaderInfoLog;
static PFNglCreateProgram p_glCreateProgram; static PFNglAttachShader p_glAttachShader;
static PFNglLinkProgram p_glLinkProgram; static PFNglGetProgramiv p_glGetProgramiv;
static PFNglGetProgramInfoLog p_glGetProgramInfoLog;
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
#include <cstdio>
#include <fstream>
#include <sstream>
#include <string>

static std::string readFile(const char* path) {
    std::ifstream f(path); std::ostringstream ss; ss << f.rdbuf(); return ss.str();
}
static bool compile(GLuint shader, const char* what) {
    GLint ok = 0; glCompileShader(shader); glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        GLint len = 0; glGetShaderiv(shader, GL_INFO_LOG_LENGTH, &len);
        std::string log(len, '\0'); glGetShaderInfoLog(shader, len, nullptr, log.data());
        std::printf("%s COMPILE FAILED:\n%s\n", what, log.c_str()); return false;
    }
    std::printf("%s compiled OK\n", what); return true;
}
int main(int argc, char** argv) {
    if (argc != 3) { std::printf("usage: %s <vertex.glsl> <fragment.glsl>\n", argv[0]); return 2; }
    g_gl = dlopen("libGLESv2.so.2", RTLD_NOW);
    if (!g_gl) { std::printf("dlopen libGLESv2 failed: %s\n", dlerror()); return 1; }
    p_glGetString = sym<PFNglGetString>("glGetString");
    p_glCreateShader = sym<PFNglCreateShader>("glCreateShader");
    p_glShaderSource = sym<PFNglShaderSource>("glShaderSource");
    p_glCompileShader = sym<PFNglCompileShader>("glCompileShader");
    p_glGetShaderiv = sym<PFNglGetShaderiv>("glGetShaderiv");
    p_glGetShaderInfoLog = sym<PFNglGetShaderInfoLog>("glGetShaderInfoLog");
    p_glCreateProgram = sym<PFNglCreateProgram>("glCreateProgram");
    p_glAttachShader = sym<PFNglAttachShader>("glAttachShader");
    p_glLinkProgram = sym<PFNglLinkProgram>("glLinkProgram");
    p_glGetProgramiv = sym<PFNglGetProgramiv>("glGetProgramiv");
    p_glGetProgramInfoLog = sym<PFNglGetProgramInfoLog>("glGetProgramInfoLog");
    EGLDisplay dpy = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, nullptr);
    if (dpy == EGL_NO_DISPLAY) { std::printf("no surfaceless EGL display\n"); return 1; }
    if (!eglInitialize(dpy, nullptr, nullptr)) { std::printf("eglInitialize failed\n"); return 1; }
    eglBindAPI(EGL_OPENGL_ES_API);
    const EGLint cfgAttrs[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT, EGL_NONE};
    EGLConfig cfg; EGLint n = 0;
    if (!eglChooseConfig(dpy, cfgAttrs, &cfg, 1, &n) || n < 1) { std::printf("no ES3 config\n"); return 1; }
    const EGLint ctxAttrs[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    EGLContext ctx = eglCreateContext(dpy, cfg, EGL_NO_CONTEXT, ctxAttrs);
    if (ctx == EGL_NO_CONTEXT) { std::printf("no ES3 context\n"); return 1; }
    if (!eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx)) { std::printf("eglMakeCurrent failed\n"); return 1; }
    const char* glver = (const char*)glGetString(GL_VERSION);
    std::printf("GL_VERSION: %s\n", glver ? glver : "?");
    std::string vsrc = readFile(argv[1]), fsrc = readFile(argv[2]);
    const char* vptr = vsrc.c_str();
    const char* fptr = fsrc.c_str();
    GLuint vs = glCreateShader(GL_VERTEX_SHADER);   glShaderSource(vs, 1, &vptr, nullptr);
    GLuint fs = glCreateShader(GL_FRAGMENT_SHADER); glShaderSource(fs, 1, &fptr, nullptr);
    bool ok = compile(vs, "vertex") && compile(fs, "fragment");
    if (ok) {
        GLuint prog = glCreateProgram();
        glAttachShader(prog, vs); glAttachShader(prog, fs); glLinkProgram(prog);
        GLint linked = 0; glGetProgramiv(prog, GL_LINK_STATUS, &linked);
        if (!linked) {
            GLint len = 0; glGetProgramiv(prog, GL_INFO_LOG_LENGTH, &len);
            std::string log(len, '\0'); glGetProgramInfoLog(prog, len, nullptr, log.data());
            std::printf("LINK FAILED:\n%s\n", log.c_str()); ok = false;
        } else std::printf("program linked OK\n");
    }
    std::printf(ok ? "SHADER CHECK PASS\n" : "SHADER CHECK FAIL\n");
    return ok ? 0 : 1;
}
