# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import unittest

report = importlib.import_module("check-timers")


def example():
    lines = ["[ps5-timer] begin", "[ps5-timer] clock_delta=101 lower_ns=100 wall_ns=103"]
    for i in range(4):
        for flag in (i % 2, 1 - i % 2):
            lines.append(f"[ps5-timer] round={i} timers={flag} groups=64 draws=8 pending={61*flag} "
                         f"total_ns={700+flag} issue_p50_ns=3 issue_p95_ns=4 issue_p99_ns=12 "
                         f"gpu_sum_ns={600*flag}")
    return "\n".join(lines + ["[ps5-timer] result=PASS", "[ps5-opengl-native] gate completed status=0"])


class TimerCapture(unittest.TestCase):
    def test_matched(self):
        summary = report.check(example())["summary"]
        self.assertEqual(summary["on"]["pending"], 244)
        self.assertEqual(summary["off"]["median_total_ns"], 700)
        # Completion before the first probe is allowed, including synchronous builds.
        self.assertEqual(report.check(example().replace("pending=61", "pending=0"))
                         ["summary"]["on"]["pending"], 0)

    def test_require_gpu_clock(self):
        cpu = "[ps5-timer-source] gpu=0 frequency_hz=1000000000\n"
        gpu = "[ps5-timer-source] gpu=1 frequency_hz=27000000\n"
        self.assertEqual(report.check(gpu + example(), True)["timer_source"]["frequency_hz"],
                         27000000)
        self.assertIsNone(report.check(example())["timer_source"])
        self.assertEqual(report.check(cpu + example())["timer_source"]["gpu"], 0)
        for tag in ("", cpu, gpu * 2, gpu.replace("27000000", "0"),
                    gpu.replace("27000000", "4294967296")):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                report.check(tag + example(), require_profile=True)

    def test_bad(self):
        for before, after in (("clock_delta=101", "clock_delta=50"), ("status=0", "status=1"),
                              ("pending=61", "pending=65"), ("pending=0", "pending=1"),
                              ("gpu_sum_ns=600", "gpu_sum_ns=0"), ("round=2", "round=3"),
                              ("groups=64", "groups=63"), ("timers=1", "timers=0"),
                              ("issue_p95_ns=4", "issue_p95_ns=2"), ("draws=8", "draws=8 draws=8"),
                              ("result=PASS", "result=FAIL"), ("begin", "begin\n" + example())):
            with self.subTest(before=before), self.assertRaises(ValueError):
                report.check(example().replace(before, after, 1))
