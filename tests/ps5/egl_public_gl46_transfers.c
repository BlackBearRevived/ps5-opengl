// SPDX-License-Identifier: GPL-3.0-or-later
// Fixed-size completed GL operations. Verification and logging are outside timing.
#define _POSIX_C_SOURCE 200809L
#define GL_GLEXT_PROTOTYPES 1
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GL/glcorearb.h>

enum { W = 512, H = 256, Samples = 32, Warmup = 3 };
enum operation { COLOR, INSET, DEPTH, RESOLVE, MIPMAP, OP_COUNT };
static const char *const names[] = {"rgba8", "inset", "depth", "resolve", "mipmap"};
static GLuint fb[2], rb[3], tex;
static uint8_t color[W * H * 4 + 32];
static float depth[W * H];

static uint64_t now(void)
{
   struct timespec t;
   if (clock_gettime(CLOCK_MONOTONIC, &t)) return 0;
   return (uint64_t)t.tv_sec * 1000000000u + t.tv_nsec;
}

static int compare(const void *a, const void *b)
{
   uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
   return (x > y) - (x < y);
}

// Asymmetric red/green and blue quadrants cross rows, layers of tiles and both inset edges.
static int verify_color(int x0, int y0, int w, int h, int scale)
{
   for (int y = 0; y < h; ++y) {
      for (int x = 0; x < w; ++x) {
         const uint8_t *p = color + 16 + (y * w + x) * 4;
         int right = x * scale + x0 >= W / 2, top = y * scale + y0 >= H / 2;
         // The 2x1 level merges blue across the two rows.
         // The 1x1 level merges red and green as well. Either tie rounding is valid.
         int rg_ok = scale >= W ? (p[0] == 127 || p[0] == 128) &&
                                   (p[1] == 127 || p[1] == 128)
                                : p[0] == 255 * right && p[1] == 255 * !right;
         int b_ok = scale >= H ? p[2] == 127 || p[2] == 128 : p[2] == 255 * top;
         if (!rg_ok || !b_ok || p[3] != 255) {
            printf("[ps5-transfer] mismatch x=%d y=%d got=%u,%u,%u,%u\n",
                   x, y, p[0], p[1], p[2], p[3]);
            return 0;
         }
      }
   }
   for (int i = 0; i < 16; ++i)
      if (color[i] != 0xa5 || color[16 + w * h * 4 + i] != 0xa5) return 0;
   return 1;
}

static void fill(int with_depth)
{
   glEnable(GL_SCISSOR_TEST);
   for (int j = 0; j < 2; ++j) {
      for (int i = 0; i < 2; ++i) {
         glScissor(i * W / 2, j * H / 2, W / 2, H / 2);
         glClearColor(i, !i, j, 1);
         glClearDepth(i == j ? 0.25 : 0.75);
         glClear(GL_COLOR_BUFFER_BIT | (with_depth ? GL_DEPTH_BUFFER_BIT : 0));
      }
   }
   glDisable(GL_SCISSOR_TEST);
}

static int setup(void)
{
   glCreateFramebuffers(2, fb);
   glCreateRenderbuffers(3, rb);
   glNamedRenderbufferStorage(rb[0], GL_RGBA8, W, H);
   glNamedRenderbufferStorage(rb[1], GL_DEPTH_COMPONENT32F, W, H);
   glNamedRenderbufferStorageMultisample(rb[2], 4, GL_RGBA8, W, H);
   glNamedFramebufferRenderbuffer(fb[0], GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, rb[0]);
   glNamedFramebufferRenderbuffer(fb[0], GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, rb[1]);
   glNamedFramebufferRenderbuffer(fb[1], GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, rb[2]);
   for (int i = 1; i >= 0; --i) {
      glBindFramebuffer(GL_FRAMEBUFFER, fb[i]);
      if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
         return 0;
      fill(!i);
   }
   glGenTextures(1, &tex);
   glBindTexture(GL_TEXTURE_2D, tex);
   glTexStorage2D(GL_TEXTURE_2D, 10, GL_RGBA8, W, H);
   memset(color, 0xa5, sizeof color);
   glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, color + 16);
   if (!verify_color(0, 0, W, H, 1)) return 0;
   glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, color + 16);
   glFinish();
   return glGetError() == GL_NO_ERROR;
}

static int measure(enum operation op)
{
   const int inset = op == INSET, x = inset ? 3 : 0, y = inset ? 7 : 0;
   const int w = inset ? W - 9 : W, h = inset ? H - 11 : H;
   uint64_t samples[Samples] = {0};
   glBindFramebuffer(GL_FRAMEBUFFER, fb[0]);
   for (unsigned i = 0; i < Warmup + Samples; ++i) {
      memset(color, 0xa5, sizeof color);
      if (op == DEPTH) memset(depth, 0, sizeof depth);
      if (op == RESOLVE) {
         glClearColor(0, 0, 0, 0);
         glClear(GL_COLOR_BUFFER_BIT);
      }
      glFinish();
      if (glGetError()) return 0;
      uint64_t start = now();
      switch (op) {
      case COLOR:
      case INSET:
         glReadPixels(x, y, w, h, GL_RGBA, GL_UNSIGNED_BYTE, color + 16);
         break;
      case DEPTH:
         glReadPixels(0, 0, W, H, GL_DEPTH_COMPONENT, GL_FLOAT, depth);
         break;
      case RESOLVE:
         glBlitNamedFramebuffer(fb[1], fb[0], 0, 0, W, H, 0, 0, W, H,
                                GL_COLOR_BUFFER_BIT, GL_NEAREST);
         break;
      case MIPMAP:
         glGenerateMipmap(GL_TEXTURE_2D);
         break;
      default:
         return 0;
      }
      glFinish();
      uint64_t end = now();
      if (!start || end <= start || glGetError()) return 0;
      if (i >= Warmup) samples[i - Warmup] = end - start;
      if (op == DEPTH) {
         for (int k = 0; k < W * H; ++k) {
            int same = (k % W >= W / 2) == (k / W >= H / 2);
            if (depth[k] != (same ? 0.25f : 0.75f)) return 0;
         }
      } else {
         if (op == RESOLVE)
            glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, color + 16);
         if (op == MIPMAP) {
            for (int level = 1; level <= 9; ++level) {
               int scale = 1 << level;
               memset(color, 0xa5, sizeof color);
               glGetTexImage(GL_TEXTURE_2D, level, GL_RGBA, GL_UNSIGNED_BYTE, color + 16);
#ifdef HOST_TEST
               const char *bad_level = getenv("PS5_TEST_BAD_MIP");
               if (bad_level && atoi(bad_level) == level)
                  color[16] ^= 64;
#endif
               if (!verify_color(0, 0, W / scale, scale < H ? H / scale : 1, scale))
                  return 0;
            }
         } else if (!verify_color(x, y, w, h, 1)) {
            return 0;
         }
      }
      if (glGetError()) return 0;
   }
   qsort(samples, Samples, sizeof *samples, compare);
   printf("[ps5-transfer] case=%s samples=%d warmup=%d width=%d height=%d p50_ns=%" PRIu64
          " p95_ns=%" PRIu64 " max_ns=%" PRIu64 "\n", names[op], Samples, Warmup, w, h,
          samples[15], samples[30], samples[31]);
   return 1;
}

int main(void)
{
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext c = EGL_NO_CONTEXT;
   EGLConfig cfg;
   EGLint count;
   const EGLint config[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                            EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 5,
                           EGL_NONE};
   const EGLint size[] = {EGL_WIDTH, W, EGL_HEIGHT, H, EGL_NONE};
   int ok = 0;
   printf("[ps5-transfer] begin\n");
   if (!eglInitialize(d, NULL, NULL) || !eglBindAPI(EGL_OPENGL_API) ||
       !eglChooseConfig(d, config, &cfg, 1, &count) || count != 1) goto done;
   s = eglCreatePbufferSurface(d, cfg, size);
   c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   if (!s || !c || !eglMakeCurrent(d, s, s, c)) goto done;
   if (!setup()) goto done;
   for (int op = 0; op < OP_COUNT; ++op) {
      if (!measure((enum operation)op)) {
         printf("[ps5-transfer] failed case=%s\n", names[op]);
         goto done;
      }
   }
   ok = 1;
done:
   if (c && eglGetCurrentContext() == c) {
      glBindFramebuffer(GL_FRAMEBUFFER, 0);
      glDeleteFramebuffers(2, fb);
      glDeleteRenderbuffers(3, rb);
      glDeleteTextures(1, &tex);
      glFinish();
      ok &= !glGetError();
      ok &= eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   }
   if (c) ok &= eglDestroyContext(d, c);
   if (s) ok &= eglDestroySurface(d, s);
   ok &= eglTerminate(d);
   printf("[ps5-transfer] result=%s\n", ok ? "PASS" : "FAIL");
   return !ok;
}
