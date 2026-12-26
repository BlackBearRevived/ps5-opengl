# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import unittest

report = importlib.import_module("compare-conditional-rendering")


def example():
    lines = ["[ps5-condition] pixels=64 optional=8 unconditional=8"]
    for i in range(3):
        for mode in (reversed(report.MODES) if i == 1 else report.MODES):
            lines.append(f"[ps5-condition] round={i} mode={mode} n=100 setup_ns=3 setup50_ns=2 "
                         "setup95_ns=5 mean_ns=13 p50_ns=10 p95_ns=16 p99_ns=17 max_ns=20")
    lines.extend(["[ps5-condition] result=PASS", "[ps5-opengl-native] gate completed status=0"])
    return "\n".join(lines)


class ConditionalReportTest(unittest.TestCase):
    def test_complete(self):
        captured = report.capture(example())
        self.assertEqual(len(captured["rounds"]), 15)
        self.assertEqual(captured["unconditional"], 8)

    def test_incomplete_or_contradictory(self):
        for before, after in (("pixels=64", "pixels=63"), ("unconditional=8", "unconditional=9"),
                              ("mode=5", "mode=1"), ("p50_ns=10", "p50_ns=17"),
                              ("n=100", "n=99"), ("status=0", "status=1"),
                              ("PASS", "FAIL"), ("round=0", "round=1")):
            with self.subTest(before=before), self.assertRaises(ValueError):
                report.capture(example().replace(before, after, 1))
        with self.assertRaises(ValueError):
            report.capture(example() + "\n" + example())
