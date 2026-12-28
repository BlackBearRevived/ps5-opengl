#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the driver's normalized mip rows with one-pixel Mesa conversions."""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
psbc = root / 'third_party/opengnm-psbc'
source = (root / 'src/gallium/ps5/ps5_screen.c').read_text()
row = re.search(r'static void\nps5_mip_color_row\(.*?\n\}\n', source, re.S).group()
code = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "util/format/u_format.h"
''' + row + r'''
static void scalar(enum pipe_format format, unsigned bytes, const uint8_t *top,
                   const uint8_t *bottom, uint8_t *dst, unsigned width)
{
    for (unsigned x=0; x<width; ++x) {
        float sum[4] = {0};
        for (unsigned y=0; y<2; ++y) {
            for (unsigned i=0; i<2; ++i) {
                float value[4];
                util_format_unpack_rgba(format, value, (y ? bottom : top)+bytes*(2*x+i), 1);
                for (unsigned c=0; c<4; ++c) sum[c]+=value[c];
            }
        }
        for (unsigned c=0; c<4; ++c) sum[c]/=4;
        util_format_pack_rgba(format, dst+bytes*x, sum, 1);
    }
}

int main(void)
{
    const enum pipe_format formats[] = {
        PIPE_FORMAT_R8G8B8A8_UNORM, PIPE_FORMAT_B8G8R8A8_UNORM, PIPE_FORMAT_R8G8B8A8_SRGB,
        PIPE_FORMAT_R8_UNORM, PIPE_FORMAT_R8G8_UNORM
    };
    enum { MAX_WIDTH = 257, ROW = MAX_WIDTH * 8 };
    uint8_t top[ROW], bottom[ROW], expected[ROW/2+32], result[ROW/2+32];
    uint32_t state=123;
    for (unsigned pass=0; pass<8; ++pass) {
        for (unsigned i=0; i<ROW; ++i) {
            state = 1664525*state + 1013904223u;
            top[i] = pass ? state >> 24 : i;
            state = 1664525*state + 1013904223u;
            bottom[i] = pass ? state >> 24 : 255-i;
        }
        for (unsigned n=0; n<ARRAY_SIZE(formats); ++n) {
            enum pipe_format f = formats[n];
            unsigned bytes = util_format_get_blocksize(f);
            for (unsigned width=1; width<=MAX_WIDTH; ++width) {
                /* End each source at the array boundary and guard the output. */
                size_t offset = ROW - 2 * width * bytes;
                memset(result, 0xa5, sizeof(result));
                memset(expected, 0xa5, sizeof(expected));
                scalar(f, bytes, top+offset, bottom+offset, expected+16, width);
                ps5_mip_color_row(f, bytes, top+offset, bottom+offset, result+16, width);
                assert(!memcmp(result, expected, sizeof(result)));
            }
        }
    }
}
'''
with tempfile.TemporaryDirectory() as out:
    obj, exe = Path(out) / 'rows.o', Path(out) / 'rows'
    subprocess.run(['clang-18', '-std=gnu11', '-O3', '-Wall', '-Werror', '-DHAVE_ENDIAN_H=1',
                    '-DHAVE_FUNC_ATTRIBUTE_PACKED=1', '-DHAVE_PTHREAD=1', '-DHAVE_STRUCT_TIMESPEC=1',
                    '-D_GNU_SOURCE', '-I', str(psbc / 'include/mesa'), '-I', str(psbc / 'include'),
                    '-I', str(psbc / 'src'), '-I', str(psbc / 'libpsbc'),
                    '-x', 'c', '-c', '-o', obj, '-'], input=code, text=True, check=True)
    subprocess.run(['g++', '-o', exe, obj, str(psbc / 'libpsbc.a'), '-pthread', '-lm'], check=True)
    subprocess.run([exe], check=True)
print("PASS: exact scalar Mesa mip bytes for five normalized formats, 257 row widths and eight inputs")
