// SPDX-License-Identifier: GPL-3.0-or-later
// Compare CPU submission and end-to-end batch time with/without delayed timer reads.
#define _POSIX_C_SOURCE 200809L
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>

#define CHECK(expr) do { if (!(expr)) {                                                   \
   printf("[ps5-timer] FAIL line=%d %s egl=%x gl=%x\n", __LINE__, #expr, eglGetError(),    \
          eglGetCurrentContext() ? glGetError() : 0); goto done; } } while (0)

enum { Side = 512, Groups = 64, Draws = 8 };

static uint64_t now(void)
{
   struct timespec ts;
   if (clock_gettime(CLOCK_MONOTONIC, &ts)) return 0;
   return (uint64_t)ts.tv_sec * 1000000000u + ts.tv_nsec;
}

static int compare(const void *a, const void *b)
{
   uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
   return (x > y) - (x < y);
}

static int correct_pixel(void)
{
   GLubyte rgba[4] = {0};
   glReadPixels(Side / 2, Side / 2, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
   return !glGetError() && !rgba[0] && rgba[1] == 255 && !rgba[2] && rgba[3] == 255;
}

static int profile(unsigned round, int timers)
{
   GLuint ids[Groups] = {0};
   uint64_t samples[Groups];
   GLuint64 sum = 0;
   unsigned pending = 0;
   int ok = 0;

   glGenQueries(Groups, ids);
   glClear(GL_COLOR_BUFFER_BIT);
   glFinish();
   uint64_t start = now();
   CHECK(start);
   for (int i = 0; i < Groups; ++i) {
      uint64_t submit = now();
      if (timers) glBeginQuery(GL_TIME_ELAPSED, ids[i]);
      for (int j = 0; j < Draws; ++j)
         glDrawArrays(GL_TRIANGLES, 0, 3);
      if (timers) glEndQuery(GL_TIME_ELAPSED);
      glFlush();
      samples[i] = now() - submit;
      if (timers) {
         GLint ready = -1;
         glGetQueryObjectiv(ids[i], GL_QUERY_RESULT_AVAILABLE, &ready);
         CHECK(ready == 0 || ready == 1);
         pending += !ready;
      }
   }
   glFinish();
   uint64_t elapsed = now() - start;
   if (timers) {
      for (int i = 0; i < Groups; ++i) {
         GLuint64 result = 0;
         glGetQueryObjectui64v(ids[i], GL_QUERY_RESULT, &result);
         sum += result;
      }
      CHECK(sum);
   }
   CHECK(elapsed && correct_pixel());
   qsort(samples, Groups, sizeof(*samples), compare);
   printf("[ps5-timer] round=%u timers=%d groups=%u draws=%u pending=%u total_ns=%" PRIu64
          " issue_p50_ns=%" PRIu64 " issue_p95_ns=%" PRIu64 " issue_p99_ns=%" PRIu64
          " gpu_sum_ns=%" PRIu64 "\n", round, timers, Groups, Draws, pending, elapsed,
          samples[31], samples[60], samples[63], (uint64_t)sum);
   ok = 1;
done:
   glDeleteQueries(Groups, ids);
   return ok && !glGetError();
}

static int counters(void)
{
   GLuint q[3] = {0}, buffer = 0;
   GLint bits = 0, ready = 0;
   GLint64 instant = 0;
   GLuint64 first = 0, last = 0, elapsed = 0, previous = 0;
   GLuint64 words[5] = {17, 42, 43, 44, 19};
   int ok = 0;
   glGetQueryiv(GL_TIMESTAMP, GL_QUERY_COUNTER_BITS, &bits);
   CHECK(bits >= 32);
   glGetQueryiv(GL_TIME_ELAPSED, GL_QUERY_COUNTER_BITS, &bits);
   CHECK(bits >= 32);
   glGenQueries(3, q);
   glCreateBuffers(1, &buffer);
   glNamedBufferData(buffer, sizeof words, words, GL_STREAM_READ);
   for (unsigned i = 0; i < 12; ++i) {
      glQueryCounter(q[0], GL_TIMESTAMP);
      glBeginQuery(GL_TIME_ELAPSED, q[1]);
      glDrawArrays(GL_TRIANGLES, 0, 3);
      glEndQuery(GL_TIME_ELAPSED);
      glQueryCounter(q[2], GL_TIMESTAMP);
      if (i == 0) {
         glGetQueryBufferObjectui64v(q[2], buffer, GL_QUERY_RESULT_AVAILABLE, 8);
         glGetQueryBufferObjectui64v(q[2], buffer, GL_QUERY_RESULT_NO_WAIT, 16);
         glGetQueryBufferObjectui64v(q[2], buffer, GL_QUERY_RESULT, 24);
         glGetNamedBufferSubData(buffer, 0, sizeof words, words);
      }
      glGetQueryObjectui64v(q[2], GL_QUERY_RESULT, &last);
      glGetQueryObjectui64v(q[0], GL_QUERY_RESULT, &first);
      glGetQueryObjectui64v(q[1], GL_QUERY_RESULT, &elapsed);
      glGetQueryObjectiv(q[2], GL_QUERY_RESULT_AVAILABLE, &ready);
      CHECK(!glGetError() && first && last >= first && first >= previous && ready);
#ifndef HOST_TEST
      CHECK(elapsed && elapsed <= last - first);
#endif
      previous = last;
      if (i == 0) {
         CHECK(words[0] == 17 && words[1] <= 1 && words[3] == last && words[4] == 19);
         CHECK(words[2] == last || (!words[1] && words[2] == 43));
      }
   }
   glGetInteger64v(GL_TIMESTAMP, &instant);
   CHECK(!glGetError() && instant > 0);
#ifndef HOST_TEST
   CHECK((GLuint64)instant >= previous);
#endif
   // Reissue without reading, then delete a pending result.
   glQueryCounter(q[0], GL_TIMESTAMP);
   glQueryCounter(q[0], GL_TIMESTAMP);
   glDeleteQueries(3, q);
   q[0] = q[1] = q[2] = 0;
   glFinish();
   CHECK(correct_pixel());
   ok = 1;
done:
   glDeleteQueries(3, q);
   glDeleteBuffers(1, &buffer);
   return ok && !glGetError();
}

// Bracket a quiet interval. The CPU interval excludes the two synchronous reads.
static int clock_units(void)
{
   GLint64 a = 0, b = 0;
   uint64_t outer = now();
   glGetInteger64v(GL_TIMESTAMP, &a);
   uint64_t begin = now();
   if (!outer || !begin) return 0;
#ifdef HOST_TEST
   struct timespec delay = {0, 100000000};
   if (nanosleep(&delay, NULL)) return 0;
#else
   extern int sceKernelUsleep(uint32_t);
   if (sceKernelUsleep(100000)) return 0;
#endif
   uint64_t end = now();
   glGetInteger64v(GL_TIMESTAMP, &b);
   uint64_t wall = now() - outer;
   printf("[ps5-timer] clock_delta=%" PRId64 " lower_ns=%" PRIu64 " wall_ns=%" PRIu64 "\n",
          (int64_t)(b - a), end - begin, wall);
   return !glGetError() && a > 0 && b > a && (uint64_t)(b - a) >= (end - begin) * 95 / 100 &&
          (uint64_t)(b - a) <= wall * 105 / 100;
}

int main(void)
{
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext c = EGL_NO_CONTEXT;
   EGLConfig cfg;
   EGLint count;
   int ok = 0;
   GLuint p = 0, vao = 0;
   const EGLint config[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                            EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 5,
                           EGL_NONE};
   const EGLint size[] = {EGL_WIDTH, Side, EGL_HEIGHT, Side, EGL_NONE};
   const char *src[] = {
      "#version 430 core\nconst vec2 v[3]=vec2[](vec2(-1,-1),vec2(3,-1),vec2(-1,3));"
      "void main(){gl_Position=vec4(v[gl_VertexID],0,1);}",
      "#version 430 core\nout vec4 color;void main(){color=vec4(0,1,0,1);}"
   };
   printf("[ps5-timer] begin\n");
   CHECK(eglInitialize(d, NULL, NULL) && eglBindAPI(EGL_OPENGL_API));
   CHECK(eglChooseConfig(d, config, &cfg, 1, &count) && count == 1);
   s = eglCreatePbufferSurface(d, cfg, size);
   c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   CHECK(s && c && eglMakeCurrent(d, s, s, c));
   glGenVertexArrays(1, &vao);
   glBindVertexArray(vao);
   p = glCreateProgram();
   for (int i = 0; i < 2; ++i) {
      GLuint shader = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
      glShaderSource(shader, 1, src + i, NULL);
      glCompileShader(shader);
      glAttachShader(p, shader);
      glDeleteShader(shader);
   }
   glLinkProgram(p);
   GLint linked = 0;
   glGetProgramiv(p, GL_LINK_STATUS, &linked);
   CHECK(linked);
   glUseProgram(p);
   glViewport(0, 0, Side, Side);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   glFinish();
   CHECK(correct_pixel());
   CHECK(clock_units());
   CHECK(counters());
   for (unsigned round = 0; round < 4; ++round) {
      CHECK(profile(round, round & 1));
      CHECK(profile(round, !(round & 1)));
   }
   ok = 1;
done:
   if (c && eglGetCurrentContext() == c) {
      glUseProgram(0);
      if (p) glDeleteProgram(p);
      glDeleteVertexArrays(1, &vao);
      glFinish();
      ok &= !glGetError();
      ok &= eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   }
   if (c) ok &= eglDestroyContext(d, c);
   if (s) ok &= eglDestroySurface(d, s);
   ok &= eglTerminate(d);
   printf("[ps5-timer] result=%s\n", ok ? "PASS" : "FAIL");
   return !ok;
}
