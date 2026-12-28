# SPDX-License-Identifier: GPL-3.0-or-later
"""Process-wide transfer totals include the first frame and repeated context teardown."""
import unittest

import transfer_profile


def snapshot(frames=3, calls=10):
    return (f"[ps5-transfer-summary] path=read-color presents={frames} calls={calls} "
            "bytes=40 ns=1000 peak_ns=160 peak_frame_ns=600 peak_frame_calls=6 "
            "peak_frame_bytes=24 retired_batches=0 peak_frame_batches=0\n"
            f"[ps5-transfer-summary] path=texture-sync presents={frames} calls=12 "
            "bytes=0 ns=140 peak_ns=50 peak_frame_ns=105 peak_frame_calls=9 "
            "peak_frame_bytes=0 retired_batches=5 peak_frame_batches=4\n"
            "[ps5-cpu-flush-summary] calls=231 bytes=4294967297\n")


END = "[ps5-opengl-native] gate completed status=0"


class TitleTransfers(unittest.TestCase):
    def test_latest_snapshot(self):
        report = transfer_profile.check(snapshot() + snapshot(5, 12) + END)
        self.assertEqual(report["snapshots"], 2)
        self.assertEqual(report["presents"], 5)
        self.assertEqual(report["by_cpu_ns"], ["read-color", "texture-sync"])
        self.assertEqual(report["paths"]["read-color"]["calls"], 12)
        self.assertEqual(report["cpu_flushes"]["bytes"], 4294967297)

    def test_invalid_snapshot(self):
        for a, b in (("presents=3", "presents=2"), ("peak_frame_calls=6", "peak_frame_calls=11"),
                     ("peak_frame_ns=600", "peak_frame_ns=1500"), ("peak_frame_bytes=24", "peak_frame_bytes=41"),
                     ("peak_frame_batches=0", "peak_frame_batches=1"), ("retired_batches=0", "retired_batches=1"),
                     ("ns=1000", "ns=1601"), ("read-color", "texture-sync"),
                     ("bytes=40", "bytes=18446744073709551616"), ("path=", "kind="),
                     ("ps5-cpu-flush-summary", "unknown"), ("status=0", "status=1")):
            with self.subTest(a=a), self.assertRaises(ValueError):
                transfer_profile.check((snapshot() + END).replace(a, b, 1))
        with self.assertRaises(ValueError):
            transfer_profile.check(snapshot())
        for text in ("", END, snapshot(0), snapshot(5) + snapshot(4),
                     snapshot() + snapshot(calls=9),
                     snapshot() + snapshot().split("\n", 1)[1],
                     snapshot() + snapshot().replace("calls=231", "calls=230")):
            with self.assertRaises(ValueError):
                transfer_profile.check(text + END)
