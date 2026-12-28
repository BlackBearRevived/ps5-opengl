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
