// SPDX-License-Identifier: GPL-3.0-or-later
// Pixel checks for shared buffers, strided commands and deferred EGL deletion.
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>

#ifndef HOST_TEST
extern int sceKernelDebugOutText(int, const char *);
#endif
static void report(const char *msg)
{
   char line[512];
   snprintf(line, sizeof(line), "[ps5-gl-regression] %s\n", msg);
   fputs(line, stdout);
#ifndef HOST_TEST
   sceKernelDebugOutText(0, line);
#endif
}

#define CHECK(expr)                                                                           \
   do {                                                                                       \
      if (!(expr)) {                                                                          \
         char failure[384];                                                                   \
         snprintf(failure, sizeof(failure), "FAIL line=%d %s egl=%x gl=%x", __LINE__, #expr,  \
                  eglGetError(), eglGetCurrentContext() ? glGetError() : 0);                  \
         report(failure);                                                                     \
         goto done;                                                                           \
      }                                                                                       \
   } while (0)

#ifdef HOST_TEST
// llvmpipe exposes the count variants through ARB_indirect_parameters on GL 4.5.
static int has_indirect_count(void)
{
   GLint count = 0;
   glGetIntegerv(GL_NUM_EXTENSIONS, &count);
   for (GLint i = 0; i < count; ++i) {
      const GLubyte *name = glGetStringi(GL_EXTENSIONS, i);
      if (name && !strcmp((const char *)name, "GL_ARB_indirect_parameters"))
         return 1;
   }
   return 0;
}
#define glMultiDrawElementsIndirectCount glMultiDrawElementsIndirectCountARB
#define glMultiDrawArraysIndirectCount glMultiDrawArraysIndirectCountARB
#endif

static int green(int x, int expected)
{
   GLubyte p[4] = {1, 1, 1, 1};
   glReadPixels(x, 32, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, p);
   return p[0] == 0 && p[1] == expected && p[2] == 0 && p[3] == 255;
}

int main(void)
{
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext a = EGL_NO_CONTEXT, b = EGL_NO_CONTEXT;
   EGLConfig cfg;
   EGLint n;
   int ok = 0;
#ifdef HOST_TEST
   const EGLint type = EGL_PBUFFER_BIT, minor = 5;
#else
   const EGLint type = EGL_WINDOW_BIT, minor = 6;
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
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, minor,
                           EGL_NONE};
   const EGLint mismatch[] = {EGL_CONTEXT_MAJOR_VERSION_KHR,
                              4,
                              EGL_CONTEXT_MINOR_VERSION_KHR,
                              minor,
                              EGL_CONTEXT_OPENGL_NO_ERROR_KHR,
                              EGL_TRUE,
                              EGL_NONE};
   report("begin");
   CHECK(eglInitialize(d, NULL, NULL) && eglBindAPI(EGL_OPENGL_API));
   CHECK(eglChooseConfig(d, config, &cfg, 1, &n) && n == 1);
#ifdef HOST_TEST
   const EGLint dims[] = {EGL_WIDTH, 64, EGL_HEIGHT, 64, EGL_NONE};
   s = eglCreatePbufferSurface(d, cfg, dims);
#else
   const EGLint request[] = {EGL_RENDER_BUFFER, EGL_SINGLE_BUFFER, EGL_NONE};
   s = eglCreateWindowSurface(d, cfg, 0, request);
#endif
   CHECK(s);
   EGLint buffer;
   CHECK(eglQuerySurface(d, s, EGL_RENDER_BUFFER, &buffer));
#ifdef HOST_TEST
   CHECK(buffer == EGL_BACK_BUFFER);
#else
   CHECK(buffer == EGL_SINGLE_BUFFER);
#endif
   a = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   CHECK(a);
   CHECK(eglQueryContext(d, a, EGL_RENDER_BUFFER, &buffer) && buffer == EGL_NONE);
   CHECK(!eglCreateContext(d, cfg, a, mismatch));
   CHECK(eglGetError() == EGL_BAD_MATCH);
   b = eglCreateContext(d, cfg, a, attrs);
   CHECK(b && eglMakeCurrent(d, s, s, a));
   CHECK(eglQueryContext(d, a, EGL_RENDER_BUFFER, &buffer) && buffer == EGL_BACK_BUFFER);
   GLint profile = 0;
   glGetIntegerv(GL_CONTEXT_PROFILE_MASK, &profile);
   CHECK(profile & GL_CONTEXT_CORE_PROFILE_BIT);
#ifdef HOST_TEST
   CHECK(has_indirect_count());
#endif
   const GLfloat xy[] = {-1, -1, 0, -1, -.5, 1, 0, -1, 1, -1, .5, 1};
   GLuint buffers[4], vao;
   glGenBuffers(4, buffers);
   glBindBuffer(GL_ARRAY_BUFFER, buffers[0]);
   glBufferData(GL_ARRAY_BUFFER, sizeof(xy), xy, GL_STATIC_DRAW);
   glFinish();
   CHECK(glGetError() == GL_NO_ERROR);
   CHECK(eglMakeCurrent(d, s, s, b));
   CHECK(eglQueryContext(d, a, EGL_RENDER_BUFFER, &buffer) && buffer == EGL_NONE);
   CHECK(eglQueryContext(d, b, EGL_RENDER_BUFFER, &buffer) && buffer == EGL_BACK_BUFFER);
   report("render buffer PASS requested, bound and unbound");
   CHECK(glIsBuffer(buffers[0]));
   report("sharing PASS no-error mismatch rejected, shared VBO visible");
   const char *vs = "#version 330 core\nlayout(location=0) in vec2 p; void "
                    "main(){gl_Position=vec4(p,0,1);}";
   const char *fs = "#version 330 core\nout vec4 c; void main(){c=vec4(0,1,0,1);}";
   GLuint program = glCreateProgram();
   for (int i = 0; i < 2; ++i) {
      GLuint shader = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
      glShaderSource(shader, 1, i ? &fs : &vs, NULL);
      glCompileShader(shader);
      GLint compiled;
      glGetShaderiv(shader, GL_COMPILE_STATUS, &compiled);
      CHECK(compiled);
      glAttachShader(program, shader);
      glDeleteShader(shader);
   }
   glLinkProgram(program);
   GLint linked;
   glGetProgramiv(program, GL_LINK_STATUS, &linked);
   CHECK(linked);
   glUseProgram(program);
   glGenVertexArrays(1, &vao);
   glBindVertexArray(vao);
   glBindBuffer(GL_ARRAY_BUFFER, buffers[0]);
   glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, NULL);
   glEnableVertexAttribArray(0);
   glViewport(0, 0, 64, 64);
   const GLuint indices[] = {0, 1, 2, 3, 4, 5};
   glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, buffers[1]);
   glBufferData(GL_ELEMENT_ARRAY_BUFFER, sizeof(indices), indices, GL_STATIC_DRAW);
   glBindBuffer(GL_DRAW_INDIRECT_BUFFER, buffers[2]);
   glBindBuffer(GL_PARAMETER_BUFFER, buffers[3]);
   glClearColor(0, 0, 0, 1);
   // Render and finish an FBO before the first use of a window back buffer.
   // A later window draw must still prepare its own display resources.
   GLuint fbo, color;
   glGenFramebuffers(1, &fbo);
   glGenRenderbuffers(1, &color);
   glBindRenderbuffer(GL_RENDERBUFFER, color);
   glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, 64, 64);
   glBindFramebuffer(GL_FRAMEBUFFER, fbo);
   glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, color);
   CHECK(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE);
   glClear(GL_COLOR_BUFFER_BIT);
   glDrawArrays(GL_TRIANGLES, 0, 6);
   glFinish();
   CHECK(green(16, 255) && green(48, 255) && glGetError() == GL_NO_ERROR);
   glBindFramebuffer(GL_FRAMEBUFFER, 0);
   glDeleteFramebuffers(1, &fbo);
   glDeleteRenderbuffers(1, &color);
   report("offscreen PASS completed FBO before drawing to the default framebuffer");

   // Exercise both timer paths across a real draw. Test ordering, availability
   // and pixel completion without imposing an absolute performance threshold.
   GLuint timers[3];
   GLuint64 values[3] = {0};
   glGenQueries(3, timers);
   glQueryCounter(timers[0], GL_TIMESTAMP);
   glBeginQuery(GL_TIME_ELAPSED, timers[1]);
   glClear(GL_COLOR_BUFFER_BIT);
   glDrawArrays(GL_TRIANGLES, 0, 6);
   glEndQuery(GL_TIME_ELAPSED);
   glQueryCounter(timers[2], GL_TIMESTAMP);
   for (int i = 0; i < 3; ++i) {
      GLint available = 0;
      glGetQueryObjectui64v(timers[i], GL_QUERY_RESULT, &values[i]);
      glGetQueryObjectiv(timers[i], GL_QUERY_RESULT_AVAILABLE, &available);
      CHECK(available && glGetError() == GL_NO_ERROR);
   }
   glDeleteQueries(3, timers);
   CHECK(values[2] >= values[0] && values[2] && values[1]);
   CHECK(green(16, 255) && green(48, 255) && glGetError() == GL_NO_ERROR);
   report("timers PASS timestamp ordering, elapsed and pixels");

   for (int indexed = 0; indexed <= 1; ++indexed) {
      // Two 32-byte slots at byte offset 8. End the buffer at the last command.
      const GLuint commands[] = {0, 0, 3, 1, 0, 0, 0, 0, 0, 0, 3, 1, 3, 0, 0};
      glBufferData(GL_DRAW_INDIRECT_BUFFER, sizeof(commands) - (indexed ? 0 : 4), commands,
                   GL_STATIC_DRAW);
      for (GLuint count = 0; count <= 3; count++) {
         const GLuint counts[] = {0, count};
         glBufferData(GL_PARAMETER_BUFFER, sizeof(counts), counts, GL_STATIC_DRAW);
         glClear(GL_COLOR_BUFFER_BIT);
         if (indexed)
            glMultiDrawElementsIndirectCount(GL_TRIANGLES, GL_UNSIGNED_INT, (void *)8, 4, 2,
                                             32);
         else
            glMultiDrawArraysIndirectCount(GL_TRIANGLES, (void *)8, 4, 2, 32);
         CHECK(green(16, count ? 255 : 0) && green(48, count >= 2 ? 255 : 0));
         CHECK(glGetError() == GL_NO_ERROR);
      }
      report(indexed ? "indexed stride=32 PASS counts=0,1,2,3"
                     : "arrays stride=32 PASS counts=0,1,2,3");
   }
#ifndef HOST_TEST
   CHECK(eglSwapInterval(d, 0));
   for (int i = 0; i < 600; i++) {
      glClear(GL_COLOR_BUFFER_BIT);
      glDrawArrays(GL_TRIANGLES, 0, 6);
      CHECK(eglSwapBuffers(d, s));
   }
   glFinish();
   CHECK(glGetError() == GL_NO_ERROR && eglSwapInterval(d, 1));
   glClear(GL_COLOR_BUFFER_BIT);
   glDrawArrays(GL_TRIANGLES, 0, 6);
   CHECK(green(16, 255) && green(48, 255) && eglSwapBuffers(d, s));
   report("swaps PASS interval0=600 interval1=1");
#endif
   EGLContext old = b;
   CHECK(eglDestroyContext(d, b));
   b = EGL_NO_CONTEXT;
   CHECK(eglGetCurrentContext() == old);
#ifndef HOST_TEST
   CHECK(!eglDestroyContext(d, old) && eglGetError() == EGL_BAD_CONTEXT);
#endif
   glClear(GL_COLOR_BUFFER_BIT);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   CHECK(green(16, 255) && green(48, 0));
   glDeleteVertexArrays(1, &vao);
   glDeleteProgram(program);
   glDeleteBuffers(4, buffers);
   CHECK(glGetError() == GL_NO_ERROR);
   CHECK(eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
   CHECK(eglGetCurrentContext() == EGL_NO_CONTEXT);
   CHECK(eglMakeCurrent(d, s, s, a));
   CHECK(!glIsBuffer(buffers[0]));
   report("deferred context deletion PASS drew before detach and rebound peer");
   ok = 1;
done:
   if (eglGetCurrentContext())
      ok &= eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   if (b)
      ok &= eglDestroyContext(d, b);
   if (a)
      ok &= eglDestroyContext(d, a);
   if (s)
      ok &= eglDestroySurface(d, s);
   ok &= eglTerminate(d);
   report(ok ? "cleanup=1 result=PASS" : "result=FAIL");
   return !ok;
}
