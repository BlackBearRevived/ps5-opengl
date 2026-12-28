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


driver = (root / "src/gallium/ps5/ps5_screen.c").read_text()


def driver_fn(name):
    start = driver.index("\n" + name + "(")
    return driver[driver.rindex("\n", 0, start) + 1:driver.index("\n}", start) + 2]


header = (root / "src/gallium/ps5/ps5_screen.h").read_text()
start = header.index("struct ps5_pbuffer_limits {")
limits = header[start:header.index("};", start) + 2]
tiled = "\n".join(driver_fn(name) for name in (
    "ps5_tiled_surface_size", "ps5_tiled_stencil_surface_size",
    "ps5_pbuffer_blocks", "ps5_pbuffer_stencil"))
bounds = "\n".join(line for line in driver.splitlines()
                   if line.startswith(("#define PS5_PBUFFER_TILE ", "#define PS5_RENDER_ALIGNMENT ")))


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
#ifdef TEST_TILED
#define PS5_EGL_WIDTH 3840
#define PS5_EGL_HEIGHT 2160
#else
#define PS5_EGL_WIDTH 64
#define PS5_EGL_HEIGHT 32
#endif
#define PIPE_TEXTURE_2D 1
enum pipe_format { PIPE_FORMAT_R8G8B8A8_UNORM = 1 };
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
#define PS5_ENABLE_DYNAMIC_COLOR_TARGET_CANDIDATE 1
#define PS5_ENABLE_DYNAMIC_DEPTH_TARGET_CANDIDATE 1
#define PS5_STENCIL_TARGET_BYTES 0
#define PS5_SCANOUT_BYTES 0x2000000u
#define PS5_SCANOUT_ALIGNMENT 0x200000u
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
""" + limits + r"""
#ifdef TEST_TILED
""" + bounds + "\n" + tiled + r"""
static int attempts, acquired, stencil_limit, plane_limit;
static int plane(int w, int h) {
    int tiles = ((w + 127) / 128) * ((h + 127) / 128);
    return (tiles + 31) / 32 * 32;
}
static int stencil(int w, int h) {
    return ((w + 255) / 256) * ((h + 255) / 256);
}
static int required(int w, int h) {
    return 2 * plane(w, h) + stencil(w, h);
}
static bool fits(int w, int h, int budget) {
    return required(w, h) <= budget && plane(w, h) <= plane_limit &&
           stencil(w, h) <= stencil_limit;
}
#else
// Model linear, pixel-granular storage for the original small-surface controls.
#define PS5_PBUFFER_TILE 1
#define PS5_RENDER_ALIGNMENT 1
static unsigned ps5_pbuffer_blocks(int w, int h) { (void)w; (void)h; return 0; }
static size_t ps5_pbuffer_stencil(int w, int h) { return (size_t)w * h; }
#endif
""" + driver_fn("ps5_next_pbuffer_size") + r"""
static int error, releases, limit = 2048;
static struct pipe_resource color, depth;
struct screen { struct pipe_resource *(*resource_create)(struct screen *, struct pipe_resource *); };
static struct pipe_resource *create(struct screen *s, struct pipe_resource *r) {
    (void)s;
    assert(r->width0 > 0 && r->height0 > 0);
#ifdef TEST_TILED
    assert(acquired == releases);
    ++attempts;
    if (plane(r->width0, r->height0) > limit ||
        plane(r->width0, r->height0) > plane_limit)
        return NULL;
    ++acquired;
#endif
    return &color;
}
static struct screen screen = {create};
static struct { struct screen *screen; struct pipe_resource *scanout[2]; } ps5_display = {&screen, {&color, &color}};
static struct pipe_resource *ps5_create_depth_stencil(int w, int h) {
#ifdef TEST_TILED
    return fits(w, h, limit) ? &depth : NULL;
#else
    return w*h <= limit ? &depth : NULL;
#endif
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
#ifndef TEST_TILED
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
    assert(s && s->width == 7 && s->height == 7 && releases == 2);
    free(s);
    limit = 0;
    assert(!eglCreatePbufferSurface(d, c, p) && error == EGL_BAD_ALLOC);
    return 0;
}
#else
static unsigned best_area(int width, int height, int budget)
{
    // The independent allocator rounds 4-byte color and depth planes to 2 MiB
    // after tiling and allocates stencil in 64 KiB units.
    unsigned best = 0;
    for (int y = 1; y <= (height + 127) / 128; ++y) {
        for (int x = 1; x <= (width + 127) / 128; ++x) {
            int w = x * 128 < width ? x * 128 : width;
            int h = y * 128 < height ? y * 128 : height;
            if (fits(w, h, budget) && (unsigned)(w*h) > best)
                best = w*h;
        }
    }
    return best;
}

static void check_size(EGLDisplay d, EGLConfig config, int w, int h, int largest)
{
    EGLint p[] = {EGL_WIDTH, w, EGL_HEIGHT, h, EGL_LARGEST_PBUFFER, largest, EGL_NONE};
    error = attempts = acquired = releases = 0;
    struct ps5_egl_surface *s = eglCreatePbufferSurface(d, config, p);
    unsigned best = best_area(w, h, limit);
    if (!largest && best != (unsigned)(w*h))
        best = 0;
    assert(attempts > 0 && attempts <= (largest ? ((w+127)/128)*((h+127)/128) : 1));
    assert(acquired == releases + (s != NULL));
    assert((s != NULL) == (best != 0));
    if (s) {
        EGLint x = 0, y = 0, flag = -1;
        assert(!error && s->targets[0] == &color && s->depth_stencil == &depth);
        assert(eglQuerySurface(d, s, EGL_WIDTH, &x) && x > 0 && x <= w);
        assert(eglQuerySurface(d, s, EGL_HEIGHT, &y) && y > 0 && y <= h);
        assert(eglQuerySurface(d, s, EGL_LARGEST_PBUFFER, &flag) && flag == largest);
        assert((unsigned)(x*y) == best && fits(x, y, limit));
        if (limit + 1 == required(w, h))
            printf("%dx%d -> %dx%d at %d blocks, %d attempts\n", w,h,x,y,limit,attempts);
        free(s);
    } else {
        assert(error == EGL_BAD_ALLOC);
    }
}

int main(void)
{
    EGLDisplay d = &ps5_display;
    EGLConfig config;
    EGLint n, attrs[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_NONE};
    assert(eglChooseConfig(d, attrs, &config, 1, &n) && n == 1);
    const int sizes[][2] = {
        {1, 1}, {7, 8}, {127, 129}, {256, 257}, {512, 512}, {1024, 128},
        {1920, 1080}, {2560, 1440}, {3840, 2160}, {3840, 16}, {913, 641},
        {3623, 1452}, {3226, 1814}, {3487, 916}
    };
    unsigned checked = 0;
    for (unsigned i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i) {
        const int w = sizes[i][0], h = sizes[i][1];
        stencil_limit = stencil(w, h);
        plane_limit = plane(w, h);
        for (limit = 0; limit <= required(w, h); ++limit) {
            check_size(d, config, w, h, EGL_FALSE);
            check_size(d, config, w, h, EGL_TRUE);
            checked += 2;
        }
        // One segment may be too large even when there is enough total space.
        for (plane_limit = 0; plane_limit <= plane(w, h); plane_limit += 32) {
            for (stencil_limit = 0; stencil_limit <= stencil(w, h); ++stencil_limit) {
                check_size(d, config, w, h, EGL_TRUE);
                ++checked;
            }
        }
    }
    printf("PASS: %u tiled pbuffer pressure cases\n", checked);
    return 0;
}
#endif
"""
with tempfile.TemporaryDirectory() as temp:
    exe = Path(temp) / "egl-surface-attributes"
    for layout in ([], ["-DTEST_TILED"]):
        subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", *layout,
                        "-I" + str(root / "third_party/mesa-26.2.8/include"),
                        "-x", "c", "-o", str(exe), "-"], input=code, text=True, check=True)
        subprocess.run([str(exe)], check=True, timeout=15)
print("PASS: EGL configuration filters, window intervals and largest pbuffer")
