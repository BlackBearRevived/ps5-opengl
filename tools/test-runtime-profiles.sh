#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Link verified native folders for both profiles, without deploying anything.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
normal=${PS5_OPENGL_PREFIX:-"$root/build/sdk/ps5-opengl-gl46"}
out="$root/build/regression-profiles"
control="$out/synchronous-sdk"
stage="$root/build/native-app/PPSA99005"
lib=libps5_opengl_core33.a
gates=(regressions framebuffers timers startup transfers)
mkdir -p "$out"

link_profile() {
    local profile=$1 sdk=$2 runtime=$3 enabled=$4 flag gate
    local config="$runtime/runtime-config.txt"
    (cd "$sdk" && sha256sum --check --strict manifest.sha256 >/dev/null)
    cmp "$runtime/$lib" "$sdk/lib/$lib"
    for flag in DEFERRED_DRAW_BATCH MULTIDRAW_BATCH GPU_PRESENT_BATCH; do
        if [[ "$enabled" == 1 ]]; then
            grep -Fwq -- "-DPS5_$flag=1" "$config" || {
                echo "Missing $flag in $profile" >&2; exit 1;
            }
        elif grep -Fq -- "-DPS5_$flag" "$config"; then
            echo "Unexpected $flag in $profile" >&2; exit 1
        fi
    done
    cp "$config" "$out/$profile-config.txt"
    local links=("${gates[@]}")
    if [[ $enabled == 1 ]] && grep -Fwq -- "-DPS5_DRAW_PROFILE=1" "$config"; then
        links+=(clock showcase_benchmark)
    fi
    for gate in "${links[@]}"; do
        echo "Linking $profile $gate"
        PS5_OPENGL_PREFIX="$sdk" bash tools/build-native-test-app.sh "egl_public_gl46_$gate"
        grep -Fxq "egl_public_gl46_$gate.o" "$stage/selected-test.txt"
        sha256sum "$stage/dist/PPSA99005/eboot.bin" | cut -d' ' -f1 > "$out/$profile-$gate.sha256"
    done
}

# The normal SDK must match the just-built runtime, even after relocation.
link_profile deferred "$normal" "$root/build/core33-native-runtime" 1
PS5_DEFERRED_DRAW_BATCH=0 PS5_MULTIDRAW_BATCH=0 PS5_GPU_PRESENT_BATCH=0 \
    PS5_NATIVE_RUNTIME_DIR="$out/synchronous-runtime" \
    bash toolchain/install-ps5-opengl-gl46.sh "$control"
link_profile synchronous "$control" "$out/synchronous-runtime" 0
cmp "$normal/include/ps5_opengl_display.h" "$control/include/ps5_opengl_display.h"
if [[ -e "$normal/include/ps5_opengl_display_modes.h" || -e "$control/include/ps5_opengl_display_modes.h" ]]; then
    cmp "$normal/include/ps5_opengl_display_modes.h" "$control/include/ps5_opengl_display_modes.h"
fi
if cmp -s "$normal/lib/$lib" "$control/lib/$lib"; then
    echo "Deferred and synchronous archives are identical" >&2
    exit 1
fi
for gate in "${gates[@]}"; do
    if cmp -s "$out/deferred-$gate.sha256" "$out/synchronous-$gate.sha256"; then
        echo "Identical $gate executables across profiles" >&2
        exit 1
    fi
done
echo "Deferred and synchronous gates linked and verified"
