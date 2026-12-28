// SPDX-License-Identifier: GPL-3.0-or-later
// Sample the raw packet clock without changing the public GL time units.
#define _POSIX_C_SOURCE 200809L
#include <inttypes.h>
#include <stdio.h>
#include <time.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>

extern uint64_t ps5_test_gpu_clock(void);
extern int sceKernelUsleep(uint32_t);

#define CHECK(expr) do { if (!(expr)) { \
   printf("[ps5-clock] FAIL line=%d %s\n", __LINE__, #expr); goto done; } } while (0)

static uint64_t now(void)
{
   struct timespec ts;
   if (clock_gettime(CLOCK_MONOTONIC, &ts)) return 0;
   return (uint64_t)ts.tv_sec * 1000000000u + ts.tv_nsec;
}

static int measure(unsigned index, unsigned periods)
{
   uint64_t outer = now();
   uint64_t a = ps5_test_gpu_clock();
   uint64_t begin = now();
   for (unsigned i = 0; i < periods; i++)
      if (sceKernelUsleep(100000)) return 0;
   uint64_t end = now();
   uint64_t b = ps5_test_gpu_clock();
   uint64_t finish = now();
   if (!outer || outer > begin || begin >= end || end > finish || !a || b <= a) return 0;
   printf("[ps5-clock] sample=%u ticks=%" PRIu64 " lower_ns=%" PRIu64 " upper_ns=%" PRIu64 "\n",
          index, b - a, end - begin, finish - outer);
   return 1;
}

int main(void)
{
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext c = EGL_NO_CONTEXT;
   EGLConfig cfg;
   EGLint count;
   int ok = 0;
   const EGLint config[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                            EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 5,
                           EGL_NONE};
   const EGLint size[] = {EGL_WIDTH, 32, EGL_HEIGHT, 32, EGL_NONE};
   GLubyte pixel[4] = {0};

   printf("[ps5-clock] begin\n");
   CHECK(eglInitialize(d, NULL, NULL) && eglBindAPI(EGL_OPENGL_API));
   CHECK(eglChooseConfig(d, config, &cfg, 1, &count) && count == 1);
   s = eglCreatePbufferSurface(d, cfg, size);
   c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   CHECK(s && c && eglMakeCurrent(d, s, s, c));
   glClearColor(0, 1, 0, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   glFinish();
   CHECK(ps5_test_gpu_clock());
   for (unsigned i = 0; i < 10; ++i)
      CHECK(measure(i, i == 9 ? 20 : 1));
   glReadPixels(16, 16, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixel);
   CHECK(!glGetError() && !pixel[0] && pixel[1] == 255 && !pixel[2] && pixel[3] == 255);
   ok = 1;
done:
   if (c && eglGetCurrentContext() == c)
      ok &= eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   if (c) ok &= eglDestroyContext(d, c);
   if (s) ok &= eglDestroySurface(d, s);
   ok &= eglTerminate(d);
   printf("[ps5-clock] result=%s\n", ok ? "PASS" : "FAIL");
   return !ok;
}
