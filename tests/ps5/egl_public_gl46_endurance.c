// SPDX-License-Identifier: GPL-3.0-or-later
// Native display matrix and opt-in timed interval-zero run (diagnostic SDK).
#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <ps5_opengl_display_modes.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>

#ifndef PS5_SOAK_SECONDS
#define PS5_SOAK_SECONDS 0
#endif
extern void ps5_opengl_heap_snapshot(const char *, unsigned);
extern void ps5_test_fence_counts(uint64_t *, uint64_t *);
extern int sceKernelDebugOutText(int, const char *);

static void record(const char *format, ...)
{
   char body[448], line[512];
   va_list args;
   va_start(args, format);
   vsnprintf(body, sizeof(body), format, args);
   va_end(args);
   snprintf(line, sizeof(line), "[ps5-stability] %s\n", body);
   fputs(line, stdout);
   sceKernelDebugOutText(0, line);
}

static uint64_t usec(void)
{
   struct timespec ts;
   if (clock_gettime(CLOCK_MONOTONIC, &ts))
      return 0;
   return (uint64_t)ts.tv_sec * 1000000u + ts.tv_nsec / 1000u;
}

static int snapshot(const char *phase, unsigned sample)
{
   uint64_t made, freed;
   ps5_test_fence_counts(&made, &freed);
   ps5_opengl_heap_snapshot(phase, sample);
   record("phase=%s sample=%u created=%" PRIu64 " freed=%" PRIu64, phase, sample, made, freed);
   return made == freed;
}

static GLuint program(void)
{
   const char *sources[] = {"#version 330 core\n"
                            "const vec2 p[3]=vec2[](vec2(-1,-1),vec2(3,-1),vec2(-1,3));"
                            "void main(){gl_Position=vec4(p[gl_VertexID],0,1);}",
                            "#version 330 core\n"
                            "out vec4 color; void main(){color=vec4(0,0.125,0.25,1);}"};
   GLuint p = glCreateProgram();
   for (int i = 0; i < 2; ++i) {
      GLuint s = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
      glShaderSource(s, 1, &sources[i], NULL);
      glCompileShader(s);
      glAttachShader(p, s);
      glDeleteShader(s);
   }
   glLinkProgram(p);
   GLint linked = 0;
   glGetProgramiv(p, GL_LINK_STATUS, &linked);
   if (!linked) {
      char message[256] = {0};
      glGetProgramInfoLog(p, sizeof(message), NULL, message);
      record("link failed %s", message);
      glDeleteProgram(p);
      return 0;
   }
   return p;
}

static int position(unsigned frame, int span)
{
   int n = frame % (2 * span);
   return n > span ? 2 * span - n : n;
}

// The triangle extends past two viewport edges. Check the entire square
// and every visible pixel of a one-pixel black border, outside timed frames.
static int square(int x, int y, int w, int h)
{
   static GLubyte pixels[130 * 130][4];
   int left = x > 0 ? x - 1 : x, bottom = y > 0 ? y - 1 : y;
   int width = x + 128 + (x + 128 < w) - left;
   int height = y + 128 + (y + 128 < h) - bottom;
   glReadPixels(left, bottom, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
   for (int j = 0; j < height; ++j) {
      for (int i = 0; i < width; ++i) {
         int px = left + i, py = bottom + j;
         int inside = px >= x && px < x + 128 && py >= y && py < y + 128;
         const GLubyte *p = pixels[j * width + i];
         int blue = p[1] >= 31 && p[1] <= 33 && p[2] >= 63 && p[2] <= 65;
         if (p[0] || p[3] != 255 || (inside ? !blue : (p[1] || p[2]))) {
            record("pixel %d,%d expected %s rgba=%u,%u,%u,%u", px, py,
                   inside ? "blue" : "black", p[0], p[1], p[2], p[3]);
            return 0;
         }
      }
   }
   return 1;
}

// Move a dim square continually so the long run has no stationary overlay.
static int frame(EGLDisplay d, EGLSurface surface, unsigned i, int w, int h, int probe)
{
   int x = position(i * 3u, w - 128), y = position(i * 2u, h - 128);
   glViewport(x, y, 128, 128);
   glClear(GL_COLOR_BUFFER_BIT);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   if (probe && !square(x, y, w, h))
      return 0;
   if (!eglSwapBuffers(d, surface))
      return 0;
   if (probe) {
      glReadBuffer(GL_FRONT);
      int match = square(x, y, w, h);
      glReadBuffer(GL_BACK);
      if (!match)
         return 0;
   }
   return glGetError() == GL_NO_ERROR;
}

struct timing {
   unsigned bins[1001], frames, late;
   uint64_t total, maximum;
};

static void add_frame(struct timing *t, uint64_t us, unsigned hz)
{
   // A CPU frame interval over 1.5 display periods is late by this metric.
   if (us > 1500000u / hz)
      ++t->late;
   ++t->frames;
   t->total += us;
   if (us > t->maximum)
      t->maximum = us;
   ++t->bins[us >= 100000 ? 1000 : (us + 99) / 100];
}

static unsigned percentile(const struct timing *t, unsigned percent)
{
   unsigned remaining = (unsigned)(((uint64_t)t->frames * percent + 99) / 100);
   for (unsigned i = 0; i < 1000; ++i) {
      if (t->bins[i] >= remaining)
         return 100 * i;
      remaining -= t->bins[i];
   }
   return 100000;
}

#define CHECK(expr)                                                                              \
   do {                                                                                          \
      if (!(expr)) {                                                                             \
         record("FAIL line=%d %s egl=%x gl=%x", __LINE__, #expr, eglGetError(),                  \
                eglGetCurrentContext() ? glGetError() : 0);                                      \
         goto cleanup;                                                                           \
      }                                                                                          \
   } while (0)

static int run(EGLDisplay d, int w, int h, int requested, unsigned index, unsigned seconds)
{
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext c = EGL_NO_CONTEXT;
   EGLConfig cfg;
   EGLint count, width, height, hz;
   const EGLint config[] = {EGL_RENDERABLE_TYPE,
                            EGL_OPENGL_BIT,
                            EGL_SURFACE_TYPE,
                            EGL_WINDOW_BIT,
                            EGL_RED_SIZE,
                            8,
                            EGL_GREEN_SIZE,
                            8,
                            EGL_BLUE_SIZE,
                            8,
                            EGL_ALPHA_SIZE,
                            8,
                            EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 6,
                           EGL_NONE};
   const EGLint back[] = {EGL_RENDER_BUFFER, EGL_BACK_BUFFER, EGL_NONE};
   GLuint vao = 0, p = 0;
   unsigned i = 0;
   int ok = 0, initialized = 0;
   uint64_t start = usec();
   record("open index=%u mode=%dx%d requested=%d", index, w, h, requested);
   CHECK(start && eglSetDisplayModePS5(d, w, h) && eglSetDisplayRefreshPS5(d, requested));
   CHECK(eglInitialize(d, NULL, NULL));
   initialized = 1;
   CHECK(eglBindAPI(EGL_OPENGL_API) && eglChooseConfig(d, config, &cfg, 1, &count) && count == 1);
   s = eglCreateWindowSurface(d, cfg, 0, back);
   CHECK(s);
   c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   CHECK(c && eglMakeCurrent(d, s, s, c));
   CHECK(eglQuerySurface(d, s, EGL_WIDTH, &width) && eglQuerySurface(d, s, EGL_HEIGHT, &height));
   CHECK(width == w && height == h);
   GLint dbl = 0, draw = 0, read = 0;
   glGetIntegerv(GL_DOUBLEBUFFER, &dbl);
   glGetIntegerv(GL_DRAW_BUFFER, &draw);
   glGetIntegerv(GL_READ_BUFFER, &read);
   CHECK(dbl && draw == GL_BACK && read == GL_BACK);
   p = program();
   CHECK(p);
   glUseProgram(p);
   glGenVertexArrays(1, &vao);
   glBindVertexArray(vao);
   glClearColor(0, 0, 0, 1);
   CHECK(eglSwapInterval(d, 2));
   CHECK(frame(d, s, i++, w, h, 1));
   CHECK(eglGetDisplayModePS5(d, &width, &height, &hz));
   CHECK(width == w && height == h && (hz == requested || (requested == 120 && hz == 60)));
   record("ready index=%u actual=%dx%d hz=%d first_us=%" PRIu64, index, width, height, hz,
          usec() - start);

   CHECK(eglSwapInterval(d, -1));
   CHECK(frame(d, s, i++, w, h, 1));
   GLsync fence = glFenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE, 0);
   CHECK(fence);
   glFlush();
   GLenum wait = glClientWaitSync(fence, 0, 0);
   if (wait == GL_TIMEOUT_EXPIRED)
      wait = glClientWaitSync(fence, GL_SYNC_FLUSH_COMMANDS_BIT, 1000000000ULL);
   glDeleteSync(fence);
   CHECK(wait == GL_ALREADY_SIGNALED || wait == GL_CONDITION_SATISFIED);
   CHECK(eglWaitClient() && glGetError() == GL_NO_ERROR);

   for (int interval = 0; interval <= (seconds ? 0 : 1); ++interval) {
      CHECK(eglSwapInterval(d, interval));
      for (int j = 0; j < 30; ++j)
         CHECK(frame(d, s, i++, w, h, 0));
      CHECK(frame(d, s, i++, w, h, 1));
      glFinish();
      unsigned sample = 2 * index + interval;
      CHECK(snapshot("warm", sample));
      struct timing t = {0};
      uint64_t begin = usec(), last = begin;
      uint64_t deadline = begin + (uint64_t)seconds * 1000000;
      unsigned minute = 0;
      CHECK(begin);
      do {
         CHECK(frame(d, s, i++, w, h, 0));
         uint64_t now = usec();
         CHECK(now >= last);
         add_frame(&t, now - last, hz);
         last = now;
         // Keep receipt output and the synchronous pixel check outside timed frames.
         if (seconds && now - begin >= (uint64_t)(minute + 1) * 60000000) {
            ++minute;
            CHECK(frame(d, s, i++, w, h, 1) && eglWaitClient());
            CHECK(snapshot("soak", minute));
            record("minute=%u frames=%u wall_us=%" PRIu64, minute, t.frames, now - begin);
            last = usec();
            CHECK(last >= now);
         }
      } while (seconds ? last < deadline : t.frames < 90);
      CHECK(frame(d, s, i++, w, h, 1) && eglWaitClient());
      CHECK(snapshot("end", sample));
      CHECK(eglGetDisplayModePS5(d, &width, &height, &hz));
      CHECK(width == w && height == h && (hz == requested || (requested == 120 && hz == 60)));
      record("index=%u mode=%dx%d requested=%d hz=%d interval=%d frames=%u "
             "timed_us=%" PRIu64 " wall_us=%" PRIu64 " p50_us=%u p95_us=%u p99_us=%u "
             "max_us=%" PRIu64 " late=%u",
             index, w, h, requested, hz, interval, t.frames, t.total, last - begin,
             percentile(&t, 50), percentile(&t, 95), percentile(&t, 99), t.maximum, t.late);
      CHECK(t.total && glGetError() == GL_NO_ERROR);
   }
   ok = 1;
cleanup:
   if (c && eglGetCurrentContext() == c) {
      glUseProgram(0);
      if (p)
         glDeleteProgram(p);
      if (vao)
         glDeleteVertexArrays(1, &vao);
      glFinish();
      ok &= glGetError() == GL_NO_ERROR;
      ok &= eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   }
   if (c)
      ok &= eglDestroyContext(d, c);
   if (s)
      ok &= eglDestroySurface(d, s);
   if (initialized)
      ok &= eglTerminate(d);
   ok &= snapshot("closed", index);
   record("close index=%u ok=%d", index, ok);
   return ok;
}

int main(void)
{
   const int sizes[][2] = {{1920, 1080}, {2560, 1440}, {3840, 2160}};
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   record("begin seconds=%d cache_dir=%d", PS5_SOAK_SECONDS,
          getenv("PS5_SHADER_CACHE_DIR") != NULL);
   int ok = d && snapshot("start", 0);
   if (PS5_SOAK_SECONDS && ok)
      ok = run(d, 1920, 1080, 120, 0, PS5_SOAK_SECONDS);
   else {
      for (unsigned i = 0; i < 6 && ok; ++i)
         ok = run(d, sizes[i / 2][0], sizes[i / 2][1], i % 2 ? 120 : 60, i, 0);
   }
   record("result=%s", ok ? "PASS" : "FAIL");
   return !ok;
}
