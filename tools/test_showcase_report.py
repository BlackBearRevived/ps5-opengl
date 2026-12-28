# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic finite showcase reports, including silently incomplete captures."""
import importlib
import unittest

module = importlib.import_module("check-showcase")


def example():
    records = [
        "ready GL=4.6 Core GLSL=4.60 size=1920x1080 particles=262144 instances=8192 display_modes=1",
        "snapshot instances=12349876 particles=01234567 opaque=89ab4567",
        "reference commands=2 gems=2048 cubes=512 pixels=65536 different=65520 "
        "red=1234567 green=2345678 blue=3456789 rgba=1234abcd",
        "display 1920x1080 at 60 Hz",
    ]
    for frame in range(120, 1801, 120):
        records.append(f"frames={frame} fps=60.00 size=1920x1080 gl=0 cpu-ms compute=0.10 "
                       "scene=0.20 bloom=0.31 composite=0.10 present=15.92")
        if frame == 1200:
            records.append("settled frames=1200")
    records.extend([
        "pacing samples=600 refresh=60 total_ns=10000000000 p50_ns=16666667 "
        "p95_ns=16670000 p99_ns=16671000 max_ns=16672000 over_1_5=0",
        "frames=1800 result=PASS",
    ])
    return "\n".join([module.TAG + line for line in records] + [
        "[ps5-indirect-summary] calls=1800 records=3600 maps=3600 map_cycles=27 decode_cycles=10 "
        "draw_cycles=405 total_cycles=442",
        "[ps5-queue-summary] batches=1800 entries=50000 submissions=4000 retired=1800 blocking=360 wait_ns=1803",
        "[ps5-descriptor-reuse] hits=47000 misses=100 retained=100",
        "[ps5-opengl-native] gate completed status=0",
    ])


class Showcase(unittest.TestCase):
    def test_report(self):
        report = module.check(example())
        self.assertEqual(report["snapshot"]["opaque"], "89ab4567")
        self.assertEqual(report["cpu"]["calls"], 1800)
        self.assertEqual(report["reference"]["rgba"], "1234abcd")
        self.assertEqual(report["pacing"]["samples"], 600)
        self.assertEqual(report["windows"][-1]["bloom"], 0.31)
        self.assertEqual(report["profile"]["queue"]["retired"], 1800)

    def test_incomplete_or_inconsistent(self):
        for key, value in (
            ("GLSL=4.60", "GLSL=4.50"), ("particles=262144", "particles=512"),
            ("display 1920x1080 at 60", "display 1920x1080 at 120"),
            ("instances=12349876", "instances=123"), ("opaque=89ab4567", "opaque=INVALID"),
            ("particles=01234567", "particles=bad"), ("maps=3600", "maps=3599"),
            ("records=3600", "records=3601"), ("total_cycles=442", "total_cycles=443"),
            ("commands=2", "commands=1"), ("gems=2048", "gems=0"), ("cubes=512", "cubes=2049"),
            ("different=65520", "different=0"), ("red=1234567", "red=99999999"),
            ("rgba=1234abcd", "rgba=bad"), ("gl=0 ", "gl=502 "), ("scene=", "sc="),
            ("frames=360 ", "frames=240 "), ("settled frames=1200", "settled frames=1199"),
            ("samples=600", "samples=1"), ("pacing ", "other "), ("p50_ns=16666667", "p50_ns=0"),
            ("total_ns=10000000000", "total_ns=100"), ("refresh=60", "refresh=120"),
            ("p95_ns=16670000", "p95_ns=16671900"), ("over_1_5=0", "over_1_5=1"),
            ("result=PASS", "result=FAIL"), ("retired=1800", "retired=1"),
            ("status=0", "status=1"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                module.check(example().replace(key, value, 1))
        for extra in (example(), "[ps5-gallium] draw-rejected"):
            with self.assertRaises(ValueError):
                module.check(example() + "\n" + extra)
