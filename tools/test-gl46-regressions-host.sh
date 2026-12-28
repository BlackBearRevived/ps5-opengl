#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Run the public EGL regression programs against software Mesa.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
out="$root/build/gl46-regressions-host"
mkdir -p "$out"
unset MESA_GL_VERSION_OVERRIDE MESA_GLSL_VERSION_OVERRIDE MESA_EXTENSION_OVERRIDE PS5_TEST_BAD_MIP
export EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe
export LP_NUM_THREADS=2 MESA_SHADER_CACHE_DISABLE=true
for gate in regressions framebuffers condition indirect shadow timers startup transfers; do
    "${CC:-cc}" -std=c11 -O2 -Wall -Wextra -Werror -DHOST_TEST \
        "$root/tests/ps5/egl_public_gl46_$gate.c" -lEGL -lGL -o "$out/$gate"
    "$out/$gate" | tee "$out/$gate.log"
done
grep -Fxq '[ps5-gl-regression] cleanup=1 result=PASS' "$out/regressions.log"
grep -Fxq '[ps5-fbo] PASS' "$out/framebuffers.log"
grep -Fxq '[ps5-condition] result=PASS' "$out/condition.log"
grep -Fxq '[ps5-indirect] result=PASS' "$out/indirect.log"
grep -Fxq '[ps5-timer] result=PASS' "$out/timers.log"
grep -Fxq '[ps5-shadow] result=PASS' "$out/shadow.log"
grep -Fxq '[ps5-startup] result=PASS' "$out/startup.log"
grep -Fxq '[ps5-transfer] result=PASS' "$out/transfers.log"
for level in 3 8 9; do
    log="$out/bad-mip-$level.log"
    if PS5_TEST_BAD_MIP="$level" "$out/transfers" >"$log"; then
        echo "Corrupt mip level $level escaped validation" >&2
        exit 1
    fi
    grep -Fq '[ps5-transfer] mismatch ' "$log"
    grep -Fxq '[ps5-transfer] failed case=mipmap' "$log"
    grep -Fxq '[ps5-transfer] result=FAIL' "$log"
done

# Only this preview requests the GL/GLSL versions used by the showcase.
# The two-frame software check covers the ordered reference, not performance.
(
    cd "$out"
    cc -std=c11 -O2 -Wall -Wextra -Werror -DSHOWCASE_BENCHMARK=1 -DSHOWCASE_SECONDS=30 \
        -DSHOWCASE_WIDTH=512 -DSHOWCASE_HEIGHT=512 -DSHOWCASE_REFRESH=60 \
        -DSHOWCASE_COMPUTE_BLOOM=1 -DSHOWCASE_PARTICLES=4096 -DSHOWCASE_HOST_PREVIEW=2 \
        "$root/examples/core46-showcase/main.c" -o showcase -lm -lEGL -lGL
    for i in 1 2; do
        MESA_GLSL_VERSION_OVERRIDE=460 MESA_GL_VERSION_OVERRIDE=4.6 ./showcase > "showcase-$i.log"
        grep -Fxq '[ps5-gl46-showcase] frames=2 result=PASS' "showcase-$i.log"
        grep -E '^\[ps5-gl46-showcase\] (snapshot|reference) ' "showcase-$i.log" > "showcase-$i.probes"
        test "$(wc -l < "showcase-$i.probes")" -eq 2
    done
    diff -u showcase-1.probes showcase-2.probes
)
