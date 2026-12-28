# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import unittest

clock = importlib.import_module("check-gpu-clock")
cpu = "[ps5-timer-source] gpu=0 frequency_hz=1000000000"
gpu = "[ps5-timer-source] gpu=1 frequency_hz=27000000"


def capture():
    lines = ["[ps5-clock] begin"]
    for i in range(10):
        ms = 2000 if i == 9 else 100
        lines.append(f"[ps5-clock] sample={i} ticks={ms * 27000} "
                     f"lower_ns={ms * 1000000 - 10} upper_ns={ms * 1000000 + 10}")
    return "\n".join(lines + [cpu, "[ps5-clock] result=PASS",
                              "[ps5-opengl-native] gate completed status=0"])


class ClockCapture(unittest.TestCase):
    def test_raw_and_configured(self):
        for source in (cpu, gpu):
            report = clock.check(capture().replace(cpu, source))
            self.assertEqual((report["minimum_hz"], report["maximum_hz"]), (27000000, 27000000))
            self.assertEqual(report["timer_source"]["gpu"], int(source == gpu))
        # Include a fractional-tick endpoint, preserving the adjacent integer frequencies.
        wide = capture().replace("54000000", "54000001").replace("2000000010", "2000001000")
        report = clock.check(wide)
        self.assertLess(report["minimum_hz"], 27000000)
        self.assertGreater(report["maximum_hz"], 27000000)

    def test_reject_incomplete_or_inconsistent(self):
        for before, after in ((cpu, ""), (cpu, cpu + "\n" + gpu), (cpu, gpu + "0"),
                              (cpu, gpu.replace("gpu=1", "gpu=2")), ("sample=2", "sample=3"),
                              ("sample=3", "sample=3 ticks=1"), ("ticks=54000000", "ticks=54000100"),
                              ("ticks=2700000", "ticks=0"), ("lower_ns=99999990", "lower_ns=1"),
                              ("upper_ns=100000010", "upper_ns=99999900"), ("status=0", "status=1"),
                              ("begin", "begin\n" + capture())):
            with self.subTest(after=after), self.assertRaises(ValueError):
                clock.check(capture().replace(before, after))
