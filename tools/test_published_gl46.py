#!/usr/bin/env python3
# PS5 OpenGL - OpenGL implementation for PlayStation 5.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later

"""Recheck the PS5 release results and profile inventories against their baselines."""
import csv
import hashlib
import importlib
import json
from pathlib import Path
import unittest

import cts_evidence
import cts_inventory

VALIDATION = Path(__file__).resolve().parents[1] / "validation"
BASELINE = VALIDATION / "2026-10-01-gl46-conformance"
CURRENT = VALIDATION / "2026-12-29-gl46-conformance"
VERIFY = importlib.import_module("verify-cts-official-run")


def read(name):
    return json.loads((CURRENT / name).read_text())


class PublishedGL46Test(unittest.TestCase):
    def test_case_comparison(self):
        VERIFY.verify(CURRENT, require_release=True)
        delta = cts_evidence.compare(BASELINE, CURRENT)
        self.assertEqual(delta, read("comparison.json"))
        self.assertFalse(delta["missing"] or delta["added"] or delta["waivers"])
        self.assertCountEqual(
            [(w["session"], w["case"]) for w in read("hardware.json")["compatibility_warnings"]],
            [(w["session"], w["case"]) for w in delta["warnings"]])
        self.assertEqual(len(delta["changed"]), 72)
        self.assertEqual({(d["before"], d["after"]) for d in delta["changed"]},
                         {("NotSupported", "Pass")})

    def test_native_profiles(self):
        before = json.loads((VALIDATION / "2026-12-26-gl-profiles.json").read_text())
        after = json.loads((VALIDATION / "2026-12-29-gl-profiles.json").read_text())
        sdk = read("hardware.json")["sdk"]
        self.assertEqual(after["sdk_manifest_sha256"], sdk["manifest_sha256"])
        self.assertEqual(after["app_revision"], after["sdk_revision"])
        self.assertEqual(after["differing_limits"], [])
        self.assertEqual(after["glthread_enabled_contexts"], 2)
        self.assertEqual(after["checks"][-1], "result=PASS")
        for name, mask in (("core", 1), ("compatibility", 2)):
            with self.subTest(profile=name):
                old = before["profiles"][name]
                current = after["profiles"][name]
                expected = sorted(old["extensions"] + ["GL_EXT_texture_shadow_lod"])
                self.assertEqual(current["version"],
                                 f"4.6 ({name.title()} Profile) Mesa {sdk['mesa_version']}")
                self.assertEqual(current["extensions"], expected)
                self.assertEqual(current["count"], len(expected))
                self.assertEqual(after[name + "_only"], before[name + "_only"])
                self.assertEqual(len(current["limits"]), 46)
                self.assertEqual(current["limits"], old["limits"])
                self.assertIn(f"profile={name} version=4.6 mask={mask} extensions={len(expected)}",
                              after["checks"])

    def test_frozen_binary(self):
        run, hardware = read("run.json"), read("hardware.json")
        self.assertEqual(hardware["source_commit"], run["source_commit"])
        self.assertEqual(hardware["runner"]["cts_revision"], run["cts_revision"])
        self.assertEqual(hardware["runner"]["eboot_sha256"], run["eboot_sha256"])
        self.assertEqual(hardware["runner"]["inventory_sha256"],
                         hashlib.sha256(cts_inventory.INVENTORY.read_bytes()).hexdigest())
        for name in ("comparison.json", "native-window.json", "SHA256SUMS"):
            self.assertEqual(hardware["evidence_sha256"][name],
                             hashlib.sha256((CURRENT / name).read_bytes()).hexdigest())
        cts_evidence.check_status(hardware["config_probe"]["runner_status"], {"Pass": 15})
        modes = {"official": None, "offscreen_window": "PS5_CTS_OFFSCREEN_WINDOW=1",
                 "native_window": "PS5_CTS_NATIVE_WINDOW=1"}
        self.assertEqual(set(hardware["launches"]), set(modes))
        for mode, environment in modes.items():
            launch = hardware["launches"][mode]
            self.assertEqual(launch["eboot_sha256"], run["eboot_sha256"])
            self.assertTrue(launch["locked"] and launch["idle_before"] and launch["closed_after"])
            self.assertFalse(launch["resumed"] or launch["new_error_record"])
            text = "\n".join(launch["control"]) + "\n"
            self.assertEqual(launch["control_sha256"], hashlib.sha256(text.encode()).hexdigest())
            args = dict(v.split("=", 1) for v in launch["control"])
            self.assertEqual(args.get("env"), environment)
            self.assertEqual((args["first"], args["last"]), ("3", "6") if environment else ("1", "11"))

    def test_independent_window_coverage(self):
        native = read("native-window.json")
        self.assertEqual(native["mode"], "PS5_CTS_NATIVE_WINDOW=1")
        self.assertEqual((native["config"], native["width"], native["height"]), (1, 1920, 1080))
        self.assertTrue(native["double_buffered"])
        self.assertEqual([s["index"] for s in native["sessions"]], [3, 4, 5, 6])
        with (CURRENT / "window-surface-cases.csv").open(newline="") as stream:
            expected = [(row["session"], row["case"]) for row in csv.DictReader(stream)]
        actual = []
        for session in native["sessions"]:
            self.assertTrue(session["log"].startswith("native-"))
            cts_evidence.check_status(session["status"], {"Pass": len(session["passed"])})
            actual.extend((session["log"][7:], case) for case in session["passed"])
        self.assertCountEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
