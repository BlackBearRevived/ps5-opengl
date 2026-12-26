// SPDX-License-Identifier: GPL-3.0-or-later
// Public EGL lifetime and sharing checks, plus a native profile inventory.
#define _POSIX_C_SOURCE 200809L
#include <inttypes.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/gl.h>
#include <GL/glext.h>

extern int sceKernelDebugOutText(int, const char *);

static void report(const char *fmt, ...)
{
   char body[448], line[512];
   va_list args;
   va_start(args, fmt);
   vsnprintf(body, sizeof(body), fmt, args);
   va_end(args);
   snprintf(line, sizeof(line), "[ps5-contract] %s\n", body);
   fputs(line, stdout);
   sceKernelDebugOutText(0, line);
}

#define CHECK(expr)                                                                              \
   do {                                                                                          \
      if (!(expr)) {                                                                             \
         report("FAIL line=%d %s egl=%x gl=%x", __LINE__, #expr, eglGetError(),                  \
                eglGetCurrentContext() ? glGetError() : 0);                                      \
         return 0;                                                                               \
      }                                                                                          \
   } while (0)

static const EGLint core[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 6,
                              EGL_NONE};
static const EGLint dims[] = {EGL_WIDTH, 64, EGL_HEIGHT, 64, EGL_NONE};

static int configs(EGLDisplay d, EGLConfig *selected)
{
   EGLConfig choice[4];
   EGLint n, value;
   EGLint filters[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT,
                       EGL_COLOR_BUFFER_TYPE, EGL_RGB_BUFFER, EGL_LEVEL, 0, EGL_NONE};
   CHECK(eglChooseConfig(d, NULL, NULL, 0, &n) && n == 0);
   CHECK(eglChooseConfig(d, filters, choice, 4, &n) && n == 2);
   CHECK(eglGetConfigAttrib(d, choice[0], EGL_CONFIG_ID, &value) && value == 2);
   CHECK(eglGetConfigAttrib(d, choice[1], EGL_CONFIG_ID, &value) && value == 1);
   *selected = choice[0];
   filters[5] = EGL_LUMINANCE_BUFFER;
   CHECK(eglChooseConfig(d, filters, NULL, 0, &n) && n == 0);
   filters[5] = EGL_RGB_BUFFER;
   for (int i = -1; i <= 1; i += 2) {
      filters[7] = i;
      CHECK(eglChooseConfig(d, filters, NULL, 0, &n) && n == 0);
   }
   const EGLint id[] = {EGL_CONFIG_ID, 1, EGL_LEVEL, 3, EGL_CONFIG_ID, 2, EGL_NONE};
   CHECK(eglChooseConfig(d, id, choice, 4, &n) && n == 1 && choice[0] == *selected);
   const EGLint duplicate[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_ES_BIT, EGL_SURFACE_TYPE,
                               EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_NONE};
   CHECK(eglChooseConfig(d, duplicate, NULL, 0, &n) && n == 2);
   const EGLint bad[] = {0x7777, 0, EGL_NONE};
   CHECK(!eglChooseConfig(d, bad, choice, 4, &n) && eglGetError() == EGL_BAD_ATTRIBUTE);
   EGLint maxw;
   CHECK(eglGetConfigAttrib(d, *selected, EGL_MAX_PBUFFER_WIDTH, &maxw) && maxw > 0);
   EGLint wide[] = {EGL_WIDTH, maxw + 1, EGL_HEIGHT, 8, EGL_LARGEST_PBUFFER, EGL_FALSE, EGL_NONE};
   CHECK(!eglCreatePbufferSurface(d, *selected, wide) && eglGetError() == EGL_BAD_ALLOC);
   wide[5] = EGL_TRUE;
   EGLSurface s = eglCreatePbufferSurface(d, *selected, wide);
   CHECK(s && eglQuerySurface(d, s, EGL_WIDTH, &value) && value == maxw);
   CHECK(eglQuerySurface(d, s, EGL_HEIGHT, &value) && value == 8);
   CHECK(eglQuerySurface(d, s, EGL_LARGEST_PBUFFER, &value) && value == EGL_TRUE);
   CHECK(eglDestroySurface(d, s));
   report("configs=PASS largest=%dx8 order=2,1", maxw);
   return 1;
}

static int inventory(const char *name, int mask)
{
   static const struct { GLenum id; const char *name; } limits[] = {
#define LIMIT(x) {x, #x}
      LIMIT(GL_MAX_TEXTURE_SIZE), LIMIT(GL_MAX_3D_TEXTURE_SIZE),
      LIMIT(GL_MAX_CUBE_MAP_TEXTURE_SIZE), LIMIT(GL_MAX_ARRAY_TEXTURE_LAYERS),
      LIMIT(GL_MAX_TEXTURE_BUFFER_SIZE), LIMIT(GL_MAX_COMBINED_TEXTURE_IMAGE_UNITS),
      LIMIT(GL_MAX_TEXTURE_IMAGE_UNITS), LIMIT(GL_MAX_DRAW_BUFFERS),
      LIMIT(GL_MAX_COLOR_ATTACHMENTS), LIMIT(GL_MAX_FRAMEBUFFER_WIDTH),
      LIMIT(GL_MAX_FRAMEBUFFER_HEIGHT), LIMIT(GL_MAX_FRAMEBUFFER_LAYERS),
      LIMIT(GL_MAX_FRAMEBUFFER_SAMPLES), LIMIT(GL_MAX_SAMPLES),
      LIMIT(GL_MAX_COLOR_TEXTURE_SAMPLES), LIMIT(GL_MAX_DEPTH_TEXTURE_SAMPLES),
      LIMIT(GL_MAX_INTEGER_SAMPLES), LIMIT(GL_MAX_UNIFORM_BLOCK_SIZE),
      LIMIT(GL_MAX_UNIFORM_BUFFER_BINDINGS), LIMIT(GL_UNIFORM_BUFFER_OFFSET_ALIGNMENT),
      LIMIT(GL_MAX_SHADER_STORAGE_BLOCK_SIZE), LIMIT(GL_SHADER_STORAGE_BUFFER_OFFSET_ALIGNMENT),
      LIMIT(GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS), LIMIT(GL_MAX_COMBINED_SHADER_STORAGE_BLOCKS),
      LIMIT(GL_MAX_COMPUTE_SHARED_MEMORY_SIZE), LIMIT(GL_MAX_COMPUTE_WORK_GROUP_INVOCATIONS),
      LIMIT(GL_MAX_COMPUTE_SHADER_STORAGE_BLOCKS), LIMIT(GL_MAX_IMAGE_UNITS),
      LIMIT(GL_MAX_VERTEX_ATTRIBS), LIMIT(GL_MAX_VIEWPORTS),
      LIMIT(GL_MAX_GEOMETRY_OUTPUT_VERTICES), LIMIT(GL_MAX_GEOMETRY_TOTAL_OUTPUT_COMPONENTS),
      LIMIT(GL_MAX_PATCH_VERTICES), LIMIT(GL_MAX_TESS_GEN_LEVEL),
      LIMIT(GL_MAX_TESS_EVALUATION_OUTPUT_COMPONENTS),
      LIMIT(GL_MAX_TRANSFORM_FEEDBACK_INTERLEAVED_COMPONENTS),
      LIMIT(GL_MAX_TRANSFORM_FEEDBACK_BUFFERS), LIMIT(GL_MAX_CLIP_DISTANCES),
      LIMIT(GL_MAX_CULL_DISTANCES), LIMIT(GL_MAX_COMBINED_CLIP_AND_CULL_DISTANCES)
#undef LIMIT
   };
   GLint major, minor, profile, count;
   glGetIntegerv(GL_MAJOR_VERSION, &major);
   glGetIntegerv(GL_MINOR_VERSION, &minor);
   glGetIntegerv(GL_CONTEXT_PROFILE_MASK, &profile);
   glGetIntegerv(GL_NUM_EXTENSIONS, &count);
   CHECK(major == 4 && minor == 6 && mask == profile && count > 0);
   printf("[ps5-profile] %s version %s\n", name, glGetString(GL_VERSION));
   printf("[ps5-profile] %s shading %s\n", name, glGetString(GL_SHADING_LANGUAGE_VERSION));
   printf("[ps5-profile] %s renderer %s\n", name, glGetString(GL_RENDERER));
   printf("[ps5-profile] %s count %d\n", name, count);
   for (int i = 0; i < count; ++i) {
      const GLubyte *ext = glGetStringi(GL_EXTENSIONS, i);
      CHECK(ext && !strncmp((const char *)ext, "GL_", 3));
      printf("[ps5-profile] %s extension %s\n", name, ext);
   }
   for (unsigned i = 0; i < sizeof(limits) / sizeof(limits[0]); ++i) {
      GLint64 value = -1;
      glGetInteger64v(limits[i].id, &value);
      CHECK(glGetError() == GL_NO_ERROR && value >= 0);
      printf("[ps5-profile] %s limit %s %" PRId64 "\n", name, limits[i].name, (int64_t)value);
   }
   for (int i = 0; i < 3; ++i) {
      GLint groups = 0, size = 0;
      glGetIntegeri_v(GL_MAX_COMPUTE_WORK_GROUP_COUNT, i, &groups);
      glGetIntegeri_v(GL_MAX_COMPUTE_WORK_GROUP_SIZE, i, &size);
      CHECK(glGetError() == GL_NO_ERROR && groups > 0 && size > 0);
      printf("[ps5-profile] %s limit GL_MAX_COMPUTE_WORK_GROUP_COUNT[%d] %d\n", name, i, groups);
      printf("[ps5-profile] %s limit GL_MAX_COMPUTE_WORK_GROUP_SIZE[%d] %d\n", name, i, size);
   }
   report("profile=%s version=%d.%d mask=%d extensions=%d", name, major, minor, profile, count);
   return 1;
}

static int pixel(int red, int green, int blue)
{
   GLubyte rgba[4] = {0};
   glReadPixels(32, 32, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
   if (glGetError() || rgba[0] != red || rgba[1] != green || rgba[2] != blue || rgba[3] != 255) {
      report("pixel=%u,%u,%u,%u expected=%d,%d,%d,255", rgba[0], rgba[1], rgba[2], rgba[3],
             red, green, blue);
      return 0;
   }
   return 1;
}

static int check_profiles(EGLDisplay d, EGLConfig cfg)
{
   EGLSurface s = eglCreatePbufferSurface(d, cfg, dims);
   CHECK(s);
   EGLint request[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 6,
                       EGL_CONTEXT_OPENGL_PROFILE_MASK_KHR, 0, EGL_NONE};
   for (int i = 0; i < 2; ++i) {
      request[5] = i ? EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT_KHR |
                          EGL_CONTEXT_OPENGL_COMPATIBILITY_PROFILE_BIT_KHR : 0;
      CHECK(!eglCreateContext(d, cfg, EGL_NO_CONTEXT, request));
      CHECK(eglGetError() == EGL_BAD_MATCH);
   }
   request[1] = 3;
   request[3] = 1;
   // A pre-3.2 request ignores the profile bits, including a combined mask.
   EGLContext old = eglCreateContext(d, cfg, EGL_NO_CONTEXT, request);
   CHECK(old && eglMakeCurrent(d, s, s, old));
   GLint mask = 0;
   glGetIntegerv(GL_CONTEXT_PROFILE_MASK, &mask);
   CHECK(mask == GL_CONTEXT_COMPATIBILITY_PROFILE_BIT && !glGetError());
   CHECK(eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
   CHECK(eglDestroyContext(d, old));
   request[1] = 4;
   request[3] = 6;
   request[5] = EGL_CONTEXT_OPENGL_COMPATIBILITY_PROFILE_BIT_KHR;
   EGLContext compat = eglCreateContext(d, cfg, EGL_NO_CONTEXT, request);
   CHECK(compat && eglMakeCurrent(d, s, s, compat));
   CHECK(inventory("compatibility", GL_CONTEXT_COMPATIBILITY_PROFILE_BIT));

   // Exercise compatibility-only entry points separately from the Core link audit.
   glViewport(0, 0, 64, 64);
   glClearColor(0, 0, 0, 1);
   const GLfloat triangle[] = {-1,-1, 3,-1, -1,3};
   glClear(GL_COLOR_BUFFER_BIT);
   glEnableClientState(GL_VERTEX_ARRAY);
   glVertexPointer(2, GL_FLOAT, 0, triangle);
   glColor4f(1, 0, 0, 1);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   glDisableClientState(GL_VERTEX_ARRAY);
   CHECK(pixel(255, 0, 0));
   GLuint list = glGenLists(1);
   CHECK(list);
   glNewList(list, GL_COMPILE);
   glColor4f(0, 0, 1, 1);
   glBegin(GL_TRIANGLES);
   glVertex2f(-1, -1);
   glVertex2f(3, -1);
   glVertex2f(-1, 3);
   glEnd();
   glEndList();
   glCallList(list);
   CHECK(pixel(0, 0, 255));
   glDeleteLists(list, 1);
   CHECK(!glGetError());
   CHECK(eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
   CHECK(eglDestroyContext(d, compat) && eglDestroySurface(d, s));
   report("compatibility=PASS client_arrays=1 display_list=1 immediate=1");
   return 1;
}

static int sharing(EGLDisplay d, EGLConfig cfg)
{
   EGLContext a = eglCreateContext(d, cfg, EGL_NO_CONTEXT, core);
   CHECK(a);
   for (int i = 0; i < 2; ++i) {
      const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 6,
                              i ? EGL_CONTEXT_OPENGL_NO_ERROR_KHR :
                                  EGL_CONTEXT_OPENGL_RESET_NOTIFICATION_STRATEGY_KHR,
                              i ? EGL_TRUE : EGL_LOSE_CONTEXT_ON_RESET_KHR, EGL_NONE};
      CHECK(!eglCreateContext(d, cfg, a, attrs) && eglGetError() == EGL_BAD_MATCH);
      EGLContext peer = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
      CHECK(peer);
      CHECK(!eglCreateContext(d, cfg, peer, core) && eglGetError() == EGL_BAD_MATCH);
      CHECK(eglDestroyContext(d, peer));
   }
   EGLSurface s = eglCreatePbufferSurface(d, cfg, dims);
   EGLContext b = eglCreateContext(d, cfg, a, core);
   CHECK(s && b && eglMakeCurrent(d, s, s, a));
   CHECK(inventory("core", GL_CONTEXT_CORE_PROFILE_BIT));
   const char *vs = "#version 460 core\n"
                    "const vec2 v[3]=vec2[](vec2(-1,-1),vec2(3,-1),vec2(-1,3));"
                    "void main(){gl_Position=vec4(v[gl_VertexID],0,1);}";
   const char *fs = "#version 460 core\n"
                    "uniform sampler2D tex; out vec4 color;"
                    "void main(){color=texelFetch(tex,ivec2(0),0);}";
   GLuint p = glCreateProgram(), tex = 0;
   for (int i = 0; i < 2; ++i) {
      GLuint sh = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
      glShaderSource(sh, 1, i ? &fs : &vs, NULL);
      glCompileShader(sh);
      glAttachShader(p, sh);
      glDeleteShader(sh);
   }
   glLinkProgram(p);
   GLint linked = 0;
   glGetProgramiv(p, GL_LINK_STATUS, &linked);
   CHECK(linked);
   const GLubyte rgba[] = {12, 145, 209, 255};
   glGenTextures(1, &tex);
   glBindTexture(GL_TEXTURE_2D, tex);
   glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
   glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
   glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
   glFinish();
   CHECK(glGetError() == GL_NO_ERROR && eglMakeCurrent(d, s, s, b));
   CHECK(glIsProgram(p) && glIsTexture(tex));
   CHECK(eglDestroyContext(d, a));
   GLuint vao;
   glGenVertexArrays(1, &vao);
   glBindVertexArray(vao);
   glBindTexture(GL_TEXTURE_2D, tex);
   glViewport(0, 0, 64, 64);
   glUseProgram(p);
   glClearColor(0, 0, 0, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   glDrawArrays(GL_TRIANGLES, 0, 3);
   CHECK(eglWaitClient() && pixel(12, 145, 209));
   glUseProgram(0);
   glDeleteProgram(p);
   glDeleteTextures(1, &tex);
   glDeleteVertexArrays(1, &vao);
   CHECK(glGetError() == GL_NO_ERROR);
   CHECK(eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
   CHECK(eglDestroyContext(d, b) && eglDestroySurface(d, s));
   report("sharing=PASS no_error=both reset=both texture_program_pixel=1");
   return 1;
}

struct task {
   EGLDisplay display;
   EGLSurface draw, read;
   EGLContext context;
   int ok;
};

static int foreign(struct task *t)
{
   EGLint value;
   EGLDisplay d = t->display;
   CHECK(eglBindAPI(EGL_OPENGL_API));
   CHECK(!eglMakeCurrent(d, t->draw, t->read, t->context));
   CHECK(eglGetError() == EGL_BAD_ACCESS);
   CHECK(eglQueryContext(d, t->context, EGL_RENDER_BUFFER, &value) && value == EGL_BACK_BUFFER);
   CHECK(eglDestroyContext(d, t->context));
   CHECK(eglDestroySurface(d, t->draw));
   CHECK(eglDestroySurface(d, t->read));
   CHECK(!eglQueryContext(d, t->context, EGL_RENDER_BUFFER, &value) && eglGetError() == EGL_BAD_CONTEXT);
   CHECK(!eglQuerySurface(d, t->read, EGL_WIDTH, &value) && eglGetError() == EGL_BAD_SURFACE);
   CHECK(eglTerminate(d) && eglInitialize(d, NULL, NULL));
   CHECK(eglReleaseThread());
   return 1;
}

static void *worker(void *data)
{
   struct task *t = data;
   t->ok = foreign(t);
   return NULL;
}

static int lifetime(EGLDisplay d, int threaded)
{
   const EGLint id[] = {EGL_CONFIG_ID, 2, EGL_NONE};
   EGLConfig cfg;
   EGLint n;
   CHECK(eglChooseConfig(d, id, &cfg, 1, &n) && n == 1);
   CHECK(eglBindAPI(EGL_OPENGL_API));
   struct task t = {.display = d};
   t.draw = eglCreatePbufferSurface(d, cfg, dims);
   t.read = eglCreatePbufferSurface(d, cfg, dims);
   t.context = eglCreateContext(d, cfg, EGL_NO_CONTEXT, core);
   CHECK(t.draw && t.read && t.context);
   CHECK(eglMakeCurrent(d, t.read, t.read, t.context));
   glClearColor(0, 0, 1, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   CHECK(eglWaitClient() && pixel(0, 0, 255));
   CHECK(eglMakeCurrent(d, t.draw, t.read, t.context));
   glClearColor(1, 0, 0, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   CHECK(eglWaitClient() && pixel(0, 0, 255));
   CHECK(!eglMakeCurrent(d, t.draw, EGL_NO_SURFACE, t.context) && eglGetError() == EGL_BAD_MATCH);
   CHECK(eglGetCurrentContext() == t.context && eglGetCurrentSurface(EGL_DRAW) == t.draw &&
         eglGetCurrentSurface(EGL_READ) == t.read);
   pthread_attr_t attr;
   pthread_t thread;
   CHECK(pthread_attr_init(&attr) == 0);
   int created = pthread_attr_setstacksize(&attr, 8u * 1024u * 1024u) == 0 &&
                 pthread_create(&thread, &attr, worker, &t) == 0;
   pthread_attr_destroy(&attr);
   CHECK(created && pthread_join(thread, NULL) == 0 && t.ok);
   CHECK(eglGetCurrentContext() == t.context && eglGetCurrentSurface(EGL_DRAW) == t.draw &&
         eglGetCurrentSurface(EGL_READ) == t.read);
   glClearColor(0, 1, 0, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   CHECK(eglWaitClient() && pixel(0, 0, 255));
   CHECK(eglReleaseThread());
   CHECK(eglGetCurrentContext() == EGL_NO_CONTEXT && eglGetCurrentSurface(EGL_DRAW) == EGL_NO_SURFACE &&
         eglGetCurrentSurface(EGL_READ) == EGL_NO_SURFACE && eglQueryAPI() == EGL_OPENGL_ES_API);
   CHECK(eglBindAPI(EGL_OPENGL_API));
   CHECK(eglChooseConfig(d, id, &cfg, 1, &n) && n == 1);
   EGLContext next = eglCreateContext(d, cfg, EGL_NO_CONTEXT, core);
   EGLSurface surface = eglCreatePbufferSurface(d, cfg, dims);
   CHECK(next && surface && eglMakeCurrent(d, surface, surface, next));
   glClearColor(0, 1, 0, 1);
   glClear(GL_COLOR_BUFFER_BIT);
   CHECK(pixel(0, 255, 0));
   CHECK(eglDestroySurface(d, surface) && eglDestroyContext(d, next) && eglReleaseThread());
   CHECK(eglTerminate(d) && eglTerminate(d));
   report("lifetime=PASS glthread_request=%d separate_read_draw=1 reinitialize=1", threaded);
   return 1;
}

int main(void)
{
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   EGLConfig cfg;
   report("begin");
   // The screen samples the thread-safe mapping opt-in at initialization.
   int ok = setenv("PS5_GLTHREAD", "0", 1) == 0 &&
            eglInitialize(d, NULL, NULL) && eglBindAPI(EGL_OPENGL_API) &&
            configs(d, &cfg) && check_profiles(d, cfg) && sharing(d, cfg) &&
            lifetime(d, 0) && setenv("PS5_GLTHREAD", "1", 1) == 0 &&
            eglInitialize(d, NULL, NULL) && lifetime(d, 1);
   ok &= eglReleaseThread();
   ok &= eglTerminate(d);
   report("result=%s", ok ? "PASS" : "FAIL");
   return !ok;
}
