#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Compare the outputs of two fresh handoff builds made on the same host."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def capture(root, private):
    compiler = root / "third_party/opengnm-psbc"
    archive = compiler / "libpsbc.a"
    stage = root / "build/mesa-host-frontend" / ("handoff-private" if private else "handoff")
    inputs = json.loads((stage / "inputs.json").read_text())
    if digest(archive) != inputs["psbc_sha256"]:
        raise ValueError(f"rebuild the handoff for {archive}")
    for name, expected in inputs["harness_sha256"].items():
        if digest(root / "tests/ps5/glsl_handoff" / name) != expected:
            raise ValueError(f"stale handoff input {name}")
    driver = (root / "src/gallium/ps5/ps5_screen.c").read_text().encode()
    if hashlib.sha256(driver).hexdigest() != inputs["driver_sha256"]:
        raise ValueError(f"stale driver preparation in {stage}")

    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        for i in range(3):
            for suffix in (".nir", ".comp", "-ssbo.txt"):
                shutil.copyfile(stage / f"fixture-{i}{suffix}", work / f"fixture-{i}{suffix}")
        subprocess.run(["cc", "-std=c11", "-Werror", "-Wall", "-I", compiler / "libpsbc",
                        f"-DCAPTURE_PRIVATE={int(private)}", "-c", HERE / "capture.c",
                        "-o", "capture.o"], cwd=work, check=True)
        subprocess.run(["g++", "-Wl,--wrap=psbc_compile_nir", "-o", "capture", "capture.o",
                        stage / "backend.o", stage / "psbc-abi.o", archive, "-pthread", "-lm"],
                       cwd=work, check=True)
        subprocess.run(["./capture"], cwd=work, check=True, timeout=60,
                       stdout=subprocess.DEVNULL)
        return [dict(index=i, private=private, size=(work / f"fixture-{i}.code").stat().st_size,
                     **{k: digest(work / f"fixture-{i}.{k}") for k in ("comp", "nir", "code", "metadata")})
                for i in range(3)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    results = []
    changed = False
    for private in (False, True):
        before, after = (capture(path.resolve(), private) for path in (args.before, args.after))
        for a, b in zip(before, after):
            if a["comp"] != b["comp"]:
                raise ValueError("cannot compare different GLSL inputs")
            changed |= a["code"] != b["code"] or a["metadata"] != b["metadata"]
            results.append(dict(before=a, after=b))
    print(json.dumps(results, indent=2))
    if changed:
        raise SystemExit("PS5 machine code or metadata changed. Review the comparison.")


if __name__ == "__main__":
    main()
