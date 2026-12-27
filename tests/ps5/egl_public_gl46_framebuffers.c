// SPDX-License-Identifier: GPL-3.0-or-later
// Compare the bound and direct state access paths with measured attachment properties.
#include <stdarg.h>
#include <stdio.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>

#ifndef HOST_TEST
extern int sceKernelDebugOutText(int, const char *);
#endif

static void log_case(const char *format, ...)
{
   char text[416], line[480];
   va_list args;
   va_start(args, format);
   vsnprintf(text, sizeof(text), format, args);
   va_end(args);
   snprintf(line, sizeof(line), "[ps5-fbo] %s\n", text);
   fputs(line, stdout);
#ifndef HOST_TEST
   sceKernelDebugOutText(0, line);
#endif
}

#define REQUIRE(condition)                                                                       \
   do {                                                                                          \
      if (!(condition)) {                                                                        \
         log_case("FAIL line=%d %s egl=%x gl=%x", __LINE__, #condition, eglGetError(),           \
                  eglGetCurrentContext() ? glGetError() : 0);                                    \
         return 0;                                                                               \
      }                                                                                          \
   } while (0)

static int status(GLuint fbo, const char *label, GLenum expected)
{
   glBindFramebuffer(GL_FRAMEBUFFER, 0);
   GLenum named = glCheckNamedFramebufferStatus(fbo, GL_FRAMEBUFFER);
   glBindFramebuffer(GL_FRAMEBUFFER, fbo);
   GLenum bound = glCheckFramebufferStatus(GL_FRAMEBUFFER);
   GLenum error = glGetError();
   log_case("%s named=%x bound=%x expected=%x error=%x", label, named, bound, expected, error);
   return named == expected && bound == expected && !error;
}

static int layers(GLuint fbo, GLenum attachment, int expected)
{
   GLint layered = -1;
   glGetNamedFramebufferAttachmentParameteriv(fbo, attachment, GL_FRAMEBUFFER_ATTACHMENT_LAYERED,
                                              &layered);
   log_case("attachment=%x layered=%d", attachment, layered);
   return glGetError() == GL_NO_ERROR && layered == expected;
}

static int attachments(void)
{
   GLuint fbo, r[3], t[5];
   GLint samples[3], fixed[2];
   glCreateFramebuffers(1, &fbo);
   glCreateRenderbuffers(3, r);
   glCreateTextures(GL_TEXTURE_2D, 1, t);
   glTextureStorage2D(t[0], 1, GL_RGBA8, 16, 16);
   glNamedFramebufferTexture(fbo, GL_COLOR_ATTACHMENT0, t[0], 0);
   glNamedRenderbufferStorageMultisample(r[0], 4, GL_DEPTH_COMPONENT32F, 16, 16);
   glGetNamedRenderbufferParameteriv(r[0], GL_RENDERBUFFER_SAMPLES, &samples[0]);
   log_case("RGBA8 ordinary texture + D32F samples=%d", samples[0]);
   REQUIRE(samples[0] == 4);
   glNamedFramebufferRenderbuffer(fbo, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, r[0]);
   REQUIRE(status(fbo, "true mixed samples", GL_FRAMEBUFFER_INCOMPLETE_MULTISAMPLE));
   glNamedRenderbufferStorage(r[0], GL_DEPTH_COMPONENT32F, 16, 16);
   REQUIRE(status(fbo, "depth reallocated single", GL_FRAMEBUFFER_COMPLETE));
   glNamedRenderbufferStorageMultisample(r[0], 4, GL_DEPTH_COMPONENT32F, 16, 16);
   REQUIRE(status(fbo, "depth reallocated 4x", GL_FRAMEBUFFER_INCOMPLETE_MULTISAMPLE));
   glNamedFramebufferRenderbuffer(fbo, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, 0);
   REQUIRE(status(fbo, "depth detached", GL_FRAMEBUFFER_COMPLETE));

   // Model the three optional checks from the 4.6.8.1 DSA framebuffer case.
   // Requested counts can round up. Compare the allocated counts.
   for (int i = 0; i < 2; i++) {
      glNamedRenderbufferStorageMultisample(r[i], i + 1, GL_R8, 1, 1);
      glGetNamedRenderbufferParameteriv(r[i], GL_RENDERBUFFER_SAMPLES, &samples[i]);
      glNamedFramebufferRenderbuffer(fbo, GL_COLOR_ATTACHMENT0 + i, GL_RENDERBUFFER, r[i]);
   }
   log_case("R8 rb requests=1,2 actual=%d,%d", samples[0], samples[1]);
   REQUIRE(samples[0] >= 1 && samples[1] >= 2);
   REQUIRE(status(fbo, "rounded rb",
                  samples[0] == samples[1] ? GL_FRAMEBUFFER_COMPLETE
                                           : GL_FRAMEBUFFER_INCOMPLETE_MULTISAMPLE));
   glCreateTextures(GL_TEXTURE_2D_MULTISAMPLE, 2, t + 1);
   for (int i = 0; i < 2; i++) {
      glTextureStorage2DMultisample(t[1 + i], 2 + 2 * i, GL_R8, 1, 1, i ? GL_TRUE : GL_FALSE);
      glGetTextureLevelParameteriv(t[1 + i], 0, GL_TEXTURE_SAMPLES, &samples[i]);
      glGetTextureLevelParameteriv(t[1 + i], 0, GL_TEXTURE_FIXED_SAMPLE_LOCATIONS, &fixed[i]);
      glNamedFramebufferTexture(fbo, GL_COLOR_ATTACHMENT0 + i, t[1 + i], 0);
   }
   glNamedFramebufferRenderbuffer(fbo, GL_COLOR_ATTACHMENT2, GL_RENDERBUFFER, r[0]);
   glGetNamedRenderbufferParameteriv(r[0], GL_RENDERBUFFER_SAMPLES, &samples[2]);
   log_case("R8 tex requests=2,4 actual=%d,%d fixed=%d,%d rb=%d", samples[0], samples[1],
            fixed[0], fixed[1], samples[2]);
   REQUIRE(samples[0] >= 2 && samples[1] >= 4 && fixed[0] == 0 && fixed[1] == 1);
   REQUIRE(status(fbo, "mixed fixed locations", GL_FRAMEBUFFER_INCOMPLETE_MULTISAMPLE));
   glNamedFramebufferRenderbuffer(fbo, GL_COLOR_ATTACHMENT2, GL_RENDERBUFFER, 0);
   glCreateTextures(GL_TEXTURE_3D, 1, &t[3]);
   glTextureStorage3D(t[3], 1, GL_R8, 2, 2, 2);
   glCreateTextures(GL_TEXTURE_2D, 1, &t[4]);
   glTextureStorage2D(t[4], 1, GL_R8, 1, 1);
   glFramebufferTexture3D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_3D, t[3], 0, 0);
   glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT1, GL_TEXTURE_2D, t[4], 0);
   REQUIRE(layers(fbo, GL_COLOR_ATTACHMENT0, 0) && layers(fbo, GL_COLOR_ATTACHMENT1, 0));
   REQUIRE(status(fbo, "3D slice + 2D", GL_FRAMEBUFFER_COMPLETE));
   GLuint array;
   glCreateTextures(GL_TEXTURE_2D_ARRAY, 1, &array);
   glTextureStorage3D(array, 1, GL_R8, 1, 1, 2);
   glNamedFramebufferTexture(fbo, GL_COLOR_ATTACHMENT0, array, 0);
   REQUIRE(layers(fbo, GL_COLOR_ATTACHMENT0, 1) && layers(fbo, GL_COLOR_ATTACHMENT1, 0));
   REQUIRE(status(fbo, "array + 2D", GL_FRAMEBUFFER_INCOMPLETE_LAYER_TARGETS));
   glNamedFramebufferTextureLayer(fbo, GL_COLOR_ATTACHMENT0, array, 0, 1);
   REQUIRE(layers(fbo, GL_COLOR_ATTACHMENT0, 0));
   REQUIRE(status(fbo, "array slice + 2D", GL_FRAMEBUFFER_COMPLETE));
   glBindFramebuffer(GL_FRAMEBUFFER, 0);
   glDeleteFramebuffers(1, &fbo);
   glDeleteTextures(5, t);
   glDeleteTextures(1, &array);
   glDeleteRenderbuffers(3, r);
   REQUIRE(!glGetError());
   return 1;
}

static int pixel(GLenum source, int red, int green)
{
   GLubyte rgba[4] = {0};
   glReadBuffer(source);
   glReadPixels(1, 1, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
   GLenum error = glGetError();
   log_case("read=%x rgba=%u,%u,%u,%u error=%x", source, rgba[0], rgba[1], rgba[2], rgba[3],
            error);
   return !error && rgba[0] == red && rgba[1] == green && !rgba[2] && rgba[3] == 255;
}

static int surface_case(EGLDisplay d, EGLConfig cfg, int window)
{
   const EGLint dims[] = {EGL_WIDTH, 16, EGL_HEIGHT, 16, EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR,
                           4,
                           EGL_CONTEXT_MINOR_VERSION_KHR,
                           5,
                           EGL_CONTEXT_OPENGL_PROFILE_MASK_KHR,
                           EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT_KHR,
                           EGL_NONE};
   EGLSurface s =
       window ? eglCreateWindowSurface(d, cfg, 0, NULL) : eglCreatePbufferSurface(d, cfg, dims);
   REQUIRE(s);
   EGLContext c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   REQUIRE(c);
   EGLint pref, actual;
   REQUIRE(eglQuerySurface(d, s, EGL_RENDER_BUFFER, &pref));
   REQUIRE(eglQueryContext(d, c, EGL_RENDER_BUFFER, &actual) && actual == EGL_NONE);
   REQUIRE(eglMakeCurrent(d, s, s, c));
   REQUIRE(eglQueryContext(d, c, EGL_RENDER_BUFFER, &actual));
   GLboolean dbl = 0;
   GLint draw = 0, read = 0;
   glGetBooleanv(GL_DOUBLEBUFFER, &dbl);
   glGetIntegerv(GL_DRAW_BUFFER, &draw);
   glGetIntegerv(GL_READ_BUFFER, &read);
   GLenum error = glGetError();
   log_case("%s surface=%x context=%x double=%d draw=%x read=%x error=%x",
            window ? "window" : "pbuffer", pref, actual, dbl, draw, read, error);
   REQUIRE(!error && pref == EGL_BACK_BUFFER && actual == EGL_BACK_BUFFER);
   REQUIRE(read == (dbl ? GL_BACK : GL_FRONT));
   if (window)
      REQUIRE(draw == read);
   else {
      // Mesa may alias BACK to the sole color buffer on a pbuffer.
      REQUIRE(draw == GL_FRONT || draw == GL_BACK);
      glDrawBuffer(GL_FRONT);
   }
   if (!window)
      REQUIRE(attachments());
   if (dbl) {
      // No intervening read, bind or draw-buffer change may force Mesa to
      // refresh the cached framebuffer before the second clear. A stale
      // back attachment leaves every second presented frame untouched.
      glDisable(GL_DITHER);
      for (int interval = 1; interval >= 0; --interval) {
         REQUIRE(eglSwapInterval(d, interval));
         for (unsigned i = 0; i < 4; ++i) {
            glClearColor(0, (8 + i + 4 * interval) / 255.0f, 0, 1);
            glClear(GL_COLOR_BUFFER_BIT);
            REQUIRE(eglSwapBuffers(d, s));
         }
         log_case("consecutive swaps=4 interval=%d", interval);
         REQUIRE(pixel(GL_FRONT, 0, 11 + 4 * interval));
      }
      REQUIRE(eglSwapInterval(d, 1));
   }
   // Keep the visible probes dim. The offscreen control uses full intensity.
   const int level = window ? 16 : 255;
   glClearColor(level / 255.0f, 0, 0, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   REQUIRE(pixel(read, level, 0));
   REQUIRE(eglSwapBuffers(d, s));
   // Only examine new back contents after fully defining them.
   if (dbl)
      REQUIRE(pixel(GL_FRONT, level, 0));
   glClearColor(0, level / 255.0f, 0, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   REQUIRE(pixel(read, 0, level));
   if (dbl)
      REQUIRE(pixel(GL_FRONT, level, 0));
   REQUIRE(eglSwapBuffers(d, s));
   if (dbl) {
      REQUIRE(pixel(GL_FRONT, 0, level));
      // An asynchronous flip must also invalidate both cached attachments.
      REQUIRE(eglSwapInterval(d, 0));
      glClearColor(level / 255.0f, 0, 0, 1);
      glClear(GL_COLOR_BUFFER_BIT);
      REQUIRE(pixel(GL_BACK, level, 0));
      REQUIRE(pixel(GL_FRONT, 0, level));
      REQUIRE(eglSwapBuffers(d, s));
      REQUIRE(pixel(GL_FRONT, level, 0));
   }
   REQUIRE(!glGetError());
   REQUIRE(eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
   REQUIRE(eglQueryContext(d, c, EGL_RENDER_BUFFER, &actual) && actual == EGL_NONE);
   REQUIRE(eglDestroyContext(d, c));
   REQUIRE(eglDestroySurface(d, s));
   REQUIRE(dbl == window);
   return 1;
}

static int run(void)
{
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLConfig cfg;
   EGLint count;
#ifdef HOST_TEST
   const EGLint type = EGL_PBUFFER_BIT;
#else
   const EGLint type = EGL_PBUFFER_BIT | EGL_WINDOW_BIT;
#endif
   const EGLint config[] = {EGL_RENDERABLE_TYPE,
                            EGL_OPENGL_BIT,
                            EGL_SURFACE_TYPE,
                            type,
                            EGL_RED_SIZE,
                            8,
                            EGL_GREEN_SIZE,
                            8,
                            EGL_BLUE_SIZE,
                            8,
                            EGL_ALPHA_SIZE,
                            8,
                            EGL_NONE};
   REQUIRE(eglInitialize(d, NULL, NULL) && eglBindAPI(EGL_OPENGL_API));
   REQUIRE(eglChooseConfig(d, config, &cfg, 1, &count) && count == 1);
   REQUIRE(surface_case(d, cfg, 0));
#ifndef HOST_TEST
   REQUIRE(surface_case(d, cfg, 1));
#endif
   REQUIRE(eglTerminate(d));
   return 1;
}

int main(void)
{
   log_case("begin");
   int ok = run();
   log_case("%s", ok ? "PASS" : "FAIL");
   return ok ? 0 : 1;
}
