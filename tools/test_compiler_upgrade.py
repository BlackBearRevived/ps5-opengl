# SPDX-License-Identifier: GPL-3.0-or-later
"""Replay the scope and outcome digests of the focused compiler comparison."""

from collections import Counter
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / "validation/2026-12-28-compiler.json"
HISTORICAL = ROOT / "validation/2026-10-01-gl46-conformance/cases.csv.gz"


class CompilerComparison(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(CAPTURE.read_text())

    def test_scope_and_outcomes(self):
        evidence = self.report
        self.assertEqual(evidence["firmware"], "6.02")
        self.assertEqual(len(evidence["families"]), 17)
        path = ROOT / "conformance/vk-gl-cts/gl46-4.6.8.1-inventory.json"
        inventory = json.loads(path.read_text())
        self.assertEqual(evidence["cts_revision"], inventory["revision"])
        main, = [s for s in inventory["sessions"] if s["log"] == evidence["session"]]
        self.assertEqual(main["index"], 8)
        with gzip.open(HISTORICAL, "rt") as stream:
            session = [r for r in csv.DictReader(stream) if r["session"] == evidence["session"]]
        self.assertEqual(len(session), main["cases"])
        full = "".join(r["case"] + "\n" for r in session).encode()
        self.assertEqual(sha256(full).hexdigest(), main["cases_sha256"])
        cases = {r["case"]: r["status"] for r in session
                 if r["case"].split(".")[1] in evidence["families"]}
        self.assertEqual(len(cases), 670)
        self.assertEqual(Counter(k.split(".")[1] for k in cases), evidence["families"])
        self.assertEqual(sha256(("\n".join(cases) + "\n").encode()).hexdigest(),
                         evidence["caselist_sha256"])
        self.assertEqual(Counter(cases.values()), {"Pass": 668, "NotSupported": 2})
        self.assertEqual([k for k, status in cases.items() if status == "NotSupported"],
                         evidence["unsupported"])
        encoded = json.dumps(cases, sort_keys=True, separators=(",", ":")).encode()
        before, after = evidence["builds"]
        self.assertEqual((before["mesa"], after["mesa"]), ("26.2.0", "26.2.8"))
        self.assertEqual((before["psbc"], after["psbc"]),
                         ("a92a1228ea3a64e4be9f0e61c2a65a5aa7ffed92",
                          "28697f007862427ebec54388ec972ce6e3545912"))
        self.assertEqual(before["driver_git_object"], after["driver_git_object"])
        self.assertLess(before["start_utc"], after["start_utc"])
        for key in ("psbc", "psbc_tree", "mesa_sha256", "psbc_patch_sha256", "cache_identity",
                    "sdk_manifest_sha256", "eboot_sha256", "qpa_sha256"):
            self.assertNotEqual(before[key], after[key])
        for build in (before, after):
            for field in ("source", "psbc_tree", "driver_git_object"):
                self.assertRegex(build[field], r"^[0-9a-f]{40}$")
            for field in ("mesa_sha256", "psbc_patch_sha256", "cache_identity",
                          "sdk_manifest_sha256", "eboot_sha256", "qpa_sha256"):
                self.assertRegex(build[field], r"^[0-9a-f]{64}$")
            self.assertEqual(build["outcomes_sha256"], sha256(encoded).hexdigest())
            status = build["totals"]
            self.assertEqual((status["complete"], status["executed"], status["passed"],
                              status["not_supported"]), ("1", "670", "668", "2"))
            for key in ("failed", "warnings", "waived", "device_lost"):
                self.assertEqual(status[key], "0")

    def test_generated_code(self):
        records = self.report["shaders"]
        before = [s["before"] for s in records]
        self.assertEqual([(s["private"], s["index"]) for s in before],
                         [(private, i) for private in (False, True) for i in range(3)])
        self.assertEqual([s["size"] for s in before], [84, 76, 88, 2652, 424, 432])
        for pair in records:
            a, b = pair["before"], pair["after"]
            self.assertNotEqual(a["nir"], b["nir"])
            for field in ("private", "index", "size", "comp", "code", "metadata"):
                self.assertEqual(a[field], b[field])
            for code in (a, b):
                for field in ("comp", "code", "metadata", "nir"):
                    self.assertRegex(code[field], r"^[a-f0-9]{64}$")

    def test_cts_generated_spirv(self):
        a, b = [build["cts_generated_spirv"] for build in self.report["builds"]]
        self.assertEqual(a, b)
        self.assertEqual({name: item["stage"] for name, item in a.items()}, {
            "GL_ARB_gpu_shader_int64.nspv": "GLCompute", "binary_p0s0.nspv": "GLCompute",
            "binary_p1s0.nspv": "Vertex", "binary_p1s1.nspv": "TessellationControl",
            "binary_p1s2.nspv": "TessellationEvaluation", "binary_p1s3.nspv": "Geometry",
            "binary_p1s4.nspv": "Fragment", "binary_p2s0.nspv": "GLCompute",
        })
        for item in a.values():
            self.assertGreater(item["bytes"], 25)
            self.assertEqual((item["bytes"] - 5) % 4, 0)
            self.assertNotEqual(item["installed_sha256"], item["generated_sha256"])
            for field in ("installed_sha256", "generated_sha256"):
                self.assertRegex(item[field], r"^[0-9a-f]{64}$")
