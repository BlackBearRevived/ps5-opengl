// SPDX-License-Identifier: GPL-3.0-or-later
// Explicit shadow mip, offset and fragment bias checks against known depth layers.
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>

#ifndef HOST_TEST
extern int sceKernelDebugOutText(int, const char *);
#endif

static void log_row(const char *fmt, ...)
{
   char msg[384], line[432];
   va_list args;
   va_start(args, fmt);
   vsnprintf(msg, sizeof(msg), fmt, args);
   va_end(args);
   snprintf(line, sizeof(line), "[ps5-shadow] %s\n", msg);
   fputs(line, stdout);
#ifndef HOST_TEST
   sceKernelDebugOutText(0, line);
#endif
}

#define CHECK(expr)                                                                              \
   do {                                                                                          \
      if (!(expr)) {                                                                             \
         log_row("FAIL line=%d %s egl=%x gl=%x", __LINE__, #expr, eglGetError(),                 \
                 eglGetCurrentContext() ? glGetError() : 0);                                     \
         return 0;                                                                               \
      }                                                                                          \
   } while (0)

#define HEADER "#version 450 core\n#extension GL_EXT_texture_shadow_lod : require\n"
#define SAMPLERS "layout(binding=0) uniform sampler2DArrayShadow a;\n"                             \
                 "layout(binding=1) uniform samplerCubeShadow c;\n"                               \
                 "layout(binding=2) uniform samplerCubeArrayShadow ca;\n"
#define LEVEL_TEST                                                                                \
   "vec4 levels(float l){return vec4("                                                            \
   "textureLod(a, vec4(.25,.25,1,.35),l),"                                                      \
   "textureLod(c, vec4(0,0,1,.65),l),"                                                          \
   "textureLod(ca, vec4(0,0,1,1),.35,l),"                                                       \
   "textureLodOffset(a, vec4(.125,.125,1,.65),l,ivec2(1,0)));}\n"
#define POSITION                                                                                 \
   "const vec2 pos[3]=vec2[](vec2(-1,-1),vec2(3,-1),vec2(-1,3));"                               \
   "void main(){gl_Position=vec4(pos[gl_VertexID],0,1);"

static GLuint compile(GLenum type, const char *source, int positive)
{
   GLuint shader = glCreateShader(type);
   glShaderSource(shader, 1, &source, NULL);
   glCompileShader(shader);
   GLint compiled = 0;
   glGetShaderiv(shader, GL_COMPILE_STATUS, &compiled);
   if (positive != compiled) {
      char log[220] = {0};
      glGetShaderInfoLog(shader, sizeof(log), NULL, log);
      log_row("compile stage=%x expected=%d got=%d %s", type, positive, compiled, log);
      glDeleteShader(shader);
      return 0;
   }
   return shader;
}

struct stages {
   const char *vs, *tcs, *tes, *gs, *fs, *cs;
};

static GLuint program(struct stages stages)
{
   const struct { GLenum type; const char *text; } shaders[] = {
      {GL_VERTEX_SHADER, stages.vs},
      {GL_TESS_CONTROL_SHADER, stages.tcs},
      {GL_TESS_EVALUATION_SHADER, stages.tes},
      {GL_GEOMETRY_SHADER, stages.gs},
      {GL_FRAGMENT_SHADER, stages.fs},
      {GL_COMPUTE_SHADER, stages.cs},
   };
   GLuint p = glCreateProgram();
   for (unsigned i = 0; i < sizeof(shaders) / sizeof(shaders[0]); ++i) {
      if (!shaders[i].text)
         continue;
      GLuint sh = compile(shaders[i].type, shaders[i].text, 1);
      if (!sh) {
         glDeleteProgram(p);
         return 0;
      }
      glAttachShader(p, sh);
      glDeleteShader(sh);
   }
   glLinkProgram(p);
   GLint linked = 0;
   glGetProgramiv(p, GL_LINK_STATUS, &linked);
   if (!linked) {
      char log[240] = {0};
      glGetProgramInfoLog(p, sizeof(log), NULL, log);
      log_row("link %s", log);
      glDeleteProgram(p);
      return 0;
   }
   return p;
}

static int depth(GLenum type, GLuint tex, unsigned unit)
{
   glActiveTexture(GL_TEXTURE0 + unit);
   glBindTexture(type, tex);
   glTexParameteri(type, GL_TEXTURE_MIN_FILTER, GL_NEAREST_MIPMAP_NEAREST);
   glTexParameteri(type, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
   glTexParameteri(type, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
   glTexParameteri(type, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
   glTexParameteri(type, GL_TEXTURE_COMPARE_MODE, GL_COMPARE_REF_TO_TEXTURE);
   glTexParameteri(type, GL_TEXTURE_COMPARE_FUNC, GL_LESS);
   glTexParameteri(type, GL_TEXTURE_MAX_LEVEL, 2);
   for (int lod = 0; lod <= 2; ++lod) {
      const int size = 4 >> lod;
      const float ref = .1f + .4f * lod;
      const int layers = type == GL_TEXTURE_2D_ARRAY ? 2 : 12;
      float data[12 * 16];
      for (int i = 0; i < layers * size * size; ++i)
         data[i] = i >= layers * size * size / 2 || type == GL_TEXTURE_CUBE_MAP ? ref : 1 - ref;
      // This texel proves that the offset was actually applied at LOD zero.
      if (type == GL_TEXTURE_2D_ARRAY && !lod)
         data[size * size + 1] = .95f;
      if (type == GL_TEXTURE_CUBE_MAP) {
         for (int f = 0; f < 6; ++f)
            glTexImage2D(GL_TEXTURE_CUBE_MAP_POSITIVE_X + f, lod, GL_DEPTH_COMPONENT24,
                         size, size, 0, GL_DEPTH_COMPONENT, GL_FLOAT, data);
      } else {
         glTexImage3D(type, lod, GL_DEPTH_COMPONENT24, size, size, layers, 0,
                      GL_DEPTH_COMPONENT, GL_FLOAT, data);
      }
      CHECK(!glGetError());
   }
   return 1;
}

#define CONTROL                                                                               \
   "layout(vertices=3) out; void main(){"                                                      \
   "gl_out[gl_InvocationID].gl_Position=gl_in[gl_InvocationID].gl_Position;"                    \
   "if(gl_InvocationID==0){gl_TessLevelOuter[0]=1;gl_TessLevelOuter[1]=1;"                      \
   "gl_TessLevelOuter[2]=1;gl_TessLevelInner[0]=1;}"
#define EVAL                                                                                  \
   "layout(triangles,equal_spacing,ccw) in; flat out vec4 value; void main(){"                 \
   "gl_Position=gl_in[0].gl_Position*gl_TessCoord.x+gl_in[1].gl_Position*gl_TessCoord.y+"       \
   "gl_in[2].gl_Position*gl_TessCoord.z;"

static int graphics(GLenum stage, int bias)
{
   const char *basic = HEADER POSITION "}";
   const char *vs = HEADER SAMPLERS LEVEL_TEST
      "flat out vec4 value; uniform float level;" POSITION "value=levels(level);}";
   const char *pass = HEADER "flat in vec4 value; out vec4 color; void main(){color=value;}";
   const char *normal = HEADER SAMPLERS LEVEL_TEST
      "uniform float level; out vec4 color; void main(){color=levels(level);}";
   const char *biased = HEADER SAMPLERS
      "uniform float level; out vec4 color; void main(){"
      "vec2 p=gl_FragCoord.xy/4.;"
      "color=vec4(texture(a, vec4(p,1,.35),level),"
      "textureOffset(a, vec4(p,1,.65),ivec2(1,0),level),"
      "texture(ca, vec4(2.*p-1.,1,1),.35,level),texture(a,vec4(p,0,.65),level));}";
   struct stages shaders = {.vs = basic, .fs = pass};
   const char *name;
   switch (stage) {
   case GL_VERTEX_SHADER:
      name = "vs";
      shaders.vs = vs;
      break;
   case GL_FRAGMENT_SHADER:
      name = "fs";
      shaders.fs = bias ? biased : normal;
      break;
   case GL_TESS_CONTROL_SHADER:
      name = "tcs";
      shaders.tcs = HEADER SAMPLERS LEVEL_TEST
         "uniform float level; out vec4 sampled[];" CONTROL
         "sampled[gl_InvocationID]=levels(level);}";
      shaders.tes = HEADER "in vec4 sampled[];" EVAL "value=sampled[0];}";
      break;
   case GL_TESS_EVALUATION_SHADER:
      name = "tes";
      shaders.tcs = HEADER CONTROL "}";
      shaders.tes = HEADER SAMPLERS LEVEL_TEST
         "uniform float level;" EVAL "value=levels(level);}";
      break;
   case GL_GEOMETRY_SHADER:
      name = "gs";
      shaders.gs = HEADER SAMPLERS LEVEL_TEST
         "uniform float level; layout(triangles) in; layout(triangle_strip,max_vertices=3) out;"
         "flat out vec4 value; void main(){ vec4 v=levels(level);"
         "for(int i=0;i<3;++i){ gl_Position=gl_in[i].gl_Position; value=v; EmitVertex(); }"
         "EndPrimitive();}";
      break;
   default:
      return 0;
   }
   if (shaders.tcs)
      glPatchParameteri(GL_PATCH_VERTICES, 3);
   GLuint p = program(shaders);
   CHECK(p);
   glUseProgram(p);
   GLint loc = glGetUniformLocation(p, "level");
   CHECK(loc >= 0);
   for (int level = 0; level < 3; ++level) {
      glUniform1f(loc, (float)level);
      glClearColor(.5f, .5f, .5f, .5f);
      glClear(GL_COLOR_BUFFER_BIT);
      glDrawArrays(shaders.tcs ? GL_PATCHES : GL_TRIANGLES, 0, 3);
      GLubyte pixel[4] = {0};
      glReadPixels(1, 1, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixel);
      log_row("stage=%s bias=%d level=%d pixel=%u,%u,%u,%u", name, bias,
              level, pixel[0], pixel[1], pixel[2], pixel[3]);
      CHECK(!glGetError());
      CHECK(pixel[0] == (level > 0 ? 255 : 0) && pixel[1] == (level == 2 ? 255 : 0) &&
            pixel[2] == pixel[0] && pixel[3] == ((!level || (!bias && level == 2)) ? 255 : 0));
   }
   glUseProgram(0);
   glDeleteProgram(p);
   return 1;
}

static int compute(void)
{
   const char *cs = HEADER SAMPLERS LEVEL_TEST
      "layout(local_size_x=1) in; layout(std430,binding=0) buffer Output {vec4 colors[];};"
      "void main(){uint n=gl_GlobalInvocationID.x; colors[n]=levels(float(n));}";
   GLuint p = program((struct stages){.cs = cs}), buf;
   CHECK(p);
   glUseProgram(p);
   glGenBuffers(1, &buf);
   glBindBuffer(GL_SHADER_STORAGE_BUFFER, buf);
   GLfloat values[3][4] = {{-1}};
   glBufferData(GL_SHADER_STORAGE_BUFFER, sizeof(values), values, GL_DYNAMIC_COPY);
   glBindBufferBase(GL_SHADER_STORAGE_BUFFER, 0, buf);
   glDispatchCompute(3, 1, 1);
   glMemoryBarrier(GL_BUFFER_UPDATE_BARRIER_BIT);
   glGetBufferSubData(GL_SHADER_STORAGE_BUFFER, 0, sizeof(values), values);
   CHECK(!glGetError());
   for (int l = 0; l < 3; ++l) {
      const float *v = values[l];
      log_row("stage=cs level=%d value=%.2f,%.2f,%.2f,%.2f", l, v[0], v[1], v[2], v[3]);
      CHECK(v[0] == (l > 0) && v[1] == (l == 2) && v[2] == v[0] && v[3] == (l != 1));
   }
   glDeleteBuffers(1, &buf);
   glUseProgram(0);
   glDeleteProgram(p);
   return 1;
}

static int test(EGLDisplay d)
{
   const EGLint filter[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                            EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
                            EGL_NONE};
   const EGLint dims[] = {EGL_WIDTH, 4, EGL_HEIGHT, 4, EGL_NONE};
   const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION_KHR, 4, EGL_CONTEXT_MINOR_VERSION_KHR, 5, EGL_NONE};
   EGLConfig cfg;
   EGLint n;
   CHECK(eglInitialize(d, NULL, NULL) && eglBindAPI(EGL_OPENGL_API));
   CHECK(eglChooseConfig(d, filter, &cfg, 1, &n) && n == 1);
   EGLSurface s = eglCreatePbufferSurface(d, cfg, dims);
   EGLContext c = eglCreateContext(d, cfg, EGL_NO_CONTEXT, attrs);
   CHECK(s && c && eglMakeCurrent(d, s, s, c));
   GLint count;
   glGetIntegerv(GL_NUM_EXTENSIONS, &count);
   int advertised = 0;
   for (int i = 0; i < count; ++i) {
      const char *ext = (const char *)glGetStringi(GL_EXTENSIONS, i);
      advertised |= ext && !strcmp(ext, "GL_EXT_texture_shadow_lod");
   }
   log_row("advertised=%d renderer=%s", advertised, glGetString(GL_RENDERER));
   CHECK(advertised);
   const char *invalid[] = {
      HEADER SAMPLERS "out float f; void main(){ f=textureLod(ca,vec4(0),0.); }",
      HEADER SAMPLERS "out float f; void main(){ f=textureLod(a,vec3(0),0.); }",
      HEADER SAMPLERS "out float f; void main(){ f=textureLodOffset(c,vec4(0),0.,ivec2(0)); }",
      "#version 450 core\n#extension GL_EXT_texture_shadow_lod : disable\n"
      SAMPLERS "out float f; void main(){ f=textureLod(a,vec4(0),0.); }"
   };
   for (unsigned i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
      GLuint sh = compile(GL_FRAGMENT_SHADER, invalid[i], 0);
      CHECK(sh);
      glDeleteShader(sh);
   }
   log_row("negative=4");
   GLuint vao, textures[3];
   glGenVertexArrays(1, &vao);
   glBindVertexArray(vao);
   glViewport(0, 0, 4, 4);
   glGenTextures(3, textures);
   CHECK(depth(GL_TEXTURE_2D_ARRAY, textures[0], 0));
   CHECK(depth(GL_TEXTURE_CUBE_MAP, textures[1], 1));
   CHECK(depth(GL_TEXTURE_CUBE_MAP_ARRAY, textures[2], 2));
   int ok = graphics(GL_FRAGMENT_SHADER, 0);
   ok &= graphics(GL_VERTEX_SHADER, 0);
   ok &= graphics(GL_FRAGMENT_SHADER, 1);
   ok &= graphics(GL_TESS_CONTROL_SHADER, 0);
   ok &= graphics(GL_TESS_EVALUATION_SHADER, 0);
   ok &= graphics(GL_GEOMETRY_SHADER, 0);
   ok &= compute();
   glUseProgram(0);
   glDeleteVertexArrays(1, &vao);
   glDeleteTextures(3, textures);
   glFinish();
   CHECK(!glGetError());
   CHECK(eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT));
   CHECK(eglDestroyContext(d, c) && eglDestroySurface(d, s));
   return ok;
}

int main(void)
{
   EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
   int ok = test(d);
   ok &= eglReleaseThread();
   ok &= eglTerminate(d);
   log_row("result=%s", ok ? "PASS" : "FAIL");
   return !ok;
}
