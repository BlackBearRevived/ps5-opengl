# SPDX-License-Identifier: GPL-3.0-or-later
"""Recompute the timer comparison from the measured, filtered application logs."""

import importlib
import json
from pathlib import Path
import unittest

compare = importlib.import_module("compare-timers").compare
root = Path(__file__).resolve().parents[1]
evidence = json.loads((root / "validation/2026-12-28-timer-queries.json").read_text())
captures = evidence["captures"]
logs = ["\n".join(c["observations"]) for c in captures]


class TimerComparison(unittest.TestCase):
    def test_reference(self):
        self.assertEqual(len({c["log_sha256"] for c in captures}), 7)
        self.assertEqual([c["build"] for c in captures], ["cpu_clock", "cpu_clock", "cpu_timers",
                         "gpu_timers", "gpu_timers", "cpu_timers", "gpu_clock"])
        self.assertEqual([c["utc"] for c in captures], sorted(c["utc"] for c in captures))
        builds = evidence["builds"]
        self.assertEqual(len({b["eboot_sha256"] for b in builds.values()}), 4)
        for name in ("clock", "timers"):
            self.assertEqual(builds["cpu_" + name]["gate_source_sha256"],
                             builds["gpu_" + name]["gate_source_sha256"])
        for source, frequency in [("cpu", None), ("gpu", 99769000)]:
            pair = [builds[source + "_" + name] for name in ("clock", "timers")]
            self.assertEqual(len({b["sdk_manifest_sha256"] for b in pair}), 1)
            self.assertEqual({b["PS5_GPU_TIMER_FREQUENCY_HZ"] for b in pair}, {frequency})
        report = compare(logs)
        self.assertEqual((report["minimum_hz"], report["maximum_hz"]), (99768127, 99769817))
        self.assertEqual([q["blocking"] for q in report["queues"]], [280, 20, 20, 280])
        self.assertEqual([q["submissions"] for q in report["queues"]], [533, 1098, 1098, 533])
        self.assertEqual(report["frequency_hz"], 99769000)
        self.assertEqual(report["cpu"]["on"]["total_ns"], 10655324)
        self.assertEqual(report["gpu"]["on"]["total_ns"], 8963410.5)
        self.assertEqual(report["gpu"]["on"]["pending"], 512)
        self.assertEqual(report["cpu"]["on"]["pending"], 0)

    def test_unmatched(self):
        for i, old, new in [(0, "retired=21", "retired=20"),
                            (4, "frequency_hz=99769000", "frequency_hz=100000000"),
                            (5, "entries=4117", "entries=4118"),
                            (3, "entries=4682", "entries=4681"),
                            (2, "gpu=0", "gpu=1"), (6, "status=0", "status=1")]:
            bad = list(logs)
            bad[i] = bad[i].replace(old, new)
            self.assertNotEqual(bad, logs)
            with self.subTest(i=i), self.assertRaises(ValueError):
                compare(bad)
        for bad in [logs[:-1], [logs[1], *logs[1:]], [*logs[:2], logs[3], logs[2], *logs[4:]]]:
            with self.assertRaises(ValueError):
                compare(bad)
