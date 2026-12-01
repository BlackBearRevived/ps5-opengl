#!/usr/bin/env bash
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

# Checks out the pinned native-app boilerplate (dependencies.json) below build/
# with its native toolchain, and prints its path. Reused when already present.

set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
template="$root/build/native-app-boilerplate"
read -r url revision payload_version payload_hash zlib_version zlib_hash < <(python3 -c 'import json, sys
pin = json.load(open(sys.argv[1]))["native_boilerplate"]
print(pin["url"], pin["revision"], pin["payload_sdk"], pin["payload_sdk_archive_sha256"],
      pin["zlib_version"], pin["zlib_archive_sha256"])' "$root/dependencies.json")

stage_archive() (
    local name=$1 hash=$2 url=$3 path=$4 source=${5:-} download
    if [[ -f $path ]] && printf '%s  %s\n' "$hash" "$path" | sha256sum --check --strict --status; then
        return
    fi
    mkdir -p -- "$(dirname -- "$path")"
    download=$(mktemp "$path.download.XXXXXX")
    trap 'rm -f -- "$download"' EXIT
    if [[ -n $source ]]; then
        cp -- "$source" "$download"
    else
        echo "Fetching $name from $url" >&2
        curl --fail --show-error --silent --location --retry 3 --max-time 120 \
            --output "$download" "$url"
    fi
    if ! printf '%s  %s\n' "$hash" "$download" | sha256sum --check --strict --status; then
        echo "SHA-256 mismatch while staging $name" >&2
        exit 1
    fi
    mv -f -- "$download" "$path"
)

if [[ ! -d $template/.git ]]; then
    rm -rf -- "$template"
    git clone --quiet "$url" "$template" >&2
elif [[ $(git -C "$template" remote get-url origin) != "$url" ]]; then
    git -C "$template" remote set-url origin "$url"
fi
if [[ $(git -C "$template" rev-parse HEAD) != "$revision" ]]; then
    if ! git -C "$template" cat-file -e "$revision^{commit}" 2>/dev/null; then
        git -C "$template" fetch --quiet origin "$revision" >&2
    fi
    git -C "$template" checkout --quiet "$revision" >&2
fi
[[ $(git -C "$template" rev-parse HEAD) == "$revision" ]]
cache="$template/.deps/native"
# The pinned template fetches zlib from zlib.net. Seed its archive from the
# official GitHub release so a fresh builder gets the exact same bytes.
if [[ ! -x $cache/ps5-payload-sdk/bin/prospero-clang ||
      ! -f $cache/zlib/root/.source-version ||
      $(<"$cache/zlib/root/.source-version") != "$zlib_version" ||
      ! -s $cache/zlib/root/usr/include/zlib.h ||
      ! -s $cache/zlib/root/usr/lib/libz.a ]]; then
    stage_archive "PS5 Payload SDK $payload_version" "$payload_hash" \
        "https://github.com/ps5-payload-dev/sdk/releases/download/$payload_version/ps5-payload-sdk.zip" \
        "$cache/ps5-payload-sdk.zip" "${PS5_PAYLOAD_SDK_ARCHIVE:-}"
    stage_archive "zlib $zlib_version" "$zlib_hash" \
        "https://github.com/madler/zlib/releases/download/v$zlib_version/zlib-$zlib_version.tar.gz" \
        "$cache/zlib/zlib-$zlib_version.tar.gz"
    (cd "$template" && bash tools/setup-native-dependencies.sh >&2)
fi
printf '%s\n' "$template"
