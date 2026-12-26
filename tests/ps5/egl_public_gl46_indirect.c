// SPDX-License-Identifier: GPL-3.0-or-later
// Exact-span indirect commands, CPU/GPU producers and a pixel per command.
#define _POSIX_C_SOURCE 200809L
#include <inttypes.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>

#ifdef HOST_TEST
#define VERT_VERSION "#version 450 core\n#extension GL_ARB_shader_draw_parameters : require\n" \
                     "#define gl_DrawID gl_DrawIDARB\n#define gl_BaseInstance gl_BaseInstanceARB\n" \
                     "#define gl_BaseVertex gl_BaseVertexARB\n"
#define glMultiDrawElementsIndirectCount glMultiDrawElementsIndirectCountARB
#define glMultiDrawArraysIndirectCount glMultiDrawArraysIndirectCountARB
#else
#define VERT_VERSION "#version 460 core\n"
extern int sceKernelDebugOutText(int, const char *);
#endif

enum { WIDTH = 128, HEIGHT = 64, MAX_N = WIDTH * HEIGHT, STRIDE = 8, SAMPLES = 100 };
enum { ELEMENTS, COMMANDS, PARAMETERS, OUTPUT, BUFFERS };
static GLuint buffers[BUFFERS], draw_program, generate_program, dispatch_program;
static GLuint expected[MAX_N * STRIDE + 2], actual[MAX_N * STRIDE + 2];
static GLubyte pixels[MAX_N][4];

static void report(const char *fmt, ...)
{
   char body[384], line[448];
   va_list args;
   va_start(args, fmt);
   vsnprintf(body, sizeof(body), fmt, args);
   va_end(args);
   snprintf(line, sizeof(line), "[ps5-indirect] %s\n", body);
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

static GLuint program(const char *source, const char *fragment)
{
   GLuint p = glCreateProgram();
   GLint success = 0;
   char reason[384] = {0};
   for (int i = 0; i < (fragment ? 2 : 1); ++i) {
      GLuint stage = glCreateShader(!fragment ? GL_COMPUTE_SHADER :
                                    i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
      glShaderSource(stage, 1, i ? &fragment : &source, NULL);
      glCompileShader(stage);
      glGetShaderiv(stage, GL_COMPILE_STATUS, &success);
      if (!success) {
         glGetShaderInfoLog(stage, sizeof(reason), NULL, reason);
         report("compile error %s", reason);
         glDeleteShader(stage);
         glDeleteProgram(p);
         return 0;
      }
      glAttachShader(p, stage);
      glDeleteShader(stage);
   }
   glLinkProgram(p);
   glGetProgramiv(p, GL_LINK_STATUS, &success);
   if (!success) {
      glGetProgramInfoLog(p, sizeof(reason), NULL, reason);
      report("link error %s", reason);
      glDeleteProgram(p);
      return 0;
   }
   return p;
}

static int setup(void)
{
   const char *vs = VERT_VERSION
      "layout(location=0) uniform int indexedDraw;\n"
      "layout(location=1) uniform int epoch;\n"
      "flat out int valid;\n"
      "void main(){\n"
      " int i=gl_DrawID, base=1+(i&3), v=gl_VertexID-base;\n"
      " valid=(gl_BaseInstance==i+17+epoch && gl_InstanceID==0 &&\n"
      "        (indexedDraw==0 || gl_BaseVertex==base)) ? 1 : 0;\n"
      " vec2 p=vec2(i&127,i>>7)+vec2(v==1?1.25:0.0,v==2?1.25:0.0);\n"
      " gl_Position=vec4(p/vec2(64,32)-1.0,0,1);\n"
      "}\n";
   const char *fs = "#version 450 core\n"
      "flat in int valid; out vec4 color;\n"
      "void main(){color=valid!=0 ? vec4(0,1,0,1) : vec4(1,0,0,1);}\n";
   // The parameter buffer has a draw count at byte 4 and XYZ at bytes 8..19.
   const char *cs = "#version 430 core\n"
      "layout(local_size_x=64) in;\n"
      "layout(std430,binding=0) writeonly buffer A { uint command[]; };\n"
      "layout(std430,binding=1) writeonly buffer B { uint args[]; };\n"
      "layout(location=0) uniform uvec4 control;\n"
      "void main(){\n"
      " uint i=gl_GlobalInvocationID.x, b=2u+i*8u, base=1u+(i&3u);\n"
      " if(i==0u){ args[1]=control.y; args[2]=gl_NumWorkGroups.x;\n"
      "             args[3]=1u; args[4]=1u; }\n"
      " if(i>=control.x) return;\n"
      " command[b]=(i&7u)==3u ? 0u : 3u;\n"
      " command[b+1u]=(i&7u)==5u ? 0u : 1u;\n"
      " command[b+2u]=control.z!=0u ? 1u : base;\n"
      " if(control.z!=0u) command[b+3u]=base;\n"
      " command[b+3u+control.z]=i+17u+control.w;\n"
      "}\n";
   const char *check = "#version 430 core\n"
      "layout(local_size_x=64) in;\n"
      "layout(std430,binding=0) writeonly buffer C { uint outputData[]; };\n"
      "void main(){ uint i=gl_GlobalInvocationID.x;\n"
      " outputData[i+1u]=i*19u+gl_NumWorkGroups.x; }\n";
   draw_program = program(vs, fs);
   generate_program = program(cs, NULL);
   dispatch_program = program(check, NULL);
   const GLuint indices[] = {1, 0, 1, 2};
   glGenBuffers(BUFFERS, buffers);
   glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, buffers[ELEMENTS]);
   glBufferData(GL_ELEMENT_ARRAY_BUFFER, sizeof(indices), indices, GL_STATIC_DRAW);
   glBindBuffer(GL_DRAW_INDIRECT_BUFFER, buffers[COMMANDS]);
   glBindBuffer(GL_PARAMETER_BUFFER, buffers[PARAMETERS]);
   glBindBuffer(GL_DISPATCH_INDIRECT_BUFFER, buffers[PARAMETERS]);
   glViewport(0, 0, WIDTH, HEIGHT);
   glClearColor(0, 0, 0, 1);
   return draw_program && generate_program && dispatch_program && !glGetError();
}

static size_t words(unsigned n, int indexed)
{
   // Two words before the first command, no padding after the last one.
   return 2 + (n - 1) * STRIDE + (indexed ? 5 : 4);
}

static void prepare(unsigned n, int indexed)
{
   memset(expected, 0, sizeof(expected));
   expected[0] = expected[1] = 0xabcd;
   for (unsigned i = 0; i + 1 < n; ++i)
      for (unsigned j = indexed ? 5 : 4; j < STRIDE; ++j)
         expected[2 + i * STRIDE + j] = 0x12345678;
   const GLuint initial[] = {0x5678, 0, 0, 1, 1, 0x9876};
   glBufferData(GL_DRAW_INDIRECT_BUFFER, words(n, indexed) * sizeof(GLuint), expected, GL_DYNAMIC_DRAW);
   glBufferData(GL_PARAMETER_BUFFER, sizeof(initial), initial, GL_DYNAMIC_DRAW);
   glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 0, buffers[COMMANDS]);
   glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 1, buffers[PARAMETERS]);
}

static void build(unsigned n, int indexed, unsigned epoch)
{
   for (unsigned i = 0; i < n; ++i) {
      GLuint *cmd = &expected[2 + i * STRIDE];
      unsigned base = 1 + i % 4;
      cmd[0] = i % 8 == 3 ? 0 : 3;
      cmd[1] = i % 8 == 5 ? 0 : 1;
      cmd[2] = indexed ? 1 : base;
      if (indexed)
         cmd[3] = base;
      cmd[3 + indexed] = i + 17 + epoch;
   }
}

static int verify(unsigned n, int indexed, const GLuint *args)
{
   size_t count = words(n, indexed);
   GLuint params[6] = {0};
   glGetBufferSubData(GL_DRAW_INDIRECT_BUFFER, 0, count * sizeof(GLuint), actual);
   glGetBufferSubData(GL_PARAMETER_BUFFER, 0, sizeof(params), params);
   if (glGetError() || memcmp(args, params, sizeof(params))) {
      report("parameter mismatch count=%u groups=%u,%u,%u", params[1], params[2], params[3], params[4]);
      return 0;
   }
   for (size_t i = 0; i < count; ++i)
      if (actual[i] != expected[i]) {
         report("command word=%zu got=%u expected=%u", i, actual[i], expected[i]);
         return 0;
      }
   glReadPixels(0, 0, WIDTH, HEIGHT, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
   for (unsigned i = 0; i < MAX_N; ++i) {
      const GLubyte *p = pixels[i];
      unsigned green = i < n && i < args[1] && i % 8 != 3 && i % 8 != 5 ? 255 : 0;
      if (p[0] || p[1] != green || p[2] || p[3] != 255) {
         report("pixel=%u got=%u,%u,%u,%u expected_green=%u", i, p[0], p[1], p[2], p[3], green);
         return 0;
      }
   }
   return glGetError() == GL_NO_ERROR;
}

// Run a second consumer on the same command buffer. Validate all invocations and both guards.
static int dispatch(unsigned n)
{
   unsigned groups = (n + 63) / 64, count = groups * 64;
   size_t bytes = (count + 2) * sizeof(GLuint);
   memset(actual, 0, bytes);
   actual[0] = actual[count + 1] = 0x5a5a;
   glBindBuffer(GL_SHADER_STORAGE_BUFFER, buffers[OUTPUT]);
   glBufferData(GL_SHADER_STORAGE_BUFFER, bytes, actual, GL_DYNAMIC_READ);
   glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 0, buffers[OUTPUT]);
   glUseProgram(dispatch_program);
   glDispatchComputeIndirect(8);
   glMemoryBarrier(GL_BUFFER_UPDATE_BARRIER_BIT);
   glGetBufferSubData(GL_SHADER_STORAGE_BUFFER, 0, bytes, actual);
   if (actual[0] != 0x5a5a || actual[count + 1] != 0x5a5a || glGetError())
      return 0;
   for (unsigned i = 0; i < count; ++i)
      if (actual[i + 1] != i * 19 + groups) {
         report("dispatch invocation=%u got=%u expected=%u", i, actual[i + 1], i * 19 + groups);
         return 0;
      }
   return 1;
}

struct sample {
   uint64_t producer, submit, finish, total;
};

static int frame(unsigned n, int indexed, int gpu, unsigned limit, unsigned epoch, struct sample *s)
{
   GLuint args[] = {0x5678, limit, (n + 63) / 64, 1, 1, 0x9876};
   glClear(GL_COLOR_BUFFER_BIT);
   glFinish();
   uint64_t t0 = now();
   if (gpu) {
      glUseProgram(generate_program);
      glUniform4ui(0, n, limit, indexed, epoch);
      glDispatchCompute(args[2], 1, 1);
      glMemoryBarrier(GL_COMMAND_BARRIER_BIT | GL_BUFFER_UPDATE_BARRIER_BIT);
   } else {
      build(n, indexed, epoch);
      glBufferSubData(GL_DRAW_INDIRECT_BUFFER, 0, words(n, indexed) * sizeof(GLuint), expected);
      glBufferSubData(GL_PARAMETER_BUFFER, 0, sizeof(args), args);
   }
   uint64_t t1 = now();
   glUseProgram(draw_program);
   glUniform1i(0, indexed);
   glUniform1i(1, epoch);
   if (indexed)
      glMultiDrawElementsIndirectCount(GL_TRIANGLES, GL_UNSIGNED_INT, (void *)8, 4, n, 32);
   else
      glMultiDrawArraysIndirectCount(GL_TRIANGLES, (void *)8, 4, n, 32);
   uint64_t t2 = now();
   glFinish();
   uint64_t t3 = now();
   if (!t0 || t1 < t0 || t2 < t1 || t3 < t2 || glGetError())
      return 0;
   *s = (struct sample){t1 - t0, t2 - t1, t3 - t2, t3 - t0};
   if (gpu)
      build(n, indexed, epoch);
   return verify(n, indexed, args);
}

static int group(unsigned n, int indexed, int gpu)
{
   // The full distribution is for the controls. Keep the largest stress cases bounded.
   unsigned samples = n <= 64 ? SAMPLES : n == 1024 ? 8 : 3;
   uint64_t producer = 0, submit = 0, finish = 0, total[SAMPLES];
   unsigned limits[] = {0, n / 2, n + 1};
   prepare(n, indexed);
   struct sample s;
   for (unsigned j = 0; j < 3; ++j)
      if (!frame(n, indexed, gpu, limits[j], j, &s)) {
         report("validation failed count=%u", limits[j]);
         return 0;
      }
   for (unsigned j = 0; j < samples; ++j) {
      if (!frame(n, indexed, gpu, n, j + 3, &s))
         return 0;
      producer += s.producer;
      submit += s.submit;
      finish += s.finish;
      total[j] = s.total;
   }
   if (!dispatch(n))
      return 0;
   qsort(total, samples, sizeof(*total), compare);
   report("n=%u indexed=%d gpu=%d span=%zu samples=%u producer_ns=%" PRIu64
          " submit_ns=%" PRIu64 " finish_ns=%" PRIu64 " p50_ns=%" PRIu64
          " p95_ns=%" PRIu64 " p99_ns=%" PRIu64 " max_ns=%" PRIu64,
          n, indexed, gpu, (words(n, indexed) - 2) * sizeof(GLuint), samples,
          producer / samples, submit / samples, finish / samples, total[(samples - 1) / 2],
          total[(samples * 95 - 1) / 100], total[(samples * 99 - 1) / 100], total[samples - 1]);
   return 1;
}

#ifdef HOST_TEST
static int has_extension(const char *name)
{
   GLint n = 0;
   glGetIntegerv(GL_NUM_EXTENSIONS, &n);
   for (int i = 0; i < n; ++i) {
      const char *extension = (const char *)glGetStringi(GL_EXTENSIONS, i);
      if (extension && strcmp(extension, name) == 0)
         return 1;
   }
   return 0;
}
#endif

int main(void)
{
#ifdef HOST_TEST
   const int minor = 5;
#else
   const int minor = 6;
#endif
   const EGLint config[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                            EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, minor,
                           EGL_NONE};
   const EGLint size[] = {EGL_WIDTH, WIDTH, EGL_HEIGHT, HEIGHT, EGL_NONE};
   const unsigned sizes[] = {2, 64, 1024, 8192};
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLConfig cfg;
   EGLint count;
   EGLSurface s = EGL_NO_SURFACE;
   EGLContext c = EGL_NO_CONTEXT;
   GLuint vao = 0;
   int ok = 0;
   report("begin");
   if (!eglInitialize(d, NULL, NULL) || !eglBindAPI(EGL_OPENGL_API) ||
       !eglChooseConfig(d, config, &cfg, 1, &count) || count != 1)
      goto done;
   s = eglCreatePbufferSurface(d, cfg, size);
   c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   if (!s || !c || !eglMakeCurrent(d, s, s, c))
      goto done;
#ifdef HOST_TEST
   if (!has_extension("GL_ARB_indirect_parameters") || !has_extension("GL_ARB_shader_draw_parameters"))
      goto done;
#endif
   glGenVertexArrays(1, &vao);
   glBindVertexArray(vao);
   if (!setup())
      goto done;
   for (unsigned i = 0; i < sizeof(sizes) / sizeof(*sizes); ++i)
      for (int indexed = 0; indexed <= 1; ++indexed)
         for (int gpu = 0; gpu <= 1; ++gpu)
            if (!group(sizes[i], indexed, gpu)) {
               report("group failed n=%u indexed=%d gpu=%d", sizes[i], indexed, gpu);
               goto done;
            }
   ok = 1;
done:
   if (!ok)
      report("failure egl=%x gl=%x", eglGetError(), eglGetCurrentContext() ? glGetError() : 0);
   if (c && eglGetCurrentContext() == c) {
      glUseProgram(0);
      glDeleteProgram(draw_program);
      glDeleteProgram(generate_program);
      glDeleteProgram(dispatch_program);
      glDeleteVertexArrays(1, &vao);
      glDeleteBuffers(BUFFERS, buffers);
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
