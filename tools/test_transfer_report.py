# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import unittest

check = importlib.import_module("check-transfers").check


def example():
    lines = ["[ps5-transfer] begin"]
    for i, name in enumerate(("rgba8", "inset", "depth", "resolve", "mipmap")):
        width, height = (503, 245) if name == "inset" else (512, 256)
        lines.append(f"[ps5-transfer] case={name} samples=32 warmup=3 width={width} "
                     f"height={height} p50_ns={i+1} p95_ns=6 max_ns=7")
    for name, calls, size in (("read-color", 141, 53000000), ("read-depth", 35, 18350080),
                              ("mip-gpu", 35, 0), ("mip-small", 280, 1500000), ("resolve-color", 35, 0),
                              ("texture-sync", 37, 0)):
        lines.append(f"[ps5-transfer-summary] path={name} presents=0 calls={calls} bytes={size} "
                     "ns=10 peak_ns=3 peak_frame_ns=0 peak_frame_calls=0 peak_frame_bytes=0 "
                     f"retired_batches={9 if name == 'texture-sync' else 0} peak_frame_batches=0")
    return "\n".join(lines + ["[ps5-transfer] result=PASS", "[ps5-opengl-native] gate completed status=0"])


class TransferCaptureTest(unittest.TestCase):
    def test_complete(self):
        report = check(example())
        self.assertEqual(report["descending_median"], ["mipmap", "resolve", "depth", "inset", "rgba8"])
        self.assertEqual(report["paths"]["mip-small"]["calls"], 280)
        self.assertEqual(report["paths"]["texture-sync"]["retired_batches"], 9)

    def test_bad_capture(self):
        for a, b in (("samples=32", "samples=30"), ("width=503", "width=512"),
                     ("case=depth", "case=resolve"), ("p95_ns=6", "p95_ns=8"),
                     ("calls=280", "calls=279"), ("read-color", "read-depth"),
                     ("resolve-color", "stage-depth"), ("read-color", "unexpected"),
                     ("bytes=18350080", "bytes=0"), ("presents=0", "presents=2"),
                     ("peak_frame_calls=0", "peak_frame_calls=1"),
                     ("peak_frame_bytes=0", "peak_frame_bytes=1"),
                     ("peak_frame_batches=0", "peak_frame_batches=1"),
                     ("retired_batches=0", "retired_batches=1"),
                     ("ns=10", "ns=1"), ("status=0", "status=1"), ("result=PASS", "result=FAIL")):
            with self.subTest(a=a), self.assertRaises(ValueError):
                check(example().replace(a, b, 1))
