// SPDX-License-Identifier: GPL-3.0-or-later
// Public GL conditional rendering oracle and repeatable offscreen CPU timings.
#define _POSIX_C_SOURCE 200809L
#include <inttypes.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>

#ifndef HOST_TEST
extern int sceKernelDebugOutText(int, const char *);
#endif
static void report(const char *fmt, ...)
{
   char body[384], line[448];
   va_list args;
   va_start(args, fmt);
   vsnprintf(body, sizeof(body), fmt, args);
   va_end(args);
   snprintf(line, sizeof(line), "[ps5-condition] %s\n", body);
   fputs(line, stdout);
#ifndef HOST_TEST
   sceKernelDebugOutText(0, line);
#endif
}

static uint64_t now(void)
{
   struct timespec ts;
   if (clock_gettime(CLOCK_MONOTONIC, &ts))
      return 0;
   return (uint64_t)ts.tv_sec * 1000000000u + ts.tv_nsec;
}

static int compare(const void *a, const void *b)
{
   uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
   return (x > y) - (x < y);
}

static GLuint shader_program(void)
{
   const char *vs = "#version 430 core\n"
                    "layout(location=0) uniform float offsetX;"
                    "const vec2 v[3]=vec2[](vec2(-1,-1),vec2(3,-1),vec2(-1,3));"
                    "void main(){gl_Position=vec4(v[gl_VertexID]+vec2(offsetX,0),0,1);}";
   const char *fs = "#version 430 core\n"
                    "out vec4 color; void main(){color=vec4(0,1,0,1);}";
   GLuint p = glCreateProgram();
   for (int i = 0; i < 2; ++i) {
      GLuint shader = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
      glShaderSource(shader, 1, i ? &fs : &vs, NULL);
      glCompileShader(shader);
      glAttachShader(p, shader);
      glDeleteShader(shader);
   }
   glLinkProgram(p);
   GLint linked = 0;
   glGetProgramiv(p, GL_LINK_STATUS, &linked);
   if (!linked) {
      char detail[256] = {0};
      glGetProgramInfoLog(p, sizeof(detail), NULL, detail);
      report("link error %s", detail);
      glDeleteProgram(p);
      return 0;
   }
   return p;
}

static int green(void)
{
   GLubyte p[4] = {0};
   glReadPixels(32, 32, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, p);
   return glGetError() || p[0] || p[2] || p[3] != 255 || (p[1] && p[1] != 255) ? -1 : p[1] != 0;
}

// Discard the query draw's colors. Only the conditional operation writes green.
static void measure(GLuint q, int visible, unsigned draws)
{
   glColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE);
   glUniform1f(0, visible ? 0.f : 4.f);
   glBeginQuery(GL_ANY_SAMPLES_PASSED, q);
   for (unsigned i = 0; i < draws; ++i)
      glDrawArrays(GL_TRIANGLES, 0, 3);
   glEndQuery(GL_ANY_SAMPLES_PASSED);
   glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
   glUniform1f(0, 0.f);
}

static const GLenum modes[] = {
   GL_QUERY_WAIT, GL_QUERY_NO_WAIT, GL_QUERY_BY_REGION_WAIT, GL_QUERY_BY_REGION_NO_WAIT,
   GL_QUERY_WAIT_INVERTED, GL_QUERY_NO_WAIT_INVERTED,
   GL_QUERY_BY_REGION_WAIT_INVERTED, GL_QUERY_BY_REGION_NO_WAIT_INVERTED,
};

static int pixels(GLuint q)
{
   int optional = 0, drawn = 0;
   for (unsigned i = 0; i < 8; ++i)
      for (int ready = 0; ready <= 1; ++ready)
         for (int visible = 0; visible <= 1; ++visible)
            for (int clear = 0; clear <= 1; ++clear) {
               glClearColor(0, 0, 0, 1);
               glClear(GL_COLOR_BUFFER_BIT);
               measure(q, visible, 1);
               GLuint passed = 2;
               if (ready)
                  glGetQueryObjectuiv(q, GL_QUERY_RESULT, &passed);
               glClearColor(0, 1, 0, 1);
               glBeginConditionalRender(q, modes[i]);
               if (clear)
                  glClear(GL_COLOR_BUFFER_BIT);
               else
                  glDrawArrays(GL_TRIANGLES, 0, 3);
               glEndConditionalRender();
               int got = green();
               if (!ready)
                  glGetQueryObjectuiv(q, GL_QUERY_RESULT, &passed);
               const int expected = visible != (i >= 4);
               const int allow_draw = !ready && (i & 1) && !expected;
               optional += allow_draw;
               drawn += allow_draw && got == 1;
               if (glGetError() || passed != (unsigned)visible ||
                   (got != expected && !(allow_draw && got == 1))) {
                  report("bad mode=%x ready=%d visible=%d clear=%d passed=%u pixel=%d expected=%d",
                         modes[i], ready, visible, clear, passed, got, expected);
                  return 0;
               }
            }
   report("pixels=64 optional=%d unconditional=%d", optional, drawn);
   return 1;
}

// For all measured scenes the predicate permits rendering. This keeps the
// reference output identical whether an unready no-wait result is used or not.
static int timed(GLuint q, int mode, int round)
{
   enum { N = 100 };
   uint64_t setup[N], frame[N];
   int visible = mode < 4;
   uint64_t total = 0, total_setup = 0;
   for (int i = -10; i < N; ++i) {
      uint64_t start = now();
      glClearColor(0, 0, 0, 1);
      glClear(GL_COLOR_BUFFER_BIT);
      measure(q, visible, 8);
      uint64_t a = now();
      if (mode >= 0)
         glBeginConditionalRender(q, modes[mode]);
      uint64_t b = now();
      glDrawArrays(GL_TRIANGLES, 0, 3);
      if (mode >= 0)
         glEndConditionalRender();
      glFinish();
      uint64_t end = now();
      if (!start || start > a || a > b || b >= end || glGetError())
         return 0;
      if (i >= 0) {
         setup[i] = b - a;
         frame[i] = end - start;
         total += frame[i];
         total_setup += setup[i];
      }
   }
   GLuint passed = 2;
   glGetQueryObjectuiv(q, GL_QUERY_RESULT, &passed);
   if (passed != (unsigned)visible || green() != 1)
      return 0;
   qsort(setup, N, sizeof(*setup), compare);
   qsort(frame, N, sizeof(*frame), compare);
   report("round=%d mode=%d n=%d setup_ns=%" PRIu64 " setup50_ns=%" PRIu64
          " setup95_ns=%" PRIu64 " mean_ns=%" PRIu64 " p50_ns=%" PRIu64
          " p95_ns=%" PRIu64 " p99_ns=%" PRIu64 " max_ns=%" PRIu64,
          round, mode, N, total_setup / N, setup[49], setup[94], total / N,
          frame[49], frame[94], frame[98], frame[99]);
   return 1;
}

#define REQUIRE(expr)                                                                            \
   do {                                                                                          \
      if (!(expr)) {                                                                             \
         report("FAIL line=%d %s egl=%x gl=%x", __LINE__, #expr, eglGetError(),                  \
                eglGetCurrentContext() ? glGetError() : 0);                                      \
         goto done;                                                                              \
      }                                                                                          \
   } while (0)

int main(void)
{
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext c = EGL_NO_CONTEXT;
   EGLConfig cfg;
   EGLint count;
   int ok = 0;
   GLuint p = 0, vao = 0, q = 0;
   const EGLint config[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                            EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 5,
                           EGL_NONE};
   const EGLint size[] = {EGL_WIDTH, 64, EGL_HEIGHT, 64, EGL_NONE};
   report("begin");
   REQUIRE(eglInitialize(d, NULL, NULL) && eglBindAPI(EGL_OPENGL_API));
   REQUIRE(eglChooseConfig(d, config, &cfg, 1, &count) && count == 1);
   s = eglCreatePbufferSurface(d, cfg, size);
   c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   REQUIRE(s && c && eglMakeCurrent(d, s, s, c));
   glGenVertexArrays(1, &vao);
   glBindVertexArray(vao);
   glGenQueries(1, &q);
   p = shader_program();
   REQUIRE(p && vao && q);
   glUseProgram(p);
   glViewport(0, 0, 64, 64);
   REQUIRE(pixels(q));
   // Reverse the order in the middle repetition. Mode -1 has no condition.
   const int order[] = {-1, 0, 1, 4, 5};
   for (int r = 0; r < 3; ++r)
      for (int i = 0; i < 5; ++i)
         REQUIRE(timed(q, order[r == 1 ? 4 - i : i], r));
   ok = 1;
done:
   if (c && eglGetCurrentContext() == c) {
      glUseProgram(0);
      if (p)
         glDeleteProgram(p);
      glDeleteQueries(1, &q);
      glDeleteVertexArrays(1, &vao);
      glFinish();
      ok &= glGetError() == GL_NO_ERROR;
      ok &= eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   }
   if (c)
      ok &= eglDestroyContext(d, c);
   if (s)
      ok &= eglDestroySurface(d, s);
   ok &= eglTerminate(d);
   report("result=%s", ok ? "PASS" : "FAIL");
   return !ok;
}
