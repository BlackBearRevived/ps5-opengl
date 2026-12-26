# SPDX-License-Identifier: GPL-3.0-or-later
"""Local display profiles and stale SDK detection without a PS5 toolchain."""

import importlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

profiles = importlib.import_module("sdk-profiles")


class SDKProfiles(unittest.TestCase):
    def test_selection_overrides_inherited_build_options(self):
        with patch.dict(os.environ, {"MAKEFLAGS": " -- PS5_DYNAMIC_SCANOUT=0",
                                     "PS5_FENCE_PROFILE": "1", "PS5_GPU_PRESENT_BATCH": "0",
                                     "PS5_RUNTIME_QUIET": "1", "PS5_NATIVE_RUNTIME_DIR": "old"}):
            for name, height, hz, dynamic in (("dynamic", "2160", "120", "1"),
                                              ("1080p60", "1080", "60", "0")):
                config = profiles.environment(name, Path("new"))
                self.assertNotIn("MAKEFLAGS", config)
                for key, value in (("DYNAMIC_SCANOUT", dynamic), ("SCANOUT_HEIGHT", height),
                                   ("SCANOUT_FPS", hz), ("NATIVE_RUNTIME_DIR", "new"),
                                   ("FENCE_PROFILE", "0"), ("RUNTIME_QUIET", "0"),
                                   ("GPU_PRESENT_BATCH", "1"), ("MULTIDRAW_BATCH", "1"),
                                   ("DRAW_PROFILE", "1"), ("DEFERRED_DRAW_BATCH", "1")):
                    self.assertEqual(config["PS5_" + key], value)
            self.assertEqual(os.environ["PS5_NATIVE_RUNTIME_DIR"], "old")

    def test_stale_or_missing_runtime_exports(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "runtime-config.txt").write_text("configuration")
            with (patch.object(profiles.CONSUMERS, "verify_manifest", return_value={"files": 1, "sha256": "test"}),
                  patch.object(profiles.BUNDLE, "require_ci_profile"),
                  patch.object(profiles.subprocess, "check_output") as nm):
                for name, exports in (("1080p60", "T eglSetDisplayModePS5\n"),
                                      ("dynamic", "T eglSetDisplayRefreshPS5\nT eglSetDisplayModePS5\n")):
                    nm.return_value = exports
                    with self.assertRaisesRegex(ValueError, "exports"):
                        profiles.verify(root, root, name)

    def test_dirty_reinstall(self):
        for receipts in (("A", "B", "A"), ("A", "B", "B", "B")):
            with (patch.object(profiles, "verify", side_effect=receipts),
                  patch.object(profiles.subprocess, "run"),
                  patch.dict(os.environ, {"PS5_PAYLOAD_SDK": "test"})):
                with self.assertRaisesRegex(ValueError, "reinstall"):
                    profiles.check_reinstall(Path("scratch"))


if __name__ == "__main__":
    unittest.main()
