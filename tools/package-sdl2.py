#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage a standalone SDL2 companion for one verified SDK."""
import argparse
import importlib
import json
from pathlib import Path
import re

bundle = importlib.import_module("build-sdk-bundle")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--native-build", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", args.version):
        parser.error("invalid SDK version")
    sdk, native = args.sdk.absolute(), args.native_build.absolute()
    builder = bundle.sdl_builder()
    identity = builder.verify_sdk(sdk)
    checked = bundle.verify_sdl(native, sdk, identity["sdk_manifest_sha256"],
                                identity["sdk_runtime_sha256"])
    inputs = {p.name: bundle.digest(p) for p in builder.HERE.iterdir() if p.is_file()}
    if inputs != checked[0]["integration_inputs"]:
        parser.error("SDL build differs from this integration")
    stage = args.destination.resolve() / ("ps5-opengl-sdl2-" + args.version)
    if any(stage.is_relative_to(root) for root in (native, sdk)):
        parser.error("output overlaps build inputs")
    stage.mkdir(parents=True)
    provenance = bundle.copy_sdl(native, stage, checked, "0")
    provenance["sdk_version"] = args.version
    (stage / "provenance.json").write_text(json.dumps(provenance, indent=2, sort_keys=True) + "\n")
    print(bundle.archive_bundle(stage, "0")[0])


if __name__ == "__main__":
    main()
