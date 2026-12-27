// PS5 OpenGL - OpenGL implementation for PlayStation 5.
// Copyright (C) 2026 BlackBearReloaded
// SPDX-License-Identifier: GPL-3.0-or-later

/* Limit only this test's new direct allocations during creation. No context,
 * other worker or process shares the test's artificial budget. */
#include <stdarg.h>
#include <stdio.h>
#include <EGL/egl.h>

extern int sceKernelDebugOutText(int, const char *);
void ps5_pbuffer_budget_begin(size_t bytes);
int ps5_pbuffer_budget_end(void);

static void report(const char *fmt, ...)
{
   char body[320], line[384];
   va_list args;
   va_start(args, fmt);
   vsnprintf(body, sizeof(body), fmt, args);
   va_end(args);
   snprintf(line, sizeof(line), "[ps5-pbuffer] %s\n", body);
   fputs(line, stdout);
   sceKernelDebugOutText(0, line);
}

struct scenario {
   EGLint width, height, largest, blocks;
   EGLint expected_width, expected_height, denials;
};

/* 64 KiB units. 512x512 needs 32 each for color and depth, plus 4 for S8.
 * Zero expected dimensions mean that even the requested policy cannot fit. */
static const struct scenario cases[] = {
   {512, 512, EGL_FALSE, 68, 512, 512, 0},
   {512, 512, EGL_TRUE,  68, 512, 512, 0},
   {512, 512, EGL_FALSE, 67,   0,   0, 1},
   {512, 512, EGL_TRUE,  67, 512, 256, 1},
   {512, 512, EGL_TRUE,  65, 256, 256, 2},
   {512, 512, EGL_TRUE,  64,   0,   0, 3},
   {512, 512, EGL_TRUE,  32,   0,   0, 3},
   {512, 512, EGL_TRUE,  31,   0,   0, 1},
   {1024, 128, EGL_TRUE, 67, 768, 128, 1},
   {1920, 1080, EGL_TRUE, 359, 1920, 1024, 1},
   {1, 1, EGL_TRUE, 65, 1, 1, 0},
};

static int run(EGLDisplay display, EGLConfig config, const struct scenario *test)
{
   const EGLint attrs[] = {EGL_WIDTH, test->width, EGL_HEIGHT, test->height,
                           EGL_LARGEST_PBUFFER, test->largest, EGL_NONE};
   EGLint width = 0, height = 0, largest = -1;
   ps5_pbuffer_budget_begin((size_t)test->blocks * 65536);
   EGLSurface surface = eglCreatePbufferSurface(display, config, attrs);
   EGLint error = eglGetError();
   int ok;
   if (surface != EGL_NO_SURFACE) {
      ok = error == EGL_SUCCESS && test->expected_width &&
           eglQuerySurface(display, surface, EGL_WIDTH, &width) &&
           eglQuerySurface(display, surface, EGL_HEIGHT, &height) &&
           eglQuerySurface(display, surface, EGL_LARGEST_PBUFFER, &largest) &&
           largest == test->largest;
      ok &= eglDestroySurface(display, surface);
   } else {
      ok = !test->expected_width && error == EGL_BAD_ALLOC;
   }
   int denied = ps5_pbuffer_budget_end();
   ok &= width == test->expected_width && height == test->expected_height &&
         denied == test->denials && eglGetError() == EGL_SUCCESS;
   report("request=%dx%d largest=%d blocks=%d actual=%dx%d egl=%x denied=%d ok=%d",
          test->width, test->height, test->largest, test->blocks, width, height,
          error, denied, ok);
   return ok;
}

int main(void)
{
   EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLConfig config;
   EGLint count;
   const EGLint filters[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE,
                             EGL_OPENGL_BIT, EGL_ALPHA_SIZE, 8, EGL_NONE};
   int ok = eglInitialize(display, NULL, NULL) && eglBindAPI(EGL_OPENGL_API) &&
            eglChooseConfig(display, filters, &config, 1, &count) && count == 1;
   unsigned passed = 0;
   if (ok) {
      /* Warm up outside the wrapper limit before checking per-case cleanup. */
      const EGLint attrs[] = {EGL_WIDTH, 64, EGL_HEIGHT, 64, EGL_NONE};
      EGLSurface warm = eglCreatePbufferSurface(display, config, attrs);
      ok = warm != EGL_NO_SURFACE && eglDestroySurface(display, warm);
   }
   if (ok) {
      for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i)
         passed += run(display, config, &cases[i]);
      ok = passed == sizeof(cases) / sizeof(cases[0]);
   }
   ok &= eglReleaseThread();
   ok &= eglTerminate(display);
   report("result=%s passed=%u", ok ? "PASS" : "FAIL", passed);
   return !ok;
}
