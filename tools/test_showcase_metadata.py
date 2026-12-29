#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Verify the SDK selection and console metadata for the showcase."""

import json
import os
import re
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ShowcaseMetadata(unittest.TestCase):
    def test_showcase_uses_selected_sdk_headers(self):
        # Ask Make for the real compiler commands without a PS5 toolchain.
        with tempfile.TemporaryDirectory() as tmp:
            payload = Path(tmp) / "payload"
            (payload / "toolchain").mkdir(parents=True)
            (payload / "toolchain/prospero.mk").write_text("CC := cc\n")
            for name in ("first", "second"):
                prefix = Path(tmp) / name
                output = subprocess.check_output([
                    "make", "-Bn", "--no-print-directory", "-C", str(ROOT / "tests/ps5"),
                    f"PS5_PAYLOAD_SDK={payload}", f"PS5_OPENGL_PREFIX={prefix}",
                    "SHOWCASE_CFLAGS=-DSHOWCASE_PARTICLES=512",
                    "egl_public_gl46_showcase.o", "egl_public_gl46_showcase_benchmark.o",
                ], text=True, env={"PATH": os.environ.get("PATH", os.defpath)})
                demo, benchmark = map(shlex.split, output.replace('\\\n', " ").splitlines())
                for command in (demo, benchmark):
                    self.assertEqual([arg for arg in command if arg.startswith("-I")],
                                     [f"-I{prefix}/include"])
                self.assertIn("-DSHOWCASE_PARTICLES=512", demo)
                self.assertIn("-DSHOWCASE_BENCHMARK=1", benchmark)

    def test_sdk_package_versions_match_showcase(self):
        app = json.loads((ROOT / "examples/core46-showcase/sce_sys/param.json").read_text())
        version = ".".join(str(int(part)) for part in app["contentVersion"].split("."))
        for name in ("ps5-opengl", "ps5-opengl-core33"):
            with self.subTest(package=name):
                metadata = (ROOT / "toolchain" / f"{name}.pc").read_text()
                self.assertEqual(re.findall(r"^Version: (.+)$", metadata, re.MULTILINE), [version])

    def test_showcase_param_is_the_template_with_its_name_and_version(self):
        template = json.loads((ROOT / "native-app/param.json").read_text())
        showcase = json.loads((ROOT / "examples/core46-showcase/sce_sys/param.json").read_text())
        self.assertEqual(showcase["titleId"], "PPSA99005")
        self.assertEqual(showcase["localizedParameters"]["en-US"]["titleName"], "PS5 OpenGL Showcase")
        # What a console and the homebrew catalog compare: NN.NNN.NNN.
        self.assertRegex(showcase["contentVersion"], re.compile(r"^\d{2}\.\d{3}\.\d{3}$"))
        showcase["localizedParameters"]["en-US"]["titleName"] = template["localizedParameters"]["en-US"]["titleName"]
        showcase["contentVersion"] = template["contentVersion"]
        self.assertEqual(showcase, template)


if __name__ == "__main__":
    unittest.main()
