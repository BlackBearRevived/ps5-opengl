#!/usr/bin/env bash
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

set -euo pipefail

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
source_dir=${1:-"$root/third_party/mesa-26.2.8"}
archive=${2:-"$root/third_party/mesa-26.2.8.tar.xz"}
patch_file=${3:-"$root/toolchain/mesa-ps5.patch"}
printf '%s  %s\n' 58878dbad3a4bf7ec29639f5db8e2905631a52169729282a2f2614adf3cecbcf "$archive" |
    sha256sum --check --status

mapfile -t files < <(sed -n 's|^+++ b/||p' "$patch_file" | sort -u)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
members=()
for file in "${files[@]}"; do members+=("mesa-26.2.8/$file"); done
tar -xJf "$archive" -C "$work" "${members[@]}"
cp -a "$work/mesa-26.2.8" "$work/expected"
patch --batch --forward -p1 -d "$work/expected" < "$patch_file" >/dev/null

for file in "${files[@]}"; do
    current="$source_dir/$file"
    pristine="$work/mesa-26.2.8/$file"
    expected="$work/expected/$file"
    cmp -s "$current" "$expected" && continue
    cmp -s "$current" "$pristine" || {
        printf 'Mesa integration target has unexpected changes: %s\n' "$file" >&2
        diff -u "$expected" "$current" >&2 || true
        exit 1
    }
    cp "$expected" "$current"
done
printf 'Mesa: exact platform patch applied (%u files)\n' "${#files[@]}"
