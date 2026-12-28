#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""ASan/UBSan on actual native 1/2/4/8-byte color policy and CPU transfers.

Like test_transfer_staging.py, mock Gallium types and cache/queue operations.
No GPU emulation: descriptors and sRGB conversion need the public format gate.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[2] / "src/gallium/ps5/ps5_screen.c").read_text()


def section(start, end):
    return source[source.index(start):source.index(end)]


code = r'''
#define _GNU_SOURCE
#include <assert.h>
#define PIPE_MAP_UNSYNCHRONIZED (1u<<8)
#define PIPE_MAP_PERSISTENT (1u<<9)
#define PIPE_MAP_FLUSH_EXPLICIT (1u<<6)
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#define PIPE_MAX_TEXTURE_LEVELS 16
#define PS5_DIRECT_ALIGNMENT 0x4000
#define PS5_ENABLE_RENDER_TO_TEXTURE_CANDIDATE 1
#define PS5_ENABLE_DYNAMIC_COLOR_TARGET_CANDIDATE 1
#define PS5_ENABLE_PADDED_FBO_CANDIDATE 1
#define PS5_MAX_COLOR_WIDTH 8192
#define PS5_MAX_COLOR_HEIGHT 8192
#define PS5_RENDER_WIDTH 1920
#define PS5_RENDER_HEIGHT 1080
#define MAX2(a,b) ((a) > (b) ? (a) : (b))
#define MIN2(a,b) ((a)<(b)?(a):(b))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define BITFIELD_BIT(b) (1u << (b))
enum { PIPE_BUFFER, PIPE_TEXTURE_2D, PIPE_TEXTURE_RECT, PIPE_TEXTURE_3D,
       PIPE_TEXTURE_2D_ARRAY };
enum pipe_format { PIPE_FORMAT_R8G8B8A8_UNORM, PIPE_FORMAT_R8G8B8A8_SRGB,
    PIPE_FORMAT_R8_UNORM, PIPE_FORMAT_R8G8_UNORM, PIPE_FORMAT_R16G16B16A16_FLOAT,
    PIPE_FORMAT_Z32_FLOAT, PIPE_FORMAT_Z32_FLOAT_S8X24_UINT };
enum { PIPE_MAP_READ=1, PIPE_MAP_WRITE=2, PIPE_BIND_RENDER_TARGET=4,
    PIPE_BIND_DEPTH_STENCIL=8, PIPE_BIND_SAMPLER_VIEW=16 };
struct pipe_resource { unsigned bind, target, format, width0, height0, depth0,
    array_size, last_level, nr_samples, nr_storage_samples; };
struct pipe_box { int x,y,z,width,height,depth; };
struct pipe_transfer { struct pipe_resource *resource; unsigned level,usage;
    struct pipe_box box; unsigned stride,layer_stride,offset; };
struct pipe_context {
    void *(*texture_map)(struct pipe_context *, struct pipe_resource *, unsigned,
                        unsigned, const struct pipe_box *, struct pipe_transfer **);
    void (*texture_unmap)(struct pipe_context *, struct pipe_transfer *);
};
''' + section("struct ps5_resource {", "struct ps5_vertex_elements {") + r'''
static const struct format_case {
    unsigned format, bpp, tile_w, tile_h, probe_3_5;
} formats[] = {
    {PIPE_FORMAT_R8G8B8A8_UNORM, 4, 128, 128, 0x005c},
    {PIPE_FORMAT_R8G8B8A8_SRGB, 4, 128, 128, 0x005c},
    {PIPE_FORMAT_R8_UNORM, 1, 256, 256, 0x0033},
    {PIPE_FORMAT_R8G8_UNORM, 2, 256, 128, 0x0056},
    {PIPE_FORMAT_R16G16B16A16_FLOAT, 8, 128, 64, 0x1038},
};
static unsigned ps5_texture_format_size(unsigned f) {
    for (unsigned i=0;i<ARRAY_SIZE(formats);++i)
        if (formats[i].format == f) return formats[i].bpp;
    return f == PIPE_FORMAT_Z32_FLOAT_S8X24_UINT ? 8 : 4;
}
static unsigned util_format_get_blocksize(enum pipe_format f) { return ps5_texture_format_size(f); }
static unsigned util_format_get_blockwidth(unsigned f) { (void)f; return 1; }
static unsigned util_format_get_blockheight(unsigned f) { (void)f; return 1; }
static unsigned ps5_texture_level_layers(const struct pipe_resource *r, unsigned l) { assert(!l); return r->array_size; }
/* Disabled capabilities and policy fallback guards live in test_native_color_layout.py. */
static bool ps5_sampled_texture_format(unsigned f) { return f <= PIPE_FORMAT_R16G16B16A16_FLOAT; }
static bool ps5_render_target_format(unsigned f) { return ps5_sampled_texture_format(f); }
static bool ps5_msaa4_color_format(unsigned f) { return ps5_render_target_format(f); }
static unsigned drains, flushes;
static void ps5_draw_batch_drain_buffer(struct pipe_resource *r) { assert(r); ++drains; }
__attribute__((unused)) static void ps5_invalidate_gpu_writes(struct ps5_resource *resource) { (void)resource; }
static const void *flushed;
static size_t flushed_size;
static void ps5_flush_gpu_data(const void *p, size_t n) {
    assert(p && n);
    ++flushes;
    flushed=p;
    flushed_size=n;
}
''' + section("static bool\nps5_linear_sampled_layout(", "static bool\nps5_color_render_target(") + section(
    "static size_t\nps5_tiled_depth_layer_xor(", "static bool\nps5_integer_texture_format(") + section(
    "static size_t\nps5_tiled_color_surface_size(", "static uint32_t\nps5_color_target_info(") + section(
    "static bool\nps5_map_bounds(", "static size_t\nps5_tiled_color_msaa4_offset(") + section(
    "static size_t\nps5_tiled_color_msaa4_offset(", "static unsigned\nps5_tiled_rgba8_width(") + section(
    "static unsigned\nps5_tiled_rgba8_width(", "static unsigned\nps5_surface_width(") + section(
    "static bool\nps5_transfer_alloc_staging(", "static void\nps5_blit_scissor_bounds(") + section(
    "static void\nps5_texture_subdata(", "static void\nps5_mip_color_row(") + r'''
static void check(const struct format_case *test, unsigned w, unsigned h) {
    const unsigned format=test->format, bpp=test->bpp, stride=w*bpp+12;
    struct ps5_resource r={.base={.target=PIPE_TEXTURE_2D,.format=format,
        .width0=w,.height0=h,.depth0=1,.array_size=1,
        .bind=PIPE_BIND_RENDER_TARGET|PIPE_BIND_SAMPLER_VIEW},
        .level_stride={w*bpp},.layer_stride=(size_t)w*h*bpp,.size=(size_t)w*h*bpp};
    assert(!ps5_linear_sampled_layout(&r.base));
    r.allocation_size=ps5_tiled_color_surface_size(format,w,h);
    const unsigned tiles_x=(w+test->tile_w-1)/test->tile_w;
    /* Fixed format geometry and coordinate probes are independent of the
     * driver's size/offset helpers. RGBA16F also XORs odd tile rows by 0x800. */
    assert(r.allocation_size == (size_t)tiles_x*((h+test->tile_h-1)/test->tile_h)*65536);
    assert(ps5_tiled_color_offset(format,0,0,w,0) == 0);
    assert(ps5_tiled_color_offset(format,1,0,w,0) == bpp);
    assert(ps5_tiled_color_offset(format,0,1,w,0) == 0x10);
    assert(ps5_tiled_color_offset(format,3,5,w,0) == test->probe_3_5);
    assert(ps5_tiled_color_offset(format,test->tile_w,0,w,0) == 65536);
    assert(ps5_tiled_color_offset(format,0,test->tile_h,w,0) ==
           (size_t)tiles_x*65536+(bpp == 8 ? 0x800 : 0));
    assert(ps5_tiled_color_offset(format,0,2*test->tile_h,w,0) == (size_t)2*tiles_x*65536);
    r.data=malloc(r.allocation_size);
    uint8_t *expected=malloc(r.allocation_size), *seen=calloc(1,r.allocation_size);
    uint8_t *upload=malloc((size_t)stride*h);
    assert(r.data && expected && seen && upload);
    memset(r.data,0xa5,r.allocation_size); memset(expected,0xa5,r.allocation_size);
    memset(upload,0x17,(size_t)stride*h);
    for (unsigned y=0;y<h;++y) for (unsigned x=0;x<w;++x) {
        size_t offset=ps5_tiled_color_offset(format,x,y,w,0);
        assert(offset+bpp<=r.allocation_size && !(offset%bpp));
        assert(offset/65536 == (size_t)(y/test->tile_h)*tiles_x+x/test->tile_w);
        /* A byte bitmap proves injectivity without assuming RGBA8 addressing;
         * whole-allocation comparisons below protect all unseen padding. */
        for (unsigned c=0;c<bpp;++c) {
            assert(!seen[offset+c]); seen[offset+c]=1;
            upload[y*stride+x*bpp+c]=(uint8_t)(x*37+y*13+c*59+(x>>8)*17+(y>>8)*23);
            expected[offset+c]=upload[y*stride+x*bpp+c];
        }
    }
    struct pipe_context ctx={ps5_transfer_map,ps5_transfer_unmap};
    struct pipe_box box={0,0,0,(int)w,(int)h,1};
    drains=flushes=0;
    ps5_texture_subdata(&ctx,&r.base,0,0,&box,upload,stride,(size_t)stride*h);
    assert(drains==2 && flushes==1 && !memcmp(r.data,expected,r.allocation_size));
    struct pipe_transfer *t=NULL;
    for (int i=0;i<3;i++) {
        const unsigned x=i==0 ? 0 : i==1 ? w/2 : w-1;
        const unsigned y=i==0 ? 0 : i==1 ? h/2 : h-1;
        struct pipe_box probe={x,y,0,1,1,1};
        const size_t offset=ps5_tiled_color_offset(format,x,y,w,0);
        drains=flushes=0;
        uint8_t *single=ps5_transfer_map(&ctx,&r.base,0,PIPE_MAP_READ,&probe,&t);
        assert(single && t && t->stride==bpp && t->layer_stride==bpp);
        assert(drains==1 && flushes==1 && flushed==r.data+offset && flushed_size==bpp);
        assert(!memcmp(single,upload+(size_t)y*stride+x*bpp,bpp));
        ps5_transfer_unmap(&ctx,t);
        assert(flushes==1);
        size_t allocation=r.allocation_size;
        r.allocation_size=offset+bpp-1;
        flushes=0;
        assert(!ps5_transfer_map(&ctx,&r.base,0,PIPE_MAP_READ,&probe,&t) && !t);
        assert(!flushes);
        r.allocation_size=allocation;
    }
    flushes=0;
    uint8_t *p=ps5_transfer_map(&ctx,&r.base,0,PIPE_MAP_READ,&box,&t);
    assert(flushes==1 && flushed==r.data);
    assert(flushed_size==(w==1 && h==1 ? bpp : r.allocation_size));
    assert(p && t && t->stride==w*bpp && t->layer_stride==w*h*bpp);
    assert(!!((struct ps5_transfer *)t)->staging_mapping_size == (r.size>=65536));
    for (unsigned y=0;y<h;++y) assert(!memcmp(p+y*t->stride,upload+y*stride,w*bpp));
    ps5_transfer_unmap(&ctx,t);
    assert(!memcmp(r.data,expected,r.allocation_size)); /* Read-only maps preserve padding. */
    box=(struct pipe_box){w>test->tile_w ? (int)test->tile_w-3 : 0,
                         h>test->tile_h ? (int)test->tile_h-2 : 0,0,
                         w>test->tile_w ? 4 : (int)w,h>test->tile_h ? 3 : (int)h,1};
    p=ps5_transfer_map(&ctx,&r.base,0,PIPE_MAP_READ|PIPE_MAP_WRITE,&box,&t);
    assert(p && t);
    for (unsigned y=0;y<(unsigned)box.height;++y) for (unsigned x=0;x<(unsigned)box.width;++x) {
        size_t offset=ps5_tiled_color_offset(format,x+box.x,y+box.y,w,0);
        for (unsigned c=0;c<bpp;++c) {
            assert(p[y*t->stride+x*bpp+c]==expected[offset+c]);
            p[y*t->stride+x*bpp+c]^=0x7d; expected[offset+c]^=0x7d;
        }
    }
    ps5_transfer_unmap(&ctx,t);
    assert(!memcmp(r.data,expected,r.allocation_size)); /* Odd subrect and all untouched bytes. */
    for (unsigned bad=0;bad<4;++bad) {
        struct pipe_box b=box;
        if (bad==0) b.x=-1;
        if (bad==1) b.z=1;
        if (bad==2) b.depth=2;
        t=(struct pipe_transfer *)&r;
        assert(!ps5_transfer_map(&ctx,&r.base,bad==3 ? 1 : 0,PIPE_MAP_READ,&b,&t) && !t);
        assert(!memcmp(r.data,expected,r.allocation_size));
    }
    /* Bound failure after scratch allocation must release it and clear output. */
    if (r.size>1) { /* A 1x1 R8 image cannot be shortened to a positive allocation. */
        size_t allocation=r.allocation_size;
        box=(struct pipe_box){0,0,0,(int)w,(int)h,1};
        r.allocation_size=1; t=(struct pipe_transfer *)&r;
        assert(!ps5_transfer_map(&ctx,&r.base,0,PIPE_MAP_READ,&box,&t) && !t);
        r.allocation_size=allocation;
    }
    assert(!memcmp(r.data,expected,r.allocation_size));
    free(upload); free(seen); free(expected); free(r.data);
}
static void check_layers(void) {
    enum { W = 389, H = 263, S = W*4+13 };
    struct ps5_resource r = {.base={.width0=W,.height0=H,.format=PIPE_FORMAT_R8G8B8A8_UNORM}};
    r.layer_stride=ps5_tiled_color_surface_size(r.base.format,W,H);
    r.allocation_size=16*r.layer_stride;
    r.data=malloc(r.allocation_size);
    uint8_t *out=malloc(S*H);
    assert(r.data && out);
    for (size_t i=0;i<r.allocation_size;i++)
        r.data[i]=(i^(i>>5)^(i>>9)^(i>>15)^(i>>20))&255;
    for (int layer=0;layer<16;layer++) for (int start=0;start<4;start++)
        for (int tail=0;tail<4;tail++) {
            struct pipe_box box={123+start,119,layer,255-tail,137,1};
            memset(out,0x5a,S*H);
            assert(ps5_read_tiled_color(&r,&box,4,out,S));
            for (int y=0;y<box.height;y++) {
                for (int x=0;x<box.width;x++) {
                    size_t offset=(size_t)layer*r.layer_stride+
                        ps5_tiled_color_offset(r.base.format,x+box.x,y+box.y,W,layer);
                    assert(!memcmp(out+y*S+x*4,r.data+offset,4));
                }
                for(int i=box.width*4;i<S;i++) assert(out[y*S+i]==0x5a);
            }
            assert(out[box.height*S]==0x5a);
        }
    for (int layer=0;layer<16;++layer) {
        struct pipe_box probe={128,129,layer,1,1,1};
        size_t offset=(size_t)layer*r.layer_stride+
            ps5_tiled_color_offset(r.base.format,128,129,W,layer);
        memset(out,0x5a,8);
        flushes=0;
        assert(ps5_read_tiled_color(&r,&probe,4,out,S));
        assert(flushes==1 && flushed==r.data+offset && flushed_size==4);
        assert(!memcmp(out,r.data+offset,4) && out[4]==0x5a);
    }
    struct pipe_box bad={0,0,16,W,H,1};
    assert(!ps5_read_tiled_color(&r,&bad,4,out,S));
    free(out);free(r.data);
}
#ifdef PS5_READBACK_BENCHMARK
#include <inttypes.h>
#include <time.h>

static uint64_t now_ns(void) {
    struct timespec ts;
    assert(clock_gettime(CLOCK_MONOTONIC, &ts) == 0);
    return (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

/* The original transfer_map loop, with the same bounds checks. */
static bool scalar_read(const struct ps5_resource *r, const struct pipe_box *box,
                        unsigned size, uint8_t *out, size_t stride) {
    const size_t base = (size_t)box->z * r->layer_stride;
    for (unsigned y = 0; y < (unsigned)box->height; ++y) {
        for (unsigned x = 0; x < (unsigned)box->width; ++x) {
            size_t offset = base + ps5_tiled_color_offset(
                r->base.format, box->x + x, box->y + y, ps5_tiled_rgba8_width(r), box->z);
            if (offset > r->allocation_size || r->allocation_size - offset < size)
                return false;
            memcpy(out + y * stride + x * size, r->data + offset, size);
        }
    }
    return true;
}

static int compare_ns(const void *a, const void *b) {
    const uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

static void benchmark(unsigned w, unsigned h, bool inset) {
    enum { WARMUP = 2, SAMPLES = 21 };
    struct ps5_resource r = {.base={.width0=w,.height0=h,.format=PIPE_FORMAT_R8G8B8A8_UNORM}};
    r.layer_stride = r.allocation_size = ps5_tiled_color_surface_size(r.base.format, w, h);
    r.data = malloc(r.allocation_size);
    const size_t stride = (size_t)w * 4;
    uint8_t *dst[2] = {calloc(h, stride), calloc(h, stride)};
    assert(r.data && dst[0] && dst[1]);
    for (size_t i = 0; i < r.allocation_size; ++i)
        r.data[i] = (uint8_t)(i ^ (i >> 9) ^ (i >> 13) ^ (i >> 22));
    const struct pipe_box box = {inset ? 3 : 0, inset ? 7 : 0, 0,
                                 inset ? w - 9 : w, inset ? h - 11 : h, 1};
    uint64_t ns[2][SAMPLES];
    /* Keep both copies out of line and alternate which one runs first. */
    bool (*volatile read_fn[2])(const struct ps5_resource *, const struct pipe_box *,
                                unsigned, uint8_t *, size_t) = {scalar_read, ps5_read_tiled_color};
    for (unsigned i = 0; i < WARMUP + SAMPLES; ++i) {
        for (unsigned j = 0; j < 2; ++j) {
            unsigned k = (i & 1) ^ j;
            uint64_t t = now_ns();
            assert(read_fn[k](&r, &box, 4, dst[k], stride));
            uint64_t elapsed = now_ns() - t;
            if (i >= WARMUP)
                ns[k][i - WARMUP] = elapsed;
        }
        assert(!memcmp(dst[0], dst[1], h * stride));
    }
    for (unsigned k = 0; k < 2; ++k)
        qsort(ns[k], SAMPLES, sizeof(ns[k][0]), compare_ns);
    const unsigned p50 = SAMPLES / 2, p95 = (95 * SAMPLES + 99) / 100 - 1;
    printf("w=%u h=%u inset=%d scalar_p50_ns=%" PRIu64 " current_p50_ns=%" PRIu64
           " scalar_p95_ns=%" PRIu64 " current_p95_ns=%" PRIu64 " identical=1\n",
           w, h, inset, ns[0][p50], ns[1][p50], ns[0][p95], ns[1][p95]);
    free(dst[1]);
    free(dst[0]);
    free(r.data);
}

int main(void) {
    benchmark(1, 1, false);
    benchmark(31, 8, false);
    benchmark(32, 8, false);
    benchmark(127, 127, false);
    benchmark(129, 129, false);
    benchmark(512, 256, false);
    benchmark(512, 256, true);
    benchmark(1920, 1080, false);
    benchmark(3840, 2160, true);
}
#else
int main(void) {
    check_layers();
    for (unsigned f=0;f<ARRAY_SIZE(formats);++f) {
        const unsigned tw=formats[f].tile_w, th=formats[f].tile_h;
        const unsigned sizes[][2]={{1,1},{63,65},{127,129},{tw-1,th-1},{tw,th},
            {tw+1,th+1},{2*tw+1,2*th+3},{8192,3},{3,8192}};
        for (unsigned i=0;i<ARRAY_SIZE(sizes);++i) check(&formats[f],sizes[i][0],sizes[i][1]);
    }
    puts("PASS: 45 actual RGBA8/sRGB/R8/RG8/RGBA16F tiled map/unmap/subdata cases, "
         "1/2/4/8-byte unique addresses, tile probes, padding, bounds and heap/mmap scratch");
}
#endif
'''

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--benchmark", action="store_true",
                    help="also compare optimized host readback with the previous scalar loop")
args = parser.parse_args()
with tempfile.TemporaryDirectory() as directory:
    executable = str(Path(directory) / "native-srgb-transfer")

    def compile_and_run(*flags):
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", *flags, "-x", "c", "-o", executable, "-"],
                       input=code, text=True, check=True)
        subprocess.run([executable], check=True)

    compile_and_run("-O1", "-fsanitize=address,undefined", "-g", "-fno-pie", "-no-pie")
    if args.benchmark:
        compile_and_run("-O3", "-DPS5_READBACK_BENCHMARK")
