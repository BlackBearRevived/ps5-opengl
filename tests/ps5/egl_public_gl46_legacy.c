// SPDX-License-Identifier: GPL-3.0-or-later
// Exercise the Compatibility pipeline independently of the Core link inventory.
#define GL_GLEXT_PROTOTYPES 1
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GL/gl.h>
#include <GL/glext.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { printf("[legacy] fail line=%d %s gl=%x egl=%x\n", \
   __LINE__, #x, glGetError(), eglGetError()); goto cleanup; } } while (0)

static int pixel(int r, int g, int b)
{
   GLubyte p[4] = {0}, expected[] = {r,g,b,255};
   glReadPixels(32, 32, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, p);
   printf("[legacy] pixel=%u,%u,%u,%u\n", p[0], p[1], p[2], p[3]);
   return glGetError() == GL_NO_ERROR && !memcmp(p, expected, sizeof p);
}

int main(void)
{
   const EGLint config[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE,
                            EGL_OPENGL_BIT, EGL_ALPHA_SIZE, 8, EGL_NONE};
   const EGLint size[] = {EGL_WIDTH, 64, EGL_HEIGHT, 64, EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 6,
      EGL_CONTEXT_OPENGL_PROFILE_MASK_KHR, EGL_CONTEXT_OPENGL_COMPATIBILITY_PROFILE_BIT_KHR, EGL_NONE};
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext c = EGL_NO_CONTEXT;
   EGLConfig cfg;
   EGLint n;
   GLint mask = 0, linked = 0;
   int ok = 0;
   GLuint list = 0, program = 0, texture = 0;
   const GLfloat xy[] = {-1,-1, 3,-1, -1,3};
   const GLfloat green[] = {0,1,0,1}, white[] = {1,1,1,1};
   const GLubyte cyan[] = {0,255,255,255};
   const char *src[] = {
      "#version 120\nvarying vec4 tint; void main(){gl_Position=gl_Vertex;tint=gl_Color;}",
      "#version 120\nvarying vec4 tint; void main(){gl_FragColor=tint;}"
   };
   if (!eglInitialize(d, NULL, NULL)) return 1;
   CHECK(eglBindAPI(EGL_OPENGL_API) && eglChooseConfig(d, config, &cfg, 1, &n) && n == 1);
   s = eglCreatePbufferSurface(d, cfg, size);
   CHECK(s);
   c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   CHECK(c && eglMakeCurrent(d, s, s, c));
   glGetIntegerv(GL_CONTEXT_PROFILE_MASK, &mask);
   CHECK(mask & GL_CONTEXT_COMPATIBILITY_PROFILE_BIT);
   glViewport(0, 0, 64, 64);
   glClearColor(0, 0, 0, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   glEnableClientState(GL_VERTEX_ARRAY);
   glVertexPointer(2, GL_FLOAT, 0, xy);
   glColor4f(1, 0, 0, 1);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   glDisableClientState(GL_VERTEX_ARRAY);
   CHECK(pixel(255, 0, 0));

   list = glGenLists(1);
   CHECK(list);
   glNewList(list, GL_COMPILE);
   glBegin(GL_TRIANGLES);
   for (int i = 0; i < 3; ++i) glVertex2fv(xy + 2*i);
   glEnd();
   glEndList();
   glColor4f(0, 0, 1, 1);
   glCallList(list);
   CHECK(pixel(0, 0, 255));

   glLightModelfv(GL_LIGHT_MODEL_AMBIENT, white);
   glMaterialfv(GL_FRONT_AND_BACK, GL_AMBIENT, green);
   glEnable(GL_LIGHTING);
   glCallList(list);
   CHECK(pixel(0, 255, 0));
   glDisable(GL_LIGHTING);

   glGenTextures(1, &texture);
   glBindTexture(GL_TEXTURE_2D, texture);
   glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
   glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, cyan);
   glEnable(GL_TEXTURE_2D);
   glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_COMBINE);
   glTexEnvi(GL_TEXTURE_ENV, GL_COMBINE_RGB, GL_MODULATE);
   glTexEnvi(GL_TEXTURE_ENV, GL_SOURCE1_RGB, GL_PRIMARY_COLOR);
   glColor4f(1, 0, 1, 1);
   glCallList(list);
   CHECK(pixel(0, 0, 255));
   glDisable(GL_TEXTURE_2D);

   program = glCreateProgram();
   for (int i = 0; i < 2; ++i) {
      GLuint sh = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
      glShaderSource(sh, 1, src + i, NULL);
      glCompileShader(sh);
      glAttachShader(program, sh);
      glDeleteShader(sh);
   }
   glLinkProgram(program);
   glGetProgramiv(program, GL_LINK_STATUS, &linked);
   CHECK(linked);
   glUseProgram(program);
   glColor4f(1, 1, 0, 1);
   glCallList(list);
   CHECK(pixel(255, 255, 0));
   ok = 1;
cleanup:
   if (c && eglGetCurrentContext() == c) {
      glUseProgram(0);
      if (program) glDeleteProgram(program);
      if (texture) glDeleteTextures(1, &texture);
      if (list) glDeleteLists(list, 1);
      ok &= glGetError() == GL_NO_ERROR;
      ok &= eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   }
   if (c) ok &= eglDestroyContext(d, c);
   if (s) ok &= eglDestroySurface(d, s);
   ok &= eglTerminate(d);
   printf("[legacy] result=%s\n", ok ? "PASS" : "FAIL");
   return !ok;
}
