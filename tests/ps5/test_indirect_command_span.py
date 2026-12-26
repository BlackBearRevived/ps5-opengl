#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check map bounds and arguments in the PS5-patched Gallium indirect fallback."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
path = "src/gallium/auxiliary/util/u_draw.c"
patch = (root / "toolchain/mesa-ps5.patch").read_text()
hunk, = [s for s in re.split(r"(?m)^(?=diff --git )", patch)
         if s.startswith("diff --git a/" + path + " ")]
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    (work / path).parent.mkdir(parents=True)
    shutil.copyfile(root / "third_party/mesa-26.2.0" / path, work / path)
    # Accept either pristine Mesa or the exact already-applied hunk.
    apply = ["git", "apply", "--no-index", "-C1"]
    options = dict(input=hunk.encode(), cwd=work, capture_output=True)
    if subprocess.run(apply + ["--check"], **options).returncode:
        subprocess.run(apply + ["--check", "--reverse"], check=True, **options)
    else:
        subprocess.run(apply, check=True, **options)
    source = (work / path).read_text()
    draw = source[source.index("void\nutil_draw_indirect("):source.index("void\nutil_draw_multi(")]

driver = (root / "src/gallium/ps5/ps5_screen.c").read_text()
start = driver.index("static bool\nps5_empty_draw(")
empty = driver[start:driver.index("\n}\n", start) + 3]
code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#define PIPE_MAP_READ 1
#define debug_printf(...) ((void)0)
struct pipe_transfer { int unused; };
struct pipe_resource { unsigned width0; uint32_t words[128]; };
struct pipe_draw_info { unsigned index_size, instance_count, start_instance; };
struct pipe_draw_start_count_bias { unsigned start, count; int index_bias; };
struct pipe_draw_indirect_info {
    unsigned draw_count, stride, offset, indirect_draw_count_offset, count_from_stream_output;
    struct pipe_resource *buffer, *indirect_draw_count;
};
struct pipe_context {
    void (*draw_vbo)(struct pipe_context *, struct pipe_draw_info *, unsigned,
                     void *, struct pipe_draw_start_count_bias *, unsigned);
};
""" + empty + r"""
static struct pipe_transfer token;
static struct pipe_resource commands, counter;
static unsigned calls, mapped, active, with_empty, issued;
static uint32_t *pipe_buffer_map_range(struct pipe_context *p, struct pipe_resource *r,
                                      unsigned off, unsigned size, int flags,
                                      struct pipe_transfer **t) {
    assert(p && flags == PIPE_MAP_READ && !active && off + size <= r->width0);
    if (r == &commands) mapped = size;
    *t = &token;
    ++active;
    return &r->words[off/4];
}
static void pipe_buffer_unmap(struct pipe_context *p, struct pipe_transfer *t) {
    assert(p && t == &token && active == 1);
    --active;
}
static void record(struct pipe_context *p, struct pipe_draw_info *info, unsigned id,
                   void *indirect, struct pipe_draw_start_count_bias *d, unsigned n) {
    assert(p && active && id == calls + 7 && !indirect && n == 1);
    if (with_empty) {
        assert(ps5_empty_draw(info, indirect, d, n) == (calls < 2));
        if (!ps5_empty_draw(info, indirect, d, n)) {
            assert(id == 9 && d->count == 5 && info->start_instance == 8);
            ++issued;
        }
        ++calls;
        return;
    }
    assert(!ps5_empty_draw(info, indirect, d, n));
    assert(d->count == 3 + calls && info->instance_count == 4 && d->start == 5);
    assert(d->index_bias == (info->index_size ? -2 : 0) && info->start_instance == 6 + calls);
    ++calls;
}
""" + draw + r"""
int main(void) {
    struct pipe_context pipe = {record};
    counter.width0 = 8;
    for (unsigned indexed = 0; indexed <= 1; ++indexed) {
        struct pipe_draw_info info = {.index_size = indexed ? 4 : 0};
        unsigned size = indexed ? 20 : 16;
        for (unsigned padded = 0; padded <= 2; ++padded) {
            unsigned stride = padded ? 32 * padded : size;
            struct pipe_draw_indirect_info args = {.buffer=&commands, .draw_count=3,
                .stride=padded ? stride : 0, .offset=8, .indirect_draw_count=&counter,
                .indirect_draw_count_offset=4};
            for (unsigned i = 0; i < 3; ++i) {
                uint32_t *w = &commands.words[2 + i * stride/4];
                w[0] = 3+i; w[1] = 4; w[2] = 5; w[3] = (uint32_t)-2; w[3+indexed] = 6+i;
            }
            for (unsigned count = 0; count <= 4; ++count) {
                counter.words[1] = count;
                unsigned actual = count < 3 ? count : 3;
                unsigned span = actual ? (actual-1)*stride + size : 0;
                commands.width0 = args.offset + span;
                calls = mapped = 0;
                util_draw_indirect(&pipe, &info, 7, &args);
                assert(!active && mapped == span && calls == actual);
            }
            args.indirect_draw_count = NULL;
            // Unresolved parameters must reach the decoder, even if its inputs are zero.
            struct pipe_draw_start_count_bias first = {0};
            assert(!ps5_empty_draw(&info, &args, &first, 1));
            assert(!ps5_empty_draw(&info, NULL, &first, 2));
            commands.words[2] = 0;
            commands.words[2 + stride / 4 + 1] = 0;
            calls = mapped = issued = 0;
            with_empty = 1;
            util_draw_indirect(&pipe, &info, 7, &args);
            assert(!active && calls == 3 && issued == 1 && mapped == 2 * stride + size);
            with_empty = 0;
            commands.width0--;
            calls = mapped = 0;
            util_draw_indirect(&pipe, &info, 7, &args);
            assert(!mapped && !calls && !active);
            args.stride = UINT32_MAX - 3;
            util_draw_indirect(&pipe, &info, 7, &args);
            assert(!mapped && !calls && !active);
        }
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as temp:
    exe = Path(temp) / "indirect-span"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-x", "c",
                    "-o", str(exe), "-"], input=code, text=True, check=True)
    subprocess.run([str(exe)], check=True)
print("PASS: indirect command spans, count limits, padding, offsets and draw IDs across empty commands")
