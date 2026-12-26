# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import unittest

export = importlib.import_module("export-gl-profiles")


def receipt():
    lines = ["[ps5-contract] begin", "[ps5-contract] configs=PASS largest=1920x8 order=2,1"]
    for name, mask in (("compatibility", 2), ("core", 1)):
        prefix = f"[ps5-profile] {name} "
        lines.extend(prefix + row for row in ("renderer PS5 AGC", "version 4.6 Mesa",
                     "shading 4.60", "count 2", "extension GL_common", f"extension GL_{name}"))
        lines += [prefix + f"limit {key} {mask}" for key in sorted(export.LIMITS)]
        lines.append(f"[ps5-contract] profile={name} version=4.6 mask={mask} extensions=2")
        if mask == 2:
            lines.append("[ps5-contract] compatibility=PASS client_arrays=1 display_list=1 immediate=1")
        else:
            lines.append("[ps5-contract] sharing=PASS no_error=both reset=both texture_program_pixel=1")
    lines.append("[ps5-contract] lifetime=PASS glthread_request=0 separate_read_draw=1 reinitialize=1")
    lines.extend(["[ps5-egl] glthread=1"] * 2)
    lines.append("[ps5-contract] lifetime=PASS glthread_request=1 separate_read_draw=1 reinitialize=1")
    lines.extend(["[ps5-contract] result=PASS", "[ps5-opengl-native] gate completed status=0"])
    return "\n".join(lines)


class ProfileEvidenceTest(unittest.TestCase):
    def test_comparison(self):
        out = export.parse(receipt())
        self.assertEqual(out["glthread_enabled_contexts"], 2)
        self.assertEqual(out["core_only"], ["GL_core"])
        self.assertEqual(out["compatibility_only"], ["GL_compatibility"])
        self.assertIn("GL_MAX_SHADER_STORAGE_BLOCK_SIZE", out["differing_limits"])
        self.assertEqual(len(out["differing_limits"]), 46)

    def test_activation_out_of_scope(self):
        marker = "[ps5-egl] glthread=1\n"
        with self.assertRaisesRegex(ValueError, "activation"):
            export.parse(marker + receipt().replace(marker, "", 1))

    def test_incomplete_receipts(self):
        for tag, value in (("GL_compatibility", "GL_common"), ("glthread=1", "glthread=0"),
                           ("GL_MAX_SAMPLES", "GL_BAD_COUNT"), ("status=0", "status=1"),
                           ("version=4.6", "version=3.3"), ("mask=1", "mask=2"),
                           ("display_list=1", "display_list=0"), ("count 2", "count 1")):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                export.parse(receipt().replace(tag, value, 1))
        with self.assertRaises(ValueError):
            export.parse(receipt() + "\n" + receipt())
