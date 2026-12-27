/* Copyright (C) 2026 BlackBearReloaded; SPDX-License-Identifier: GPL-3.0-or-later */
#include <SDL.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/glcorearb.h>
#include <string.h>
#include <stdio.h>

#ifdef __PROSPERO__
static int check_upload(SDL_Window *window, SDL_GLContext parent)
{
    const GLubyte expected[4] = { 17, 42, 93, 255 };
    GLubyte actual[4] = { 0 };
    GLint flags = 0;
    GLuint tex = 0;
    SDL_GLContext upload;
    int ok;
    glGetIntegerv(GL_CONTEXT_FLAGS, &flags);
    if (!(flags & GL_CONTEXT_FLAG_DEBUG_BIT)) return SDL_SetError("Missing GL debug flag");
    if (SDL_GL_SetAttribute(SDL_GL_SHARE_WITH_CURRENT_CONTEXT, 1) < 0) return -1;
    upload = SDL_GL_CreateContext(window);
    SDL_GL_SetAttribute(SDL_GL_SHARE_WITH_CURRENT_CONTEXT, 0);
    if (!upload) return -1;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, expected);
    glFinish();
    ok = glGetError() == GL_NO_ERROR;
    if (SDL_GL_MakeCurrent(window, parent) < 0) {
        SDL_GL_DeleteContext(upload);
        return -1;
    }
    SDL_GL_DeleteContext(upload);
    if (!ok || !glIsTexture(tex)) return SDL_SetError("Shared texture unavailable");
    glBindTexture(GL_TEXTURE_2D, tex);
    glGetTexImage(GL_TEXTURE_2D, 0, GL_RGBA, GL_UNSIGNED_BYTE, actual);
    glDeleteTextures(1, &tex);
    if (glGetError() != GL_NO_ERROR || memcmp(actual, expected, sizeof actual))
        return SDL_SetError("Shared texture mismatch");
    printf("[sdl2-g19] debug=1 shared-upload=PASS\n");
    return 0;
}
#endif

/* Ordinary SDL2 consumer. The platform adapter is linked into SDL2, not here. */
int main(int argc, char **argv)
{
    SDL_Window *window = NULL;
    SDL_GLContext context = NULL;
    SDL_Joystick *pad = NULL;
    SDL_DisplayMode mode;
    int status = 1, width, height, major = 0, minor = 0, running = 1;
    unsigned frames = 0, probes = 0;
    PFNGLGETINTEGERVPROC get_integer;
    PFNGLGETSTRINGPROC get_string;
    PFNGLVIEWPORTPROC viewport;
    PFNGLCLEARCOLORPROC clear_color;
    PFNGLCLEARPROC clear;
    PFNGLGETERRORPROC get_error;
    PFNGLREADPIXELSPROC read_pixels;
    (void)argc; (void)argv;
    SDL_SetMainReady();
#if defined(__PROSPERO__) && __has_include(<ps5_opengl_display_modes.h>)
    SDL_SetHint("SDL_PS5_GL_MODE", "1440p120");
#endif
    if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_JOYSTICK | SDL_INIT_TIMER) < 0) goto done;
    if (SDL_GetDesktopDisplayMode(0, &mode) < 0) goto done;
    if (mode.w <= 0 || mode.h <= 0 || mode.refresh_rate <= 0) {
        SDL_SetError("Invalid desktop display mode"); goto done;
    }
    if (SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 3) < 0 ||
        SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 3) < 0 ||
        SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_CORE) < 0 ||
        SDL_GL_SetAttribute(SDL_GL_DOUBLEBUFFER, 1) < 0) goto done;
    window = SDL_CreateWindow("SDL2 / G19", SDL_WINDOWPOS_UNDEFINED,
        SDL_WINDOWPOS_UNDEFINED, mode.w, mode.h, SDL_WINDOW_OPENGL);
    if (!window) goto done;
#ifdef __PROSPERO__
    if (SDL_GL_SetAttribute(SDL_GL_CONTEXT_FLAGS, SDL_GL_CONTEXT_DEBUG_FLAG) < 0) goto done;
#endif
    context = SDL_GL_CreateContext(window);
    if (!context || SDL_GL_MakeCurrent(window, context) < 0) goto done;
#ifdef __PROSPERO__
    if (check_upload(window, context) < 0) goto done;
#endif
    get_integer = (PFNGLGETINTEGERVPROC)SDL_GL_GetProcAddress("glGetIntegerv");
    get_string = (PFNGLGETSTRINGPROC)SDL_GL_GetProcAddress("glGetString");
    viewport = (PFNGLVIEWPORTPROC)SDL_GL_GetProcAddress("glViewport");
    clear_color = (PFNGLCLEARCOLORPROC)SDL_GL_GetProcAddress("glClearColor");
    clear = (PFNGLCLEARPROC)SDL_GL_GetProcAddress("glClear");
    get_error = (PFNGLGETERRORPROC)SDL_GL_GetProcAddress("glGetError");
    read_pixels = (PFNGLREADPIXELSPROC)SDL_GL_GetProcAddress("glReadPixels");
    if (!get_integer || !get_string || !viewport || !clear_color || !clear || !get_error || !read_pixels) goto done;
    get_integer(GL_MAJOR_VERSION, &major); get_integer(GL_MINOR_VERSION, &minor);
    if (major < 3 || (major == 3 && minor < 3) || !get_string(GL_VERSION)) {
        SDL_SetError("OpenGL 3.3 is required"); goto done;
    }
    int sdl_double = -1;
    GLint gl_double = -1, draw = 0, read = 0;
    if (SDL_GL_GetAttribute(SDL_GL_DOUBLEBUFFER, &sdl_double) < 0) goto done;
    get_integer(GL_DOUBLEBUFFER, &gl_double);
    get_integer(GL_DRAW_BUFFER, &draw);
    get_integer(GL_READ_BUFFER, &read);
    GLenum error = get_error();
    printf("[sdl2-g19] double requested=1 SDL=%d GL=%d draw=%x read=%x error=%x\n",
           sdl_double, gl_double, draw, read, error);
    if (error != GL_NO_ERROR || sdl_double != 1 || gl_double != 1 ||
        draw != GL_BACK || read != GL_BACK) {
        SDL_SetError("Expected a double-buffered GL window with back draw and read buffers");
        goto done;
    }
    SDL_GL_GetDrawableSize(window, &width, &height);
    if (width != mode.w || height != mode.h) {
        SDL_SetError("Drawable does not match desktop display mode"); goto done;
    }
    if (SDL_GL_SetSwapInterval(1) < 0) goto done;
    viewport(0, 0, width, height);
    printf("[sdl2-g19] GL=%s drawable=%dx%d nominal_refresh=%dHz (not negotiated HDMI)\n",
        get_string(GL_VERSION), width, height, mode.refresh_rate);
    while (running && frames < 180) {
        SDL_Event event;
        while (SDL_PollEvent(&event)) {
            if (event.type == SDL_QUIT ||
                (event.type == SDL_KEYDOWN && event.key.keysym.sym == SDLK_ESCAPE)) running = 0;
            if (event.type == SDL_JOYDEVICEADDED && !pad) {
                pad = SDL_JoystickOpen(event.jdevice.which);
                if (!pad) goto done;
            }
            if (event.type == SDL_JOYDEVICEREMOVED && pad &&
                event.jdevice.which == SDL_JoystickInstanceID(pad)) {
                SDL_JoystickClose(pad); pad = NULL;
            }
            if (event.type == SDL_JOYBUTTONDOWN) running = 0;
        }
        if (!running) break;
        clear_color((float)frames / 180.0f, 0.15f, 0.4f, 1.0f);
        clear(GL_COLOR_BUFFER_BIT);
        if (get_error() != GL_NO_ERROR) { SDL_SetError("GL frame failed"); goto done; }
        if (frames == 0 || frames == 179) {
            GLubyte pixel[4] = {0};
            const unsigned expected[4] = { (frames * 255u + 90u) / 180u, 38, 102, 255 };
            int match = 1;
            read_pixels(width / 2, height / 2, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixel);
            if (get_error() != GL_NO_ERROR) { SDL_SetError("GL center readback failed"); goto done; }
            for (unsigned channel = 0; channel < 4; ++channel) {
                int delta = (int)pixel[channel] - (int)expected[channel];
                if (delta < -1 || delta > 1) match = 0;
            }
            printf("[sdl2-g19] probe frame=%u rgba=%u,%u,%u,%u expected=%u,%u,%u,%u pass=%d\n",
                frames, (unsigned)pixel[0], (unsigned)pixel[1], (unsigned)pixel[2], (unsigned)pixel[3],
                expected[0], expected[1], expected[2], expected[3], match);
            if (!match) { SDL_SetError("GL center pixel mismatch"); goto done; }
            ++probes;
        }
        /* SDL2's public swap is void; this backend records failure in SDL's error. */
        SDL_ClearError();
        SDL_GL_SwapWindow(window);
        if (*SDL_GetError()) goto done;
        ++frames;
    }
    status = 0;
done:
    if (status) fprintf(stderr, "[sdl2-g19] failed: %s\n", SDL_GetError());
    SDL_ClearError();
    if (pad) SDL_JoystickClose(pad);
    if (context) {
        if (SDL_GL_MakeCurrent(NULL, NULL) < 0) status = 1;
        SDL_GL_DeleteContext(context);
    }
    if (window) SDL_DestroyWindow(window);
    /* Read errors before SDL_Quit destroys the main thread's error storage. */
    SDL_QuitSubSystem(SDL_INIT_VIDEO | SDL_INIT_JOYSTICK | SDL_INIT_TIMER);
    if (*SDL_GetError()) { fprintf(stderr, "[sdl2-g19] cleanup: %s\n", SDL_GetError()); status = 1; }
    SDL_Quit();
    printf("[sdl2-g19] frames=%u probes=%u status=%d\n", frames, probes, status);
    return status;
}
