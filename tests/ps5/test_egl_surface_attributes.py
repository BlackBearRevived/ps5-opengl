#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise EGL selection, surface attributes and allocation fallback on the host."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = (root / "src/egl/ps5_egl.c").read_text()


def section(start, end="\n}\n"):
    i = source.index(start)
    return source[i:source.index(end, i) + (3 if end == "\n}\n" else 0)]


code = r"""
#include <EGL/egl.h>
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define PS5_EGL_LOCK()
#define ps5_collect_deleted(terminate) ((void)0)
#define PS5_EGL_WIDTH 64
#define PS5_EGL_HEIGHT 32
#define PIPE_TEXTURE_2D 1
#define PIPE_FORMAT_R8G8B8A8_UNORM 1
#define PIPE_BIND_RENDER_TARGET 1
#define sceSystemServiceHideSplashScreen() 0
""" + section("struct ps5_egl_config_desc {", "#define PS5_EGL_CONFIG_COUNT") + r"""
struct pipe_resource {
    int width0, height0, depth0, array_size, nr_samples, nr_storage_samples, bind, target, format;
};
struct ps5_egl_surface {
    int width, height, config_id, swap_interval, magic;
    bool window, largest_pbuffer, single_buffer_requested;
    struct { int color_format; } visual;
    struct pipe_resource *targets[2], *depth_stencil;
};
static int error, releases, limit = 2048;
static struct pipe_resource color, depth;
struct screen { struct pipe_resource *(*resource_create)(struct screen *, struct pipe_resource *); };
static struct pipe_resource *create(struct screen *s, struct pipe_resource *r) {
    (void)s;
    assert(r->width0 > 0 && r->height0 > 0);
    return &color;
}
static struct screen screen = {create};
static struct { struct screen *screen; struct pipe_resource *scanout[2]; } ps5_display = {&screen, {&color, &color}};
static struct pipe_resource *ps5_create_depth_stencil(int w, int h) {
    return w*h <= limit ? &depth : NULL;
}
static void pipe_resource_reference(struct pipe_resource **dst, struct pipe_resource *src) {
    if (*dst && !src) ++releases;
    *dst = src;
}
static struct ps5_egl_surface *ps5_window_surface, *ps5_current_draw;
static bool ps5_current_context = true;
struct ps5_egl_context { int config_id, major; bool has_draw_surface; };
static struct ps5_egl_context *ps5_context(EGLContext c) { return c; }
static bool ps5_valid_display(EGLDisplay d, bool init) { return d && init; }
static bool ps5_valid_config(EGLConfig c) { return c != NULL; }
static const struct ps5_egl_config_desc *ps5_config_desc(EGLConfig c) { return c; }
static void ps5_set_error(int e) { error = e; }
static struct ps5_egl_surface *ps5_surface(EGLSurface s) { return s; }
static void ps5_init_surface(struct ps5_egl_surface *s, int w, int h, bool window) {
    s->width = w;
    s->height = h;
    s->window = window;
}
""" + section("static bool\nps5_match_config(") + "".join(
    section("EGLAPI " + ret + " EGLAPIENTRY\negl" + name + "(")
    for ret, name in [("EGLBoolean", "ChooseConfig"), ("EGLBoolean", "SwapInterval"),
                      ("EGLSurface", "CreateWindowSurface"), ("EGLSurface", "CreatePbufferSurface"),
                      ("EGLBoolean", "QuerySurface"), ("EGLBoolean", "QueryContext")]
) + r"""
int main(void) {
    EGLDisplay d = &ps5_display;
    EGLConfig c;
    EGLint n, v;
    EGLint a[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_COLOR_BUFFER_TYPE, EGL_RGB_BUFFER,
                  EGL_LEVEL, 0, EGL_NONE};
    assert(eglChooseConfig(d, NULL, NULL, 0, &n) && n == 0);
    assert(eglChooseConfig(d, a, &c, 1, &n) && n == 1);
    a[3] = EGL_LUMINANCE_BUFFER;
    assert(eglChooseConfig(d, a, NULL, 0, &n) && n == 0);
    a[3] = EGL_RGB_BUFFER;
    a[5] = -1;
    assert(eglChooseConfig(d, a, NULL, 0, &n) && n == 0);
    a[0] = EGL_CONFIG_ID;
    a[1] = 2;
    assert(eglChooseConfig(d, a, NULL, 0, &n) && n == 1);
    struct ps5_egl_context ctx = {0};
    assert(eglQueryContext(d, &ctx, EGL_RENDER_BUFFER, &v) && v == EGL_NONE);
    EGLint single[] = {EGL_RENDER_BUFFER, EGL_SINGLE_BUFFER, EGL_NONE};
    EGLint last[] = {EGL_RENDER_BUFFER, EGL_SINGLE_BUFFER, EGL_RENDER_BUFFER, EGL_BACK_BUFFER, EGL_NONE};
    const EGLint *prefs[] = {NULL, single, last};
    for (int i = 0; i < 3; ++i) {
        EGLSurface w = eglCreateWindowSurface(d, c, 0, prefs[i]);
        assert(w && eglQuerySurface(d, w, EGL_RENDER_BUFFER, &v));
        assert(v == (i == 1 ? EGL_SINGLE_BUFFER : EGL_BACK_BUFFER));
        ctx.has_draw_surface = true;
        assert(eglQueryContext(d, &ctx, EGL_RENDER_BUFFER, &v) && v == EGL_BACK_BUFFER);
        free(w);
        ps5_window_surface = NULL;
    }
    EGLint win[] = {EGL_RENDER_BUFFER, EGL_BACK_BUFFER, EGL_NONE};
    ps5_current_draw = eglCreateWindowSurface(d, c, 0, win);
    assert(ps5_current_draw);
    assert(eglSwapInterval(d, -1) && ps5_current_draw->swap_interval == 0);
    assert(eglSwapInterval(d, 2) && ps5_current_draw->swap_interval == 1);
    free(ps5_current_draw);
    ps5_window_surface = ps5_current_draw = NULL;
    EGLint p[] = {EGL_WIDTH, 65, EGL_HEIGHT, 40, EGL_LARGEST_PBUFFER, EGL_FALSE, EGL_NONE};
    assert(!eglCreatePbufferSurface(d, c, p) && error == EGL_BAD_ALLOC);
    p[5] = EGL_TRUE;
    struct ps5_egl_surface *s = eglCreatePbufferSurface(d, c, p);
    assert(s && s->width == 64 && s->height == 32);
    assert(eglQuerySurface(d, s, EGL_LARGEST_PBUFFER, &v) && v == EGL_TRUE);
    assert(eglQuerySurface(d, s, EGL_RENDER_BUFFER, &v) && v == EGL_BACK_BUFFER);
    free(s);
    p[1] = p[3] = 8;
    limit = 49;
    s = eglCreatePbufferSurface(d, c, p);
    assert(s && s->width == 7 && s->height == 7 && releases == 1);
    free(s);
    limit = 0;
    assert(!eglCreatePbufferSurface(d, c, p) && error == EGL_BAD_ALLOC);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as temp:
    exe = Path(temp) / "egl-surface-attributes"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-I" + str(root / "third_party/mesa-26.2.0/include"),
                    "-x", "c", "-o", str(exe), "-"], input=code, text=True, check=True)
    subprocess.run([str(exe)], check=True)
print("PASS: EGL configuration filters, window intervals and largest pbuffer")
