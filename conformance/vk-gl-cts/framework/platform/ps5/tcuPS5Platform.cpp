// PS5 OpenGL - OpenGL implementation for PlayStation 5.
// Copyright (C) 2026 BlackBearReloaded
// SPDX-License-Identifier: GPL-3.0-or-later

#include "tcuPS5Platform.hpp"

#include "eglwLibrary.hpp"
#include "gluContextFactory.hpp"
#include "gluRenderConfig.hpp"
#include "gluRenderContext.hpp"
#include "glwFunctionLoader.hpp"
#include "glwFunctions.hpp"
#include "glwEnums.hpp"
#include "tcuCommandLine.hpp"
#include "tcuFunctionLibrary.hpp"
#include "tcuRenderTarget.hpp"
#include "tcuTestCase.hpp"

#include <EGL/egl.h>
#include <EGL/eglext.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <vector>

namespace tcu {
namespace ps5 {
namespace {

class PublicEGLLibrary : public eglw::FuncPtrLibrary,
                         private eglw::FunctionLoader {
public:
  PublicEGLLibrary(void) { eglw::initCore(&m_egl, this); }

private:
  eglw::GenericFuncType get(const char *name) const override {
    // The static runtime exports EGL 1.4; do not invent EGL 1.5 entry points
    // or use its GL-only eglGetProcAddress to load EGL functions.
    static const tcu::StaticFunctionLibrary::Entry entries[] = {
#include "eglwStaticLibrary14.inl"
    };
    for (const auto &entry : entries)
      if (std::strcmp(name, entry.name) == 0)
        return reinterpret_cast<eglw::GenericFuncType>(entry.ptr);
    return nullptr;
  }
};

class NativeDisplay : public eglu::NativeDisplay {
public:
  NativeDisplay(void) : eglu::NativeDisplay(CAPABILITY_GET_DISPLAY_LEGACY) {}

  const eglw::Library &getLibrary(void) const override { return m_library; }

  eglw::EGLNativeDisplayType getLegacyNative(void) override {
    return reinterpret_cast<eglw::EGLNativeDisplayType>(EGL_DEFAULT_DISPLAY);
  }

private:
  PublicEGLLibrary m_library;
};

class NativeDisplayFactory : public eglu::NativeDisplayFactory {
public:
  NativeDisplayFactory(void)
      : eglu::NativeDisplayFactory("ps5", "PS5 public EGL native display",
                                  eglu::NativeDisplay::CAPABILITY_GET_DISPLAY_LEGACY) {}

  eglu::NativeDisplay *
  createDisplay(const eglw::EGLAttrib *attributes = nullptr) const override {
    if (attributes && attributes[0] != EGL_NONE)
      throw tcu::NotSupportedError("PS5 EGL native display attributes are unsupported");
    return new NativeDisplay();
  }
};

class PublicFunctionLoader : public glw::FunctionLoader {
public:
  glw::GenericFuncType get(const char *name) const override {
    return reinterpret_cast<glw::GenericFuncType>(eglGetProcAddress(name));
  }
};

// The PS5 has one native window. A CTS share group can switch the
// current context repeatedly on that window, but cannot create a second
// EGL window surface. Keep the surface until the last user releases it.
class WindowSurface final {
public:
  WindowSurface(EGLDisplay display, EGLConfig config)
      : m_display(display), m_config(config),
        m_handle(eglCreateWindowSurface(display, config, 0, nullptr)) {
    if (m_handle == EGL_NO_SURFACE)
      throw tcu::ResourceError("eglCreateWindowSurface failed");
  }

  ~WindowSurface() { (void)eglDestroySurface(m_display, m_handle); }
  WindowSurface(const WindowSurface &) = delete;
  WindowSurface &operator=(const WindowSurface &) = delete;

  static std::shared_ptr<WindowSurface>
  acquire(EGLDisplay display, EGLConfig config,
          const std::shared_ptr<WindowSurface> &existing) {
    if (!existing)
      return std::make_shared<WindowSurface>(display, config);
    if (existing->m_display != display || existing->m_config != config)
      throw tcu::NotSupportedError("Incompatible shared PS5 window");
    return existing;
  }

  EGLSurface handle() const { return m_handle; }

private:
  const EGLDisplay m_display;
  const EGLConfig m_config;
  const EGLSurface m_handle;
};

// A CTS parent can request loss notification while a peer created directly
// from the command line leaves it unspecified. EGL requires a matching
// reset strategy across the share group. Preserve every explicit request.
glu::ResetNotificationStrategy
resolveResetStrategy(glu::ResetNotificationStrategy requested,
                     glu::ResetNotificationStrategy parent) {
  return requested == glu::RESET_NOTIFICATION_STRATEGY_NOT_SPECIFIED
             ? parent
             : requested;
}

class RenderContext : public glu::RenderContext {
public:
  RenderContext(const glu::RenderConfig &config,
                const glu::RenderContext *sharedContext);
  ~RenderContext(void) override;

  glu::ContextType getType(void) const override { return m_type; }

  const glw::Functions &getFunctions(void) const override {
    return m_functions;
  }

  const tcu::RenderTarget &getRenderTarget(void) const override {
    return m_target;
  }

  glw::GenericFuncType getProcAddress(const char *name) const override {
    return PublicFunctionLoader().get(name);
  }

  void postIterate(void) override {
    m_functions.finish();
  }

  void makeCurrent(void) override;

  EGLContext eglContext(void) const { return m_context; }

private:
  void release(void);

  const glu::ContextType m_type;
  const int m_width;
  const int m_height;
  EGLDisplay m_display;
  EGLSurface m_surface;
  std::shared_ptr<WindowSurface> m_window;
  EGLContext m_context;
  glu::ResetNotificationStrategy m_resetStrategy =
      glu::RESET_NOTIFICATION_STRATEGY_NOT_SPECIFIED;
  glw::Functions m_functions;
  tcu::RenderTarget m_target;
};

class ContextFactory : public glu::ContextFactory {
public:
  // Named "egl": cts-runner selects EGL configs with --deqp-gl-context-type=egl.
  ContextFactory(void)
      : glu::ContextFactory("egl", "PS5 public EGL context") {}

  glu::RenderContext *
  createContext(const glu::RenderConfig &config, const tcu::CommandLine &,
                const glu::RenderContext *sharedContext) const override {
    return new RenderContext(config, sharedContext);
  }
};

void requireEGL(EGLBoolean result, const char *operation) {
  if (result != EGL_TRUE)
    throw tcu::ResourceError(operation);
}

RenderContext::RenderContext(const glu::RenderConfig &config,
                             const glu::RenderContext *sharedContext)
    : m_type(config.type),
      m_width(glu::getValueOrDefault(config, &glu::RenderConfig::width, 256)),
      m_height(glu::getValueOrDefault(config, &glu::RenderConfig::height, 256)),
      m_display(EGL_NO_DISPLAY), m_surface(EGL_NO_SURFACE),
      m_context(EGL_NO_CONTEXT) {
  try {
    const int major = m_type.getMajorVersion();
    const int minor = m_type.getMinorVersion();
    if (glu::isContextTypeES(m_type))
      throw tcu::NotSupportedError("PS5 EGL provides desktop OpenGL only");
    if (major < 3 || major * 10 + minor > 46)
      throw tcu::NotSupportedError(
          "PS5 CTS target supports OpenGL 3.0 through 4.6");

    // The conformant config has no window surfaces, so the runner asks for
    // pbuffers and the cases that insist on a window report NotSupported.
    // PS5_CTS_OFFSCREEN_WINDOW=1 (supplementary runs only) lets those cases run:
    // a window is then the same offscreen surface, never presented.
    const bool window = config.surfaceType == glu::RenderConfig::SURFACETYPE_WINDOW;
    const bool offscreenWindow = window && std::getenv("PS5_CTS_OFFSCREEN_WINDOW");
    const bool nativeWindow = window && std::getenv("PS5_CTS_NATIVE_WINDOW");
    if (config.surfaceType != glu::RenderConfig::SURFACETYPE_DONT_CARE &&
        config.surfaceType != glu::RenderConfig::SURFACETYPE_OFFSCREEN_GENERIC &&
        !offscreenWindow && !nativeWindow)
      throw tcu::NotSupportedError("PS5 CTS adapter requires a supported surface mode");
    if (config.componentType == glu::RenderConfig::COMPONENT_TYPE_FLOAT)
      throw tcu::NotSupportedError("PS5 EGL has no floating-point config");

    m_display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    if (m_display == EGL_NO_DISPLAY)
      throw tcu::ResourceError("eglGetDisplay failed");

    requireEGL(eglInitialize(m_display, nullptr, nullptr),
               "eglInitialize failed");
    requireEGL(eglBindAPI(EGL_OPENGL_API), "eglBindAPI failed");

    const EGLint surfaceBit = nativeWindow ? EGL_WINDOW_BIT : EGL_PBUFFER_BIT;
    const EGLint configAttributes[] = {
        EGL_SURFACE_TYPE,
        surfaceBit,
        EGL_RENDERABLE_TYPE,
        EGL_OPENGL_BIT,
        EGL_RED_SIZE,
        glu::getValueOrDefault(config, &glu::RenderConfig::redBits, 8),
        EGL_GREEN_SIZE,
        glu::getValueOrDefault(config, &glu::RenderConfig::greenBits, 8),
        EGL_BLUE_SIZE,
        glu::getValueOrDefault(config, &glu::RenderConfig::blueBits, 8),
        EGL_ALPHA_SIZE,
        glu::getValueOrDefault(config, &glu::RenderConfig::alphaBits, 8),
        EGL_DEPTH_SIZE,
        glu::getValueOrDefault(config, &glu::RenderConfig::depthBits, 32),
        EGL_STENCIL_SIZE,
        glu::getValueOrDefault(config, &glu::RenderConfig::stencilBits, 8),
        EGL_SAMPLES,
        glu::getValueOrDefault(config, &glu::RenderConfig::numSamples, 0),
        EGL_CONFIG_ID,
        glu::getValueOrDefault(config, &glu::RenderConfig::id, EGL_DONT_CARE),
        EGL_NONE,
    };
    EGLConfig eglConfig = nullptr;
    EGLint configCount = 0;
    requireEGL(eglChooseConfig(m_display, configAttributes, &eglConfig, 1,
                               &configCount),
               "eglChooseConfig failed");
    if (configCount != 1)
      throw tcu::NotSupportedError("No matching PS5 EGL config");
    // A specific --deqp-gl-config-id selects that config alone, since EGL
    // then ignores the other attributes. Verify the requested surface bit.
    EGLint configSurfaces = 0;
    requireEGL(eglGetConfigAttrib(m_display, eglConfig, EGL_SURFACE_TYPE, &configSurfaces),
               "eglGetConfigAttrib failed");
    if ((configSurfaces & surfaceBit) == 0)
      throw tcu::NotSupportedError("Selected PS5 EGL config lacks the requested surface type");

    const RenderContext *shared =
        dynamic_cast<const RenderContext *>(sharedContext);
    if (sharedContext != nullptr && shared == nullptr)
      throw tcu::NotSupportedError("Cannot share with a foreign context type");

    const bool reused = nativeWindow && shared && shared->m_window;
    if (nativeWindow) {
      m_window = WindowSurface::acquire(m_display, eglConfig,
                                        shared ? shared->m_window : nullptr);
      m_surface = m_window->handle();
    } else {
      const EGLint surfaceAttributes[] = {
          EGL_WIDTH, m_width, EGL_HEIGHT, m_height, EGL_NONE,
      };
      m_surface = eglCreatePbufferSurface(m_display, eglConfig, surfaceAttributes);
      if (m_surface == EGL_NO_SURFACE)
        throw tcu::ResourceError("eglCreatePbufferSurface failed");
    }

    EGLint contextFlags = 0;
    if ((m_type.getFlags() & glu::CONTEXT_DEBUG) != 0)
      contextFlags |= EGL_CONTEXT_OPENGL_DEBUG_BIT_KHR;
    if ((m_type.getFlags() & glu::CONTEXT_FORWARD_COMPATIBLE) != 0)
      contextFlags |= EGL_CONTEXT_OPENGL_FORWARD_COMPATIBLE_BIT_KHR;
    if ((m_type.getFlags() & glu::CONTEXT_ROBUST) != 0)
      contextFlags |= EGL_CONTEXT_OPENGL_ROBUST_ACCESS_BIT_KHR;
    std::vector<EGLint> contextAttributes = {
        EGL_CONTEXT_MAJOR_VERSION_KHR,
        major,
        EGL_CONTEXT_MINOR_VERSION_KHR,
        minor,
        EGL_CONTEXT_OPENGL_PROFILE_MASK_KHR,
        glu::isContextTypeGLCore(m_type) ? EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT_KHR
                                         : EGL_CONTEXT_OPENGL_COMPATIBILITY_PROFILE_BIT_KHR,
        EGL_CONTEXT_FLAGS_KHR,
        contextFlags,
    };
    m_resetStrategy = resolveResetStrategy(
        config.resetNotificationStrategy,
        shared ? shared->m_resetStrategy : glu::RESET_NOTIFICATION_STRATEGY_NOT_SPECIFIED);
    if (m_resetStrategy != glu::RESET_NOTIFICATION_STRATEGY_NOT_SPECIFIED) {
      contextAttributes.push_back(EGL_CONTEXT_OPENGL_RESET_NOTIFICATION_STRATEGY_KHR);
      contextAttributes.push_back(
          m_resetStrategy == glu::RESET_NOTIFICATION_STRATEGY_LOSE_CONTEXT_ON_RESET
              ? EGL_LOSE_CONTEXT_ON_RESET_KHR
              : EGL_NO_RESET_NOTIFICATION_KHR);
    }
    if ((m_type.getFlags() & glu::CONTEXT_NO_ERROR) != 0) {
      contextAttributes.push_back(EGL_CONTEXT_OPENGL_NO_ERROR_KHR);
      contextAttributes.push_back(EGL_TRUE);
    }
    contextAttributes.push_back(EGL_NONE);

    m_context = eglCreateContext(m_display, eglConfig,
                                 shared ? shared->eglContext() : EGL_NO_CONTEXT,
                                 contextAttributes.data());
    if (m_context == EGL_NO_CONTEXT) {
      const EGLint error = eglGetError();
      std::fprintf(stderr, "[ps5-opengl-cts] eglCreateContext failed error=0x%04x shared=%d reset=%d\n",
                   static_cast<unsigned>(error), shared ? 1 : 0, static_cast<int>(m_resetStrategy));
      throw tcu::ResourceError("eglCreateContext failed");
    }

    makeCurrent();
    const PublicFunctionLoader loader;
    glu::initFunctions(&m_functions, &loader, m_type.getAPI());

    EGLint width = 0, height = 0;
    requireEGL(eglQuerySurface(m_display, m_surface, EGL_WIDTH, &width),
               "eglQuerySurface width failed");
    requireEGL(eglQuerySurface(m_display, m_surface, EGL_HEIGHT, &height),
               "eglQuerySurface height failed");
    const auto attribute = [&](EGLint name) {
      EGLint value = 0;
      requireEGL(eglGetConfigAttrib(m_display, eglConfig, name, &value),
                 "eglGetConfigAttrib failed");
      return value;
    };
    glw::GLint doubleBuffered = 0;
    m_functions.getIntegerv(GL_DOUBLEBUFFER, &doubleBuffered);
    if (nativeWindow) {
      const EGLint id = attribute(EGL_CONFIG_ID);
      if (id != 1 || width != 1920 || height != 1080 || doubleBuffered != GL_TRUE)
        throw tcu::ResourceError("Native PS5 window has an unexpected configuration");
      std::printf("[ps5-opengl-cts] native-window config=%d size=%dx%d double=%d gl=%d.%d reused=%d reset=%s\n",
                  id, width, height, doubleBuffered, major, minor, reused ? 1 : 0,
                  m_resetStrategy == glu::RESET_NOTIFICATION_STRATEGY_LOSE_CONTEXT_ON_RESET
                      ? "lose"
                      : m_resetStrategy == glu::RESET_NOTIFICATION_STRATEGY_NO_RESET_NOTIFICATION
                            ? "none" : "default");
    }
    const glw::GLenum colorAttachment = doubleBuffered ? GL_BACK_LEFT : GL_FRONT_LEFT;
    const auto bits = [&](glw::GLenum attachment, glw::GLenum name) {
      glw::GLint value = 0;
      m_functions.getFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, attachment, name, &value);
      if (m_functions.getError() != GL_NO_ERROR)
        throw tcu::ResourceError("Default framebuffer attachment query failed");
      return value;
    };
    const int red = bits(colorAttachment, GL_FRAMEBUFFER_ATTACHMENT_RED_SIZE);
    const int green = bits(colorAttachment, GL_FRAMEBUFFER_ATTACHMENT_GREEN_SIZE);
    const int blue = bits(colorAttachment, GL_FRAMEBUFFER_ATTACHMENT_BLUE_SIZE);
    const int alpha = bits(colorAttachment, GL_FRAMEBUFFER_ATTACHMENT_ALPHA_SIZE);
    const int depth = bits(GL_DEPTH, GL_FRAMEBUFFER_ATTACHMENT_DEPTH_SIZE);
    const int stencil = bits(GL_STENCIL, GL_FRAMEBUFFER_ATTACHMENT_STENCIL_SIZE);
    glw::GLint samples = 0;
    m_functions.getIntegerv(GL_SAMPLES, &samples);
    if (m_functions.getError() != GL_NO_ERROR ||
        red != attribute(EGL_RED_SIZE) || green != attribute(EGL_GREEN_SIZE) ||
        blue != attribute(EGL_BLUE_SIZE) || alpha != attribute(EGL_ALPHA_SIZE) ||
        depth != attribute(EGL_DEPTH_SIZE) || stencil != attribute(EGL_STENCIL_SIZE) ||
        samples != attribute(EGL_SAMPLES))
      throw tcu::ResourceError("EGL config and actual default framebuffer disagree");
    m_target = tcu::RenderTarget(width, height, tcu::PixelFormat(red, green, blue, alpha),
                                 depth, stencil, samples);
    std::printf("[ps5-opengl-cts] egl-config=%d size=%dx%d rgba=%d/%d/%d/%d "
                "depth=%d stencil=%d samples=%d conformant=0x%x caveat=0x%x\n",
                attribute(EGL_CONFIG_ID), width, height, red, green, blue, alpha,
                depth, stencil, samples, attribute(EGL_CONFORMANT), attribute(EGL_CONFIG_CAVEAT));
  } catch (...) {
    release();
    throw;
  }
}

RenderContext::~RenderContext(void) { release(); }

void RenderContext::release(void) {
  if (m_display == EGL_NO_DISPLAY)
    return;
  if (eglGetCurrentContext() == m_context)
    (void)eglMakeCurrent(m_display, EGL_NO_SURFACE, EGL_NO_SURFACE,
                         EGL_NO_CONTEXT);
  if (m_context != EGL_NO_CONTEXT)
    (void)eglDestroyContext(m_display, m_context);
  if (m_window)
    m_window.reset();
  else if (m_surface != EGL_NO_SURFACE)
    (void)eglDestroySurface(m_display, m_surface);
  m_context = EGL_NO_CONTEXT;
  m_surface = EGL_NO_SURFACE;
  m_display = EGL_NO_DISPLAY;
}

void RenderContext::makeCurrent(void) {
  requireEGL(eglMakeCurrent(m_display, m_surface, m_surface, m_context),
             "eglMakeCurrent failed");
}

} // anonymous namespace

Platform::Platform(void) {
  m_contextFactoryRegistry.registerFactory(new ContextFactory());
  m_nativeDisplayFactoryRegistry.registerFactory(new NativeDisplayFactory());
}

Platform::~Platform(void) {
  const EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
  if (display != EGL_NO_DISPLAY)
    (void)eglTerminate(display);
}

void Platform::getMemoryLimits(tcu::PlatformMemoryLimits &limits) const {
  limits.totalSystemMemory = 64u * 1024u * 1024u;
  limits.totalDeviceLocalMemory = 0;
  limits.deviceMemoryAllocationGranularity = 16u * 1024u;
  limits.devicePageSize = 16u * 1024u;
  limits.devicePageTableEntrySize = 8;
  limits.devicePageTableHierarchyLevels = 4;
}

} // namespace ps5
} // namespace tcu

tcu::Platform *createPlatform(void) { return new tcu::ps5::Platform(); }
