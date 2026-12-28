#!/usr/bin/env bash
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

# Verify that the tested Mesa tree is exactly the release archive plus our patch.
set -euo pipefail
export LC_ALL=C
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
archive="$root/third_party/mesa-26.2.8.tar.xz"
patch_file="$root/toolchain/mesa-ps5.patch"
printf '%s  %s\n' 58878dbad3a4bf7ec29639f5db8e2905631a52169729282a2f2614adf3cecbcf "$archive" | sha256sum --check --status
mapfile -t patched < <(sed -n 's|^+++ b/||p' "$patch_file" | sort -u)
differences=$(tar --compare -Jf "$archive" -C "$root/third_party" 2>&1) || test "$?" = 1
while IFS= read -r line; do
    case "$line" in
        ''|*': Mod time differs'|*': Mode differs'|*': Uid differs'|*': Gid differs') continue ;;
        'mesa-26.2.8/'*': Size differs'|'mesa-26.2.8/'*': Contents differ')
            path=${line%%: *}
            path=${path#mesa-26.2.8/}
            printf '%s\n' "${patched[@]}" | grep -qxF "$path" || {
                printf 'Unrecorded Mesa change: %s\n' "$path" >&2
                exit 1
            }
            ;;
        *) printf 'Unexpected Mesa tree difference: %s\n' "$line" >&2; exit 1 ;;
    esac
done <<< "$differences"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
members=()
for path in "${patched[@]}"; do members+=("mesa-26.2.8/$path"); done
tar -xJf "$archive" -C "$work" "${members[@]}"
cp -a "$work/mesa-26.2.8" "$work/mixed"
bash "$root/toolchain/apply-mesa-ps5-patch.sh" "$work/mesa-26.2.8" "$archive" "$patch_file" >/dev/null
for index in "${!patched[@]}"; do
    path=${patched[$index]}
    if (( index % 2 )); then cp "$work/mesa-26.2.8/$path" "$work/mixed/$path"; fi
done
bash "$root/toolchain/apply-mesa-ps5-patch.sh" "$work/mixed" "$archive" "$patch_file" >/dev/null
for path in "${patched[@]}"; do
    cmp "$work/mesa-26.2.8/$path" "$work/mixed/$path"
    cmp "$work/mesa-26.2.8/$path" "$root/third_party/mesa-26.2.8/$path"
done
# Both the NIR intrinsic numbering and the opcode definitions cross
# the serialization boundary between the frontend and PSBC.
for table in nir_intrinsics.py nir_opcodes.py; do
    cmp "$root/third_party/mesa-26.2.8/src/compiler/nir/$table" \
        "$root/third_party/opengnm-psbc/src/compiler/nir/$table"
done
printf 'mesa-patch-sources: PASS (%u patched files; other archived sources unchanged)\n' "${#patched[@]}"
