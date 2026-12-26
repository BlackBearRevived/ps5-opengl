# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Native titles declare high frame rate when their SDK can present at 120 Hz."""
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
METADATA = importlib.import_module("native-display-metadata")


def profile(prefix, fps, modes=False):
    include = prefix / "include"
    include.mkdir(parents=True, exist_ok=True)
    (include / "ps5_opengl_display.h").write_text(
        "#pragma once\n#define PS5_OPENGL_NATIVE_WIDTH 1920\n"
        f"#define PS5_OPENGL_NATIVE_HEIGHT 1080\n#define PS5_OPENGL_NATIVE_FPS {fps}\n")
    if modes:
        (include / "ps5_opengl_display_modes.h").write_text("#pragma once\n")


class DisplayMetadataTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "SDK installer requires Bash")
    def test_reinstall_profile_in_same_prefix(self):
        root = Path(__file__).resolve().parents[1]
        installer = (root / "toolchain/install-ps5-opengl-core33.sh").read_text()
        begin = installer.index("display_height=${PS5_SCANOUT_HEIGHT")
        end = installer.index("for library in", begin)
        with tempfile.TemporaryDirectory() as temp:
            prefix = Path(temp) / "sdk with spaces"
            include = prefix / "include"
            include.mkdir(parents=True)
            other = include / "keep.h"
            other.touch()
            for dynamic in (1, 0, 0, 1):
                env = dict(os.environ, root=str(root), prefix=str(prefix),
                           PS5_DYNAMIC_SCANOUT=str(dynamic), PS5_SCANOUT_HEIGHT="1080",
                           PS5_SCANOUT_FPS="60")
                subprocess.run(["bash", "-eu", "-c", installer[begin:end]], env=env, check=True)
                self.assertEqual(METADATA.sdk_presentation_rate(prefix), 120 if dynamic else 60)
                self.assertTrue(other.exists())

    def test_runtime_mode_sdks_declare_high_frame_rate(self):
        with tempfile.TemporaryDirectory() as temp:
            fixed, runtime = Path(temp) / "fixed", Path(temp) / "runtime"
            profile(fixed, 60)
            profile(runtime, 60, modes=True)  # starts at 60 Hz, may switch to 120
            self.assertEqual(METADATA.sdk_presentation_rate(fixed), 60)
            self.assertEqual(METADATA.sdk_presentation_rate(runtime), 120)
            flags = METADATA.with_display_profile({"attribute3": 0x1}, 120)["attribute3"]
            self.assertEqual(flags, 0x1 | METADATA.HFR_FLAGS)
            self.assertEqual(METADATA.with_display_profile({"attribute3": flags}, 60)["attribute3"], 0x1)


if __name__ == "__main__":
    unittest.main()
