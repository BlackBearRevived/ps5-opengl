// SPDX-License-Identifier: GPL-3.0-or-later
// Fresh EGL contexts and an application-owned, empty directory for each cold/warm pair.
#define _POSIX_C_SOURCE 200809L
#define GL_GLEXT_PROTOTYPES 1
#include <dirent.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GL/glcorearb.h>

#define CHECK(expr) do { if (!(expr)) {                                                     \
   printf("[ps5-startup] FAIL line=%d %s egl=%x gl=%x\n", __LINE__, #expr, eglGetError(),     \
          eglGetCurrentContext() ? glGetError() : 0); goto done; } } while (0)

enum { Size = 256, Words = 4096, Frames = 32, Pairs = 3 };

static uint64_t now(void)
{
   struct timespec t;
   return clock_gettime(CLOCK_MONOTONIC, &t) ? 0 : (uint64_t)t.tv_sec * 1000000000u + t.tv_nsec;
}

static int scan(const char *dir, int cleanup, unsigned *files, uint64_t *bytes)
{
   DIR *d = opendir(dir);
   if (!d) {
      printf("[ps5-startup] FAIL opendir errno=%d cleanup=%d\n", errno, cleanup);
      return 0;
   }
   int ok = 1;
   *files = 0;
   *bytes = 0;
   for (;;) {
      errno = 0;
      struct dirent *e = readdir(d);
      if (!e) {
         if (errno) {
            printf("[ps5-startup] FAIL readdir errno=%d cleanup=%d\n", errno, cleanup);
            ok = 0;
         }
         break;
      }
      if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
      char path[512];
      struct stat st = {0};
      int n = snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
      if (n <= 0 || (size_t)n >= sizeof(path) || stat(path, &st) || !S_ISREG(st.st_mode) ||
          st.st_size <= 0 || st.st_size > 65536) {
         printf("[ps5-startup] FAIL stat errno=%d name=%.64s mode=%o size=%" PRId64 " cleanup=%d\n",
                errno, e->d_name, (unsigned)st.st_mode, (int64_t)st.st_size, cleanup);
         ok = 0;
         break;
      }
      if (cleanup && unlink(path)) {
         printf("[ps5-startup] FAIL unlink errno=%d\n", errno);
         ok = 0;
         break;
      }
      ++*files;
      *bytes += st.st_size;
   }
   if (closedir(d)) {
      printf("[ps5-startup] FAIL closedir errno=%d\n", errno);
      ok = 0;
   }
   return ok;
}

static GLuint build(GLenum stage, const char *source, const char *fs, int geometry)
{
   static const char gs[] = "#version 430 core\nlayout(triangles) in;"
      "layout(triangle_strip,max_vertices=3) out;void main(){"
      "for(int i=0;i<3;i++){gl_Position=gl_in[i].gl_Position;EmitVertex();}EndPrimitive();}";
   const GLenum types[] = {stage, GL_FRAGMENT_SHADER, GL_GEOMETRY_SHADER};
   const char *sources[] = {source, fs, gs};
   GLuint p = glCreateProgram();
   for (unsigned i = 0; i < (geometry ? 3u : fs ? 2u : 1u); ++i) {
      GLuint shader = glCreateShader(types[i]);
      glShaderSource(shader, 1, sources + i, NULL);
      glCompileShader(shader);
      glAttachShader(p, shader);
      glDeleteShader(shader);
   }
   glLinkProgram(p);
   GLint linked = 0;
   glGetProgramiv(p, GL_LINK_STATUS, &linked);
   if (!linked) {
      glDeleteProgram(p);
      return 0;
   }
   return p;
}

static int frame(GLuint cs, GLuint prog)
{
   glUseProgram(cs);
   glDispatchCompute(Words / 64, 1, 1);
   glMemoryBarrier(GL_SHADER_STORAGE_BARRIER_BIT | GL_BUFFER_UPDATE_BARRIER_BIT);
   glUseProgram(prog);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   glFinish();
   return glGetError() == GL_NO_ERROR;
}

static int verify(GLuint buffer)
{
   GLubyte pixel[4] = {0};
   GLuint words[Words];
   glReadPixels(Size / 2, Size / 2, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixel);
   glGetNamedBufferSubData(buffer, 0, sizeof words, words);
   GLenum error = glGetError();
   if (error || pixel[0] || pixel[1] != 255 || pixel[2] || pixel[3] != 255) {
      printf("[ps5-startup] FAIL readback gl=%x rgba=%u,%u,%u,%u\n",
             error, pixel[0], pixel[1], pixel[2], pixel[3]);
      return 0;
   }
   for (GLuint i = 0; i < Words; ++i)
      if (words[i] != (i * 13u + 42u)) {
         printf("[ps5-startup] FAIL word=%u actual=%u expected=%u\n", i, words[i], i * 13u + 42u);
         return 0;
      }
   return 1;
}

static int run(unsigned pair, unsigned warm, const char *dir, unsigned *files, uint64_t *bytes)
{
   static const char vs[] = "#version 430 core\n"
      "const vec2 v[3]=vec2[](vec2(-1,-1),vec2(3,-1),vec2(-1,3));"
      "void main(){gl_Position=vec4(v[gl_VertexID],0,1);}";
   static const char fs[] = "#version 430 core\n"
      "layout(std430,binding=0) readonly buffer Data{uint x[];};out vec4 color;"
      "void main(){color=x[27]==393u?vec4(0,1,0,1):vec4(1,0,0,1);}";
   static const char compute[] = "#version 430 core\nlayout(local_size_x=64) in;"
      "layout(std430,binding=0) buffer Data{uint x[];};"
      "void main(){uint i=gl_GlobalInvocationID.x;x[i]=i*13u+42u;}";
   const EGLint config[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                            EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 5,
                           EGL_NONE};
   const EGLint size[] = {EGL_WIDTH, Size, EGL_HEIGHT, Size, EGL_NONE};
   uint64_t start = now();
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext c = EGL_NO_CONTEXT;
   EGLConfig cfg;
   EGLint count;
   int ok = 0;
   GLuint cs = 0, draw = 0, geom = 0, vao = 0, buf = 0;
   CHECK(start && eglInitialize(d, NULL, NULL) && eglBindAPI(EGL_OPENGL_API));
   CHECK(eglChooseConfig(d, config, &cfg, 1, &count) && count == 1);
   s = eglCreatePbufferSurface(d, cfg, size);
   c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   CHECK(s && c && eglMakeCurrent(d, s, s, c));
   glGenVertexArrays(1, &vao);
   glBindVertexArray(vao);
   glCreateBuffers(1, &buf);
   glNamedBufferData(buf, Words * sizeof(GLuint), NULL, GL_DYNAMIC_COPY);
   glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 0, buf);
   glViewport(0, 0, Size, Size);
   uint64_t setup = now();
   cs = build(GL_COMPUTE_SHADER, compute, NULL, 0);
   draw = build(GL_VERTEX_SHADER, vs, fs, 0);
   uint64_t link = now();
   CHECK(cs && draw && frame(cs, draw));
   uint64_t first = now();
   CHECK(verify(buf));
   uint64_t begin = now(), peak = 0;
   for (unsigned i = 0; i < Frames; ++i) {
      uint64_t t = now();
      CHECK(frame(cs, draw));
      uint64_t dt = now() - t;
      if (dt > peak) peak = dt;
   }
   uint64_t elapsed = now() - begin;
   CHECK(verify(buf));
   // Keep the linked-stage control outside both first-frame and steady-state timings.
   geom = build(GL_VERTEX_SHADER, vs, fs, 1);
   CHECK(geom);
   for (int i = 0; i < 8; ++i) CHECK(frame(cs, geom));
   CHECK(verify(buf));
   CHECK(scan(dir, 0, files, bytes));
#ifndef HOST_TEST
   CHECK(*files && *bytes);
#endif
   printf("[ps5-startup] pair=%u warm=%u setup_ns=%" PRIu64 " link_ns=%" PRIu64
          " draw_ns=%" PRIu64 " first_ns=%" PRIu64 " frames=%u steady_ns=%" PRIu64
          " peak_ns=%" PRIu64 " files=%u bytes=%" PRIu64 " pixels=3 words=%u\n",
          pair, warm, setup - start, link - setup, first - link, first - start, Frames,
          elapsed, peak, *files, *bytes, 3u * Words);
   ok = 1;
done:
   if (c && eglGetCurrentContext() == c) {
      glUseProgram(0);
      if (cs) glDeleteProgram(cs);
      if (draw) glDeleteProgram(draw);
      if (geom) glDeleteProgram(geom);
      glDeleteBuffers(1, &buf);
      glDeleteVertexArrays(1, &vao);
      glFinish();
      ok &= !glGetError();
      ok &= eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
   }
   if (c) ok &= eglDestroyContext(d, c);
   if (s) ok &= eglDestroySurface(d, s);
   ok &= eglTerminate(d);
   return ok;
}

int main(void)
{
   int ok = 1;
   for (unsigned i = 0; i < Pairs && ok; ++i) {
#ifdef HOST_TEST
      const char *root = "/tmp";
#else
      const char *root = "/download0";
#endif
      char dir[96];
      int n = snprintf(dir, sizeof(dir), "%s/gl-startup-%" PRIu64 "-%u", root, now(), i);
      if (n <= 0 || (size_t)n >= sizeof(dir) || mkdir(dir, 0700)) {
         perror("[ps5-startup] creating cache directory");
         ok = 0;
         break;
      }
      unsigned cold_files = 0, files = 0;
      uint64_t cold_bytes = 0, bytes = 0;
      ok = !setenv("PS5_SHADER_CACHE_DIR", dir, 1) &&
           run(i, 0, dir, &cold_files, &cold_bytes) && run(i, 1, dir, &files, &bytes) &&
           files == cold_files && bytes == cold_bytes;
      if (!scan(dir, 1, &files, &bytes)) {
         ok = 0;
      } else if (rmdir(dir)) {
         printf("[ps5-startup] FAIL rmdir errno=%d\n", errno);
         ok = 0;
      }
   }
   printf("[ps5-startup] result=%s\n", ok ? "PASS" : "FAIL");
   return !ok;
}
