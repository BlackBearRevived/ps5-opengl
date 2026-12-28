#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage a local release-profile SDK or verify a full display-profile reinstall."""

import argparse
import importlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
CONSUMERS = importlib.import_module("check-sdk-consumers")
BUNDLE = importlib.import_module("build-sdk-bundle")
METADATA = importlib.import_module("native-display-metadata")
MODE_SYMBOLS = {"eglGetDisplayModePS5", "eglSetDisplayModePS5", "eglSetDisplayRefreshPS5"}
PROFILES = {"dynamic": (2160, 120, 1), "1080p60": (1080, 60, 0)}


def environment(profile, runtime):
    height, fps, dynamic = PROFILES[profile]
    env = os.environ.copy()
    # A make command-line assignment inherited via MAKEFLAGS takes precedence
    # over the selected environment in the installer's nested build.
    for var in ("MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "GNUMAKEFLAGS"):
        env.pop(var, None)
    env.update(PS5_SCANOUT_HEIGHT=str(height), PS5_SCANOUT_FPS=str(fps),
               PS5_DYNAMIC_SCANOUT=str(dynamic), PS5_NATIVE_RUNTIME_DIR=str(runtime),
               PS5_DRAW_PROFILE="1", PS5_MULTIDRAW_BATCH="1", PS5_DEFERRED_DRAW_BATCH="1",
               PS5_GPU_PRESENT_BATCH="1", PS5_FRAME_SUSPEND="1", PS5_RUNTIME_QUIET="0",
               PS5_DRAW_GPU_TIMESTAMPS="0", PS5_FENCE_PROFILE="0", PS5_COMPUTE_API_TEST="0",
               PS5_ASYNC_NATIVE_PREP="0", PS5_DRAW_BATCH_PROBE="0")
    return env


def verify(prefix, runtime, profile):
    summary = CONSUMERS.verify_manifest(prefix)
    BUNDLE.require_ci_profile(prefix, (runtime / "runtime-config.txt").read_text(), profile)
    library = prefix / "lib/libps5_opengl_core33.a"
    output = subprocess.check_output(["nm", "-g", "--defined-only", library], text=True)
    exports = set(re.findall(r"\b(egl\w+PS5)$", output, re.M)) & MODE_SYMBOLS
    dynamic = profile == "dynamic"
    if exports != (MODE_SYMBOLS if dynamic else set()):
        raise ValueError(f"{profile} runtime mode exports differ from its headers")
    rate = METADATA.sdk_presentation_rate(prefix)
    # Start from the opposite profile, preserving an unrelated title flag.
    before = 1 if dynamic else 1 | METADATA.HFR_FLAGS
    expected = 1 | METADATA.HFR_FLAGS if dynamic else 1
    if METADATA.with_display_profile({"attribute3": before}, rate)["attribute3"] != expected:
        raise ValueError(f"{profile} high-refresh title flags do not match the runtime")
    print(f"{profile} files={summary['files']} mode_exports={len(exports)} "
          f"maximum_hz={rate} manifest={summary['sha256']}", flush=True)
    return summary["sha256"]


def stage(profile):
    revision = subprocess.check_output(["git", "rev-parse", "--short=12", "HEAD"],
                                       text=True, cwd=ROOT).strip()
    parent = BUILD / "sdk"
    parent.mkdir(parents=True, exist_ok=True)
    prefix = Path(tempfile.mkdtemp(prefix=f"gl46-{revision}-{profile}-", dir=parent))
    runtime = BUILD / f"runtime-{profile}"
    subprocess.run(["make", "sdk-gl46", f"PS5_OPENGL_SDK_PREFIX={prefix}"],
                   check=True, cwd=ROOT, env=environment(profile, runtime))
    verify(prefix, runtime, profile)
    print(f"PS5_OPENGL_PREFIX={prefix}")


def check_reinstall(tmp):
    runtime = tmp / "runtime"
    reused = tmp / "reused"

    def install(prefix, profile):
        subprocess.run(["bash", "toolchain/install-ps5-opengl-gl46.sh", prefix],
                       check=True, cwd=ROOT, env=environment(profile, runtime))
        return verify(prefix, runtime, profile)

    dynamic = install(reused, "dynamic")
    fixed = install(tmp / "fixed", "1080p60")
    for name, expected in (("1080p60", fixed), ("dynamic", dynamic)):
        if install(reused, name) != expected:
            raise ValueError(f"{name} reinstall differs from a clean SDK")
        subprocess.run([sys.executable, "tools/check-sdk-consumers.py", "--sdk", reused,
                        "--payload-sdk", os.environ["PS5_PAYLOAD_SDK"],
                        "--example-dir", "examples/core33-triangle", "--registry",
                        "third_party/mesa-26.2.8/src/mesa/glapi/glapi/registry/gl.xml",
                        "--output", tmp / ("consumers-" + name)], check=True, cwd=ROOT)
    print("PASS dynamic → 1080p60 → dynamic installs, manifests, exports, title flags and consumers")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=[*PROFILES, "check-reinstall"])
    action = parser.parse_args().action
    if action == "check-reinstall":
        BUILD.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="sdk-switch-", dir=BUILD) as tmp:
            check_reinstall(Path(tmp))
    else:
        stage(action)


if __name__ == "__main__":
    main()
